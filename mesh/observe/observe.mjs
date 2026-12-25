#!/usr/bin/env node
// mesh observe — the mesh as the desk's Mesh page shows it (foldrender.dev/desk/mesh): who is on
// it, where, with which harness and model, busy or idle, and each message's delivery.
//
//   node mesh/observe/observe.mjs                          # what would be sent, as JSON; nothing sent
//   node mesh/observe/observe.mjs --desk-feed              # send it to the desk once
//   node mesh/observe/observe.mjs --desk-feed --every 60   # look every 60 s; send what changed, until stopped
//   node mesh/observe/observe.mjs --desk-feed --every 60 --beat 600   # with no news, send once in 600 s
//   node mesh/observe/observe.mjs --desk-feed --every 60 --min-gap 180   # news at most once in 180 s
//
// Reads the relay with GETs only: /v1/sessions (who is on) and /v1/events (the delivery log, from
// where the last read stopped). Nothing is written to the mesh. Sends the desk one feed snapshot
// (PUT <api>/desk/<desk>/feed/<source>, a desk feed token): a `peer` for each session and a
// `message` for each of the latest messages, with the latency the relay logged. A snapshot
// replaces the last one; one is sent only when the relay answered, so a relay that is down never
// empties the page. With --every it is sent when it differs from the last one the desk took, and
// with no news once a beat (--beat, default 600 s, which is also the every_s the desk is told: it
// calls a feed stale after three of them); --min-gap (default 0: none) holds news back until that
// long after the last send; a refusal waits before the next try (gate.mjs).
//
// Environment:
//   MESH_HOME                     where config.json and the token are (default ~/.claude-mesh);
//   MESH_RELAY, MESH_TOKEN_FILE   or name the relay and the token file directly
//   FOLDRENDER_DESK_TOKEN_FILE    a file (mode 600) holding the desk's feed token (frdk_…)
//   FOLDRENDER_API                default https://foldrender.dev/artifacts/api
//   FOLDRENDER_DESK               default desk (the token's own desk)
//   MESH_DESK_SOURCE              default mesh (the feed's name on the desk)
//   MESH_DESK_MACHINES            a JSON file {"<device or herdr machine>": "<the desk's name>"}
//   MESH_DESK_EXTRAS              0 to keep the old peer shape (a desk before the Mesh redo
//                                 refuses the new keys); on by default — foldrender.dev takes
//                                 status/agent/repo since the Desk evolution (#875)
// Tokens are read from files and sent in request headers only: never on a command line, never
// printed. Each run prints one JSON line a send (counts, statuses), nothing else.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { foldEvents, messages, newState, peers, prune } from './feed.mjs'
import { alike, BEAT_S, digest, due, newGate, noteRefused, settle, withoutRefused } from './gate.mjs'

const TIMEOUT_MS = 15_000
const EVENT_PAGE = 500
/** Pages of the log read a send at most: a backlog larger than this is caught up over several. */
const EVENT_PAGES = 4

export function config(env = process.env) {
  const home = env.MESH_HOME ?? path.join(os.homedir(), '.claude-mesh')
  let cfg = {}
  try { cfg = JSON.parse(fs.readFileSync(path.join(home, 'config.json'), 'utf8')) } catch { /* env names them */ }
  const relay = String(env.MESH_RELAY ?? cfg.relay_url ?? '').replace(/\/$/, '')
  const tokenFile = env.MESH_TOKEN_FILE ?? cfg.token_path ?? path.join(home, 'token')
  let names = {}
  if (env.MESH_DESK_MACHINES) names = JSON.parse(fs.readFileSync(env.MESH_DESK_MACHINES, 'utf8'))
  return {
    relay,
    meshToken: () => fs.readFileSync(tokenFile, 'utf8').trim(),
    deskToken: () => (env.FOLDRENDER_DESK_TOKEN_FILE ? fs.readFileSync(env.FOLDRENDER_DESK_TOKEN_FILE, 'utf8').trim() : ''),
    api: String(env.FOLDRENDER_API ?? 'https://foldrender.dev/artifacts/api').replace(/\/$/, ''),
    desk: env.FOLDRENDER_DESK ?? 'desk',
    source: env.MESH_DESK_SOURCE ?? 'mesh',
    extras: !(env.MESH_DESK_EXTRAS === '0' || env.MESH_DESK_EXTRAS === 'false'),
    names,
  }
}

async function relayGet(cfg, p) {
  const r = await fetch(cfg.relay + p, { headers: { authorization: `Bearer ${cfg.meshToken()}` }, signal: AbortSignal.timeout(TIMEOUT_MS) })
  if (!r.ok) throw new Error(`relay ${p.split('?')[0]}: HTTP ${r.status}`)
  return r.json()
}

/** Reads the log from where the fold stopped (the latest page when it has not read any yet). */
export async function readEvents(cfg, state) {
  let n = 0
  for (let i = 0; i < EVENT_PAGES; i++) {
    const q = state.seq === null ? `?limit=${EVENT_PAGE}` : `?since_seq=${state.seq}&limit=${EVENT_PAGE}`
    const page = await relayGet(cfg, `/v1/events${q}`)
    foldEvents(state, page.events ?? [])
    n += (page.events ?? []).length
    const had = state.seq
    state.seq = page.seq
    if (had === null || (page.events ?? []).length < EVENT_PAGE) break
  }
  return n
}

/** One snapshot from the relay: {items, peers, messages, events}. Throws when the relay does not answer. */
export async function snapshot(cfg, state, now = Date.now()) {
  // The sessions must come; the log may not (an older relay has none, or it said 429): then the
  // messages are what was read before, and the next send reads on from there.
  const [sessions, events] = await Promise.all([relayGet(cfg, '/v1/sessions'), readEvents(cfg, state).catch((err) => ({ error: String(err?.message ?? err) }))])
  prune(state, now)
  const p = peers(sessions, cfg.names, { extras: Boolean(cfg.extras) })
  const m = messages(state, cfg.names, { now })
  return { items: [...p, ...m], peers: p.length, messages: m.length, events: typeof events === 'number' ? events : undefined, events_error: events?.error }
}

/**
 * Sends a snapshot to the desk. A thing the desk refuses (400/422 naming its key: a name that
 * looks like a secret, say) is left out and the rest sent again, three times at most; refused as a
 * secret, so is every thing with the same name in it (gate.mjs alike: `like` names the one the desk
 * refused). `puts` is how many PUTs it took; `retryAfterS` is a 429's Retry-After. `more`: the
 * fourth was refused as a secret too, each of the four in the snapshot and left out now, so the
 * rest can go at the next look.
 */
export async function send(cfg, items, every) {
  let left = items
  const dropped = []
  for (let i = 0; i < 4; i++) {
    const puts = i + 1
    const r = await fetch(`${cfg.api}/desk/${encodeURIComponent(cfg.desk)}/feed/${encodeURIComponent(cfg.source)}`, {
      method: 'PUT',
      headers: { authorization: `Bearer ${cfg.deskToken()}`, 'content-type': 'application/json', 'foldrender-api': '2', 'user-agent': 'mesh-observe' },
      body: JSON.stringify({ every_s: every, items: left }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    const out = await r.json().catch(() => null)
    const retryAfterS = Number(r.headers.get('retry-after')) || undefined
    const prefix = `${cfg.source}/`
    const bad = (r.status === 400 || r.status === 422) && out?.key ? String(out.key).startsWith(prefix) ? String(out.key).slice(prefix.length) : String(out.key) : null
    if (!bad) return { status: r.status, changed: out?.changed, removed: out?.removed, error: r.ok ? undefined : out?.error, dropped, puts, retryAfterS }
    const at = left.findIndex((it) => it.key === bad)
    // A key not in what was sent: leaving nothing out would only send the same again.
    if (at < 0) return { status: r.status, error: out?.error, dropped, puts }
    const same = out.error === 'looks_like_secret' ? alike(left, at, out.field) : { keys: [bad] }
    dropped.push({ key: bad, error: out.error, field: out.field })
    for (const k of same.keys) if (k !== bad) dropped.push({ key: k, like: bad })
    const gone = new Set(same.keys)
    left = left.filter((it) => !gone.has(it.key))
    // Everything was refused: an empty replace would wipe the page and read as success.
    if (i === 3 || left.length === 0) {
      const more = left.length > 0 && dropped.every((d) => d.like || d.error === 'looks_like_secret')
      return { status: r.status, error: out?.error ?? 'every thing was refused', dropped, puts, ...(more ? { more } : {}) }
    }
  }
  return { status: 0, dropped, puts: 4 }
}

/**
 * One look at the relay with --every: the snapshot goes to the desk only when the gate says so
 * (it changed, a beat is due, and no refusal is being waited out). Returns what it did: {why}
 * null when nothing was sent, else the send's answer, and `wait_ms` after a refusal.
 */
export async function tick(cfg, state, gate, { beat = BEAT_S, gap = 0, now = Date.now() } = {}) {
  const snap = await snapshot(cfg, state, now)
  const items = withoutRefused(gate, snap.items)
  const why = due(gate, digest(items, beat), now, beat * 1000, gap * 1000)
  if (!why) return { why: null, snap }
  let r
  try {
    r = await send(cfg, items, beat)
  } catch (err) {
    r = { status: 0, error: String(err?.message ?? err).slice(0, 200), dropped: [], puts: 1 }
  }
  noteRefused(gate, items, r.dropped)
  // What the desk now holds is the snapshot without what it refused: the next look compares with
  // that. (Not withoutRefused(gate, items): it forgets what is not in the list it is given, and
  // items has the earlier refusals taken out already.)
  const refused = new Set(r.dropped.map((d) => d.key))
  // The desk took nothing, but what it refused (as secrets, four times) is left out from now on:
  // the rest goes at the next look, not after a wait that stops the page.
  const wait = r.more ? 0 : settle(gate, digest(items.filter((it) => !refused.has(it.key)), beat), now, r)
  return { why, snap, r, wait_ms: wait || undefined }
}

/** What a send's refusals print as: the desk's own, and how many more had the same name. */
const refusals = (r) => ({ dropped: r.dropped.some((d) => !d.like) ? r.dropped.filter((d) => !d.like) : undefined, alike: r.dropped.filter((d) => d.like).length || undefined })

async function once(cfg, state) {
  // One send whatever changed (no --every): what a person runs by hand to see it arrive. It tells
  // the desk the beat, as the running pusher does: told 60, the desk would call the feed stale
  // from the third minute until the pusher next sends (with no news, seven minutes later).
  const at = new Date().toISOString()
  let snap
  try {
    snap = await snapshot(cfg, state)
  } catch (err) {
    console.log(JSON.stringify({ at, relay: 'failed', error: String(err?.message ?? err).slice(0, 200), sent: false }))
    return false
  }
  try {
    const r = await send(cfg, snap.items, BEAT_S)
    console.log(JSON.stringify({ at, peers: snap.peers, messages: snap.messages, events: snap.events, events_error: snap.events_error, desk: r.status, changed: r.changed, removed: r.removed, error: r.error, ...refusals(r) }))
    return r.status >= 200 && r.status < 300
  } catch (err) {
    console.log(JSON.stringify({ at, peers: snap.peers, messages: snap.messages, desk: 'failed', error: String(err?.message ?? err).slice(0, 200) }))
    return false
  }
}

async function look(cfg, state, gate, beat, gap) {
  const at = new Date().toISOString()
  let t
  try {
    t = await tick(cfg, state, gate, { beat, gap })
  } catch (err) {
    console.log(JSON.stringify({ at, relay: 'failed', error: String(err?.message ?? err).slice(0, 200), sent: false }))
    return
  }
  // A look that sends nothing prints nothing: one line a send (and its PUTs) is what is counted.
  if (!t.why) return
  const { snap, r } = t
  console.log(JSON.stringify({ at, why: t.why, peers: snap.peers, messages: snap.messages, events: snap.events, events_error: snap.events_error, desk: r.status || 'failed', puts: r.puts, changed: r.changed, removed: r.removed, error: r.error, ...refusals(r), more: r.more, wait_s: t.wait_ms ? Math.round(t.wait_ms / 1000) : undefined }))
}

async function main(argv) {
  const cfg = config()
  if (!cfg.relay) throw new Error('no relay: set MESH_RELAY or MESH_HOME (config.json relay_url)')
  const state = newState()
  if (!argv.includes('--desk-feed')) {
    const snap = await snapshot(cfg, state)
    console.log(JSON.stringify(snap, null, 2))
    return
  }
  if (!cfg.deskToken()) throw new Error('no desk token: set FOLDRENDER_DESK_TOKEN_FILE to a file holding the feed token')
  const i = argv.indexOf('--every')
  const every = i >= 0 ? Number(argv[i + 1]) : 0
  if (i >= 0 && !(Number.isInteger(every) && every >= 15 && every <= 3600)) throw new Error('--every is 15 to 3600 seconds')
  if (!every) {
    process.exitCode = (await once(cfg, state)) ? 0 : 1
    return
  }
  const b = argv.indexOf('--beat')
  const beat = b >= 0 ? Number(argv[b + 1]) : Math.max(BEAT_S, every)
  if (!(Number.isInteger(beat) && beat >= every && beat <= 3600)) throw new Error('--beat is --every to 3600 seconds')
  const g = argv.indexOf('--min-gap')
  const gap = g >= 0 ? Number(argv[g + 1]) : 0
  if (!(Number.isInteger(gap) && gap >= 0 && gap <= beat)) throw new Error('--min-gap is 0 to --beat seconds')
  const gate = newGate()
  let stop = false
  for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => { stop = true })
  while (!stop) {
    const t = Date.now()
    await look(cfg, state, gate, beat, gap)
    // Sleep in short steps so a stop is quick.
    while (!stop && Date.now() - t < every * 1000) await new Promise((r) => setTimeout(r, 500))
  }
}

const invoked = process.argv[1] && import.meta.url === new URL(`file://${path.resolve(process.argv[1])}`).href
if (invoked) {
  main(process.argv.slice(2)).catch((err) => {
    console.error(`mesh-observe: ${err?.message ?? err}`)
    process.exit(1)
  })
}

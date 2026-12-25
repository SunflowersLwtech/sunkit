// When the pusher (observe.mjs) sends a snapshot: pure functions, no I/O, so its tests can drive
// the clock.
//
//   digest(items, every)              one hash for one snapshot, however it was put together
//   alike(items, i, field)            what else the desk refuses for the name it refused items[i] for
//   withoutRefused(gate, items)       what the desk refused before, left out while it is unchanged
//   due(gate, hash, now, beatMs, gapMs)   'first' | 'changed' | 'beat' | null (nothing to send)
//   settle(gate, hash, now, answer)   remembers a success; after a refusal, how long to wait
//
// A snapshot is sent when it differs from the last one the desk took, and once a beat when it
// does not (the desk shows when each feed was last heard from, and calls it stale after three
// times its every_s). Every send costs the desk reads and CPU even when nothing changed, so a
// snapshot with no news is not sent between beats. A refusal is not answered by sending again a
// minute later: the gate waits, longer each time, and a 429 until its Retry-After. A mesh with
// many sessions has news nearly every minute (a turn starts or ends somewhere); a gap (gapMs, off
// by default) makes news wait until that long after the last send, so a busy hour costs at most
// one send a gap.
import crypto from 'node:crypto'

/** How often a snapshot with no news is sent anyway, and the every_s the desk is told. */
export const BEAT_S = 600

/** JSON with every object's keys in order, so the same snapshot is the same text. */
export function stableJson(v) {
  if (Array.isArray(v)) return `[${v.map((x) => (x === undefined ? 'null' : stableJson(x))).join(',')}]`
  if (v && typeof v === 'object') {
    return `{${Object.keys(v).sort().filter((k) => v[k] !== undefined).map((k) => `${JSON.stringify(k)}:${stableJson(v[k])}`).join(',')}}`
  }
  return JSON.stringify(v) ?? 'null'
}

const sha = (s) => crypto.createHash('sha256').update(s).digest('hex')
const byKey = (a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0)

/** One hash for a snapshot: its things in key order, each with its keys in order. */
export function digest(items, every) {
  return sha(stableJson({ every_s: every, items: [...items].sort(byKey) }))
}

/** The strings in a thing a name can be: its title and each string in its body. */
export function texts(item) {
  const out = new Set([String(item?.title ?? '')])
  const walk = (v) => {
    if (typeof v === 'string') out.add(v)
    else if (v && typeof v === 'object') for (const x of Object.values(v)) walk(x)
  }
  walk(item?.body)
  return out
}

/**
 * The keys of what the desk refuses for the reason it refused items[i] as a secret (in `field`),
 * and the names that reason is in. A session's name is in its peer and in each message it sent or
 * took, and the desk names only the first thing it refuses: one a PUT, a name in 40 messages took
 * ten sends and six hours of waits (2026-12-26). So every thing that has the name goes at once.
 * The name is the string in `field`; for a message's title, which is its two names (from → to), the
 * one of them the things before it in the list do not have: the desk checks them in order and stops
 * at the one it refuses, so what they have passed. When neither is in one (both sessions gone), a
 * thing with both is refused all the same (it has the one the desk found). No name, or none left: the
 * thing alone, as before.
 */
export function alike(items, i, field) {
  const it = items[i]
  let names = []
  if (field === 'title') {
    const from = it.body?.from?.name, to = it.body?.to?.name
    names = it.kind === 'message' && typeof from === 'string' && typeof to === 'string' && it.title === `${from} → ${to}` ? [from, to] : [String(it.title ?? '')]
  } else if (/^body\./.test(String(field))) {
    const v = String(field).split('.').slice(1).reduce((o, k) => o?.[k], it.body)
    if (typeof v === 'string') names = [v]
  }
  const passed = new Set(items.slice(0, i).flatMap((x) => [...texts(x)]))
  names = [...new Set(names)].filter((n) => n && !passed.has(n))
  if (!names.length) return { names, keys: [it.key] }
  const keys = items.slice(i + 1).filter((x) => { const t = texts(x); return names.every((n) => t.has(n)) }).map((x) => x.key)
  return { names, keys: [it.key, ...keys] }
}

export function newGate() {
  return { hash: null, sentAt: 0, until: 0, fails: 0, refused: new Map() }
}

/**
 * The snapshot without what the desk refused before (a name that looks like a secret, say) while
 * it is the same as when it was refused: it would be refused again and cost a second PUT each
 * time. A thing that changed is tried again; a refused thing no longer in the snapshot is forgotten.
 */
export function withoutRefused(gate, items) {
  const keys = new Set(items.map((it) => it.key))
  for (const k of gate.refused.keys()) if (!keys.has(k)) gate.refused.delete(k)
  return items.filter((it) => gate.refused.get(it.key) !== sha(stableJson(it)))
}

/** Remembers what the desk refused in this send (keys as send() reports them). */
export function noteRefused(gate, items, dropped) {
  for (const d of dropped ?? []) {
    const it = items.find((x) => x.key === d.key)
    if (it) gate.refused.set(it.key, sha(stableJson(it)))
  }
}

/**
 * Whether to send this snapshot now, and why; null when not. Never while waiting after a refusal;
 * news not until gapMs after the last send (it is still news at the next look, and goes then).
 */
export function due(gate, hash, now, beatMs = BEAT_S * 1000, gapMs = 0) {
  if (now < gate.until) return null
  if (gate.hash === null) return 'first'
  if (gate.hash !== hash) return now - gate.sentAt >= gapMs ? 'changed' : null
  if (now - gate.sentAt >= beatMs) return 'beat'
  return null
}

const MIN = 60_000
/**
 * What a send's answer ({status, retryAfterS}) does to the gate. A success (2xx: 204 is a desk
 * that saw nothing new) is remembered and clears any wait. Otherwise it returns how long the gate
 * now waits: a 429 until its Retry-After (an hour when it names none; a minute at least, a day at
 * most); another 4xx 2, 4, 8 … minutes, an hour at most (what is wrong with the snapshot or the
 * token does not mend itself in a minute); no answer or a 5xx 1, 2, 4 … minutes, ten at most.
 */
export function settle(gate, hash, now, answer) {
  const status = Number(answer?.status) || 0
  if (status >= 200 && status < 300) {
    Object.assign(gate, { hash, sentAt: now, until: 0, fails: 0 })
    return 0
  }
  gate.fails += 1
  const step = 2 ** Math.min(gate.fails - 1, 10)
  let wait
  if (status === 429) wait = Math.min(Math.max((Number(answer.retryAfterS) || 3600) * 1000, MIN), 24 * 60 * MIN)
  else if (status >= 400 && status < 500) wait = Math.min(2 * MIN * step, 60 * MIN)
  else wait = Math.min(MIN * step, 10 * MIN)
  gate.until = now + wait
  return wait
}

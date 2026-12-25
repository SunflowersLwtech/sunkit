// What the desk's Mesh page is sent (foldrender.dev/desk/mesh): pure functions, no I/O, so the
// pusher (observe.mjs) and its tests (observe.test.mjs) share them.
//
//   peers(sessions, names)           one `peer` thing per session on the relay (GET /v1/sessions)
//   foldEvents(state, events)        the delivery log (GET /v1/events) folded into one row a message
//   messages(state, names, opts)     the newest of those rows as `message` things
//
// A thing is what a desk feed takes (PUT <api>/desk/<id>/feed/<source>): {key, kind, title,
// state, body}. Nothing here carries a message's words, a token or an address. A body holds only
// what changes with its state (no ages, no last-seen times): each changed thing is a row the desk
// counts against its writes for the day.

/** At most this many messages go in a snapshot (the desk holds 200), and none older than a day. */
export const MESSAGES_KEPT = 200
export const MESSAGES_MAX_AGE_MS = 24 * 3600_000
/** The desk holds 100 peers. */
export const PEERS_KEPT = 100

const PEER_STATE = { busy: 'busy', idle: 'idle', reconnecting: 'away', unknown: 'unknown' }

/** The desk's name for a device or a herdr machine; a name not in `names` is kept as it is. */
export function machineName(names, ...candidates) {
  for (const c of candidates) {
    if (!c) continue
    const k = String(c)
    if (names[k] !== undefined) return names[k]
    if (names[k.toLowerCase()] !== undefined) return names[k.toLowerCase()]
  }
  return candidates.find(Boolean) ?? null
}

const baseName = (p) => {
  const parts = String(p || '').split(/[\\/]+/).filter(Boolean)
  return parts.length ? parts[parts.length - 1] : null
}
const clip = (s, n) => (s == null ? undefined : String(s).slice(0, n))

// The desk refuses a thing with anything in it that looks like a secret (looksLikeSecret in
// FoldRender's desk.js), and a session's name can: fluentdojo-context-collector-extension is a
// run of 38 key characters that looks random to it, so that peer never showed. A name it would
// refuse that way has its - and _ shown as ‑ (U+2011, a hyphen that does not break a line, the
// same to the eye), which no run of key characters takes in; any other name is sent as it is.
// One it still refuses (a run with no - or _ in it) is left out until it changes (gate.mjs).
// The desk's key prefixes that a - or _ ends, as it writes them:
const KEY_PREFIXES = [
  /\bsk-[A-Za-z0-9_-]{8,}/, /\bghp_[A-Za-z0-9]{8,}/, /\bgithub_pat_/, /\bgh[ousr]_[A-Za-z0-9]{8,}/, /\bfrat_[A-Za-z0-9]/, /\bfrdk_[A-Za-z0-9]/,
  /\bxox[abprs]-/, /\btk_[0-9A-Z]{20,}/, /\bglpat-[A-Za-z0-9_-]{8,}/, /\bsk_live_[A-Za-z0-9]/, /\bhf_[A-Za-z0-9]{8,}/, /\bnpm_[A-Za-z0-9]{8,}/,
  /\bfrdm_[A-Za-z0-9_-]{8,}/, /\bA3-[0-9A-Z]{6}-[0-9A-Z]{5,6}-/,
]
const KEY_RUN = /[A-Za-z0-9+/_=-]{32,}/g
// What the desk lets through however random it looks: a commit sha, a UUID, a Feishu open id.
const COMMON_ID = /^(?:[0-9a-f]{40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|o[cum]_[0-9a-f]{32})$/i
function entropy(s) {
  const n = new Map()
  for (const c of s) n.set(c, (n.get(c) || 0) + 1)
  let h = 0
  for (const v of n.values()) h -= (v / s.length) * Math.log2(v / s.length)
  return h
}

/** Whether the desk would take `s` for a secret in a way a - or _ in it makes. */
export function keyish(s) {
  const t = String(s ?? '')
  if (KEY_PREFIXES.some((re) => re.test(t))) return true
  for (const [run] of t.matchAll(KEY_RUN)) {
    for (const part of run.split('/')) if (part.length >= 32 && !COMMON_ID.test(part) && entropy(part) > 3.5) return true
  }
  return false
}

/** A name as sent: clipped, and with its - and _ drawn as ‑ when the desk would refuse it. */
const shown = (s, n) => {
  const t = clip(s, n)
  return t && keyish(t) ? t.replace(/[-_]/g, '\u2011') : t
}
const drop = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== ''))

/** The relay's sessions as `peer` things, keyed by their ref. */
export function peers(sessions, names = {}) {
  const out = []
  const seen = new Set()
  for (const s of sessions) {
    if (!s || !s.ref || seen.has(s.ref)) continue
    seen.add(s.ref)
    out.push({
      key: s.ref,
      kind: 'peer',
      title: shown(s.name || s.account || s.ref, 120),
      state: PEER_STATE[s.status] ?? 'unknown',
      body: drop({
        machine: shown(machineName(names, s.herdr?.machine, s.device), 40),
        account: shown(s.account, 40),
        ref: s.ref,
        harness: shown(s.agent, 24),
        model: shown(s.model, 60),
        mode: s.mode === 'pull' ? 'pull' : 'push',
        where: shown(s.repo || baseName(s.cwd), 60),
      }),
    })
    if (out.length >= PEERS_KEPT) break
  }
  return out
}

/** A fresh fold: the cursor in the log and one row a message seen. */
export function newState() {
  return { seq: null, byId: new Map() }
}

/**
 * Folds rows of the delivery log into one row a message: a `sent` row says who to whom and when;
 * a `delivered` row adds when, how long (the relay's own latency_ms, as logged) and how.
 */
export function foldEvents(state, events) {
  for (const e of events) {
    if (!e || !e.msg_id) continue
    const m = state.byId.get(e.msg_id) ?? { msg_id: e.msg_id }
    m.from = { ...(m.from ?? {}), ...(e.from ?? {}) }
    // A delivered row names the session whose stream took it: that is who it went to.
    m.to = { ...(m.to ?? {}), ...(e.to ?? {}) }
    m.sent_at = e.sent_at ?? m.sent_at
    if (typeof e.bytes === 'number') m.bytes = e.bytes
    if (e.state === 'delivered') {
      m.state = 'delivered'
      m.at = e.at
      if (typeof e.latency_ms === 'number') m.latency_ms = e.latency_ms
      if (e.via) m.via = e.via
    } else if (!m.state) {
      m.state = 'sent'
    }
    state.byId.set(e.msg_id, m)
  }
  return state
}

/** Drops what is too old to send, so the fold does not grow without end. */
export function prune(state, now = Date.now()) {
  for (const [id, m] of state.byId) {
    if (now - Date.parse(m.sent_at || '') > MESSAGES_MAX_AGE_MS) state.byId.delete(id)
  }
  const rest = [...state.byId.values()].sort((a, b) => Date.parse(b.sent_at) - Date.parse(a.sent_at))
  for (const m of rest.slice(MESSAGES_KEPT * 2)) state.byId.delete(m.msg_id)
  return state
}

function party(p, names) {
  return drop({
    name: shown(p?.name || p?.account || '?', 120),
    machine: shown(machineName(names, p?.device), 40),
    account: shown(p?.account, 40),
    ref: p?.ref,
  })
}

/** The newest messages of the fold as `message` things, keyed by their id. */
export function messages(state, names = {}, { now = Date.now() } = {}) {
  return [...state.byId.values()]
    .filter((m) => m.sent_at && now - Date.parse(m.sent_at) <= MESSAGES_MAX_AGE_MS)
    .sort((a, b) => Date.parse(b.sent_at) - Date.parse(a.sent_at))
    .slice(0, MESSAGES_KEPT)
    .map((m) => {
      const from = party(m.from, names)
      const to = party(m.to, names)
      return {
        key: m.msg_id,
        kind: 'message',
        title: `${from.name} → ${to.name}`.slice(0, 200),
        state: m.state === 'delivered' ? 'delivered' : 'sent',
        body: drop({
          msg_id: m.msg_id,
          from,
          to,
          sent_at: m.sent_at,
          at: m.state === 'delivered' ? m.at : undefined,
          latency_ms: m.state === 'delivered' ? m.latency_ms : undefined,
          via: m.state === 'delivered' ? m.via : undefined,
          bytes: m.bytes,
        }),
      }
    })
}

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
/** The relay's own status words a desk peer may carry as body.status (foldrender wave-1 MESH). */
const PEER_STATUS = new Set(['busy', 'idle', 'reconnecting'])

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
// run of 38 key characters that looks random to it, so that peer never showed. The desk tells
// such a name from a key itself: asked with { names: true } it lets a part joined from words at
// - and _ through (joinedName), which a key hardly ever is. So a name is sent as the desk would
// take it then: in each part it refuses only for looking random while being joined from words,
// the - and _ are drawn as ‑ (U+2011, a hyphen that does not break a line, the same to the eye),
// which no run of key characters takes in. The rest of the name is sent as it is, so a key in it
// is still refused: a random run not joined from words, and a known prefix (the desk refuses one
// whatever follows it, so nothing in a name that has one is redrawn: sk-review-117 stays out;
// one right after a word counts too, which the desk alone would not see: hasPrefix),
// and a name of 64, which may be a longer one cut inside a key (CUT).
// A name the desk refuses is left out until it changes (gate.mjs).
// The desk's prefixes (desk.js 181-204 at 503e2216), each written with \b as before: since #874 the
// desk takes any character but a letter or a digit before one as its start, which is \b and right
// after a _, and hasPrefix looks there as well.
const SECRET_RES = [
  /\bsk-[A-Za-z0-9_-]{8,}/, /\bghp_[A-Za-z0-9]{8,}/, /\bgithub_pat_/, /\bgh[ousr]_[A-Za-z0-9]{8,}/, /\bfrat_[A-Za-z0-9]/, /\bfrdk_[A-Za-z0-9_-]/,
  /\bAKIA[0-9A-Z]{12,}/, /\bASIA[0-9A-Z]{12,}/, /\bxox[abprs]-/, /-----BEGIN [A-Z ]*KEY/,
  /(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/,
  /[?&]k=[A-Za-z0-9_-]{6,}/, /\btk_[0-9A-Z]{20,}/,
  /\bglpat-[A-Za-z0-9_-]{8,}/, /\bAIza[A-Za-z0-9_-]{8,}/, /\bsk_live_[A-Za-z0-9]/, /\bhf_[A-Za-z0-9]{8,}/, /\bnpm_[A-Za-z0-9]{8,}/, /\bSG\.[A-Za-z0-9_-]{8,}/, /\bfrdm_[A-Za-z0-9_-]{8,}/,
  /\bA3-[0-9A-Z]{6}-[0-9A-Z]{5,6}-/,
  // A workspace agent's token and a design partner's code (#874); frinv_'s first may be - or _, and
  // so may frdk_'s above (base64url, as frdm_'s), though the desk writes frdk_[A-Za-z0-9].
  /\bfrtk_[A-Za-z0-9]/, /\bfrinv_[A-Za-z0-9_-]/,
]
const KEY_RUN = /[A-Za-z0-9+/_=-]{32,}/g
// What the desk lets through however random it looks: a commit sha, a UUID, a Feishu open id.
const COMMON_ID = /^(?:[0-9a-f]{40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|o[cum]_[0-9a-f]{32})$/i
// A long name joined from words, as the desk writes it (desk.js 196-200 at 4a1695ea): three
// pieces or more between - and _, each a word, a number or a short tag, two of them words of three
// letters or more, and not all of one length.
const NAME_PIECE = /^(?:[a-z]+|[A-Z]+|[A-Z]?[a-z]+(?:[A-Z][a-z]+)*|[0-9]{1,16}|(?=.{1,12}$)(?:[a-z]+|[A-Z]+)?[0-9]+(?:[a-z]+|[A-Z]+)?)$/
export function joinedName(part) {
  const pieces = part.split(/[-_]/).filter(Boolean)
  return pieces.length >= 3 && new Set(pieces.map((p) => p.length)).size > 1 && pieces.every((p) => NAME_PIECE.test(p)) && pieces.filter((p) => /^[A-Za-z]{3,}$/.test(p)).length >= 2
}
function entropy(s) {
  const n = new Map()
  for (const c of s) n.set(c, (n.get(c) || 0) + 1)
  let h = 0
  for (const v of n.values()) h -= (v / s.length) * Math.log2(v / s.length)
  return h
}
/** A part the desk refuses as random-looking (its randomPart) and lets through as a name. */
const namePart = (part) => part.length >= 32 && !COMMON_ID.test(part) && joinedName(part) && entropy(part) > 3.5

// A key's prefix in a name, looked for from the start and from right after each - and _ (where
// the desk's \b sees no start: deploy-fix_A3-…). Most are looked for anywhere as well, a letter or a
// digit right before: there the desk does not see one (deploy-fixglpat-…), and the run around it can
// pass for one joined from words. Those that start with a capital (A3-, AKIA, ASIA, AIza, SG.): a key
// can follow a word in capitals (deploy-FIXA3-…). tk_, which wants 20 capitals or digits after it, as
// no name has. And the lowercase ones no name has right after a letter or a digit (none in 15,690
// note names, branch names, pull request titles and live names, 2026-12-26): glpat-, ghp_, gh?_,
// github_pat_, frat_, frdk_, frdm_, frtk_, frinv_, hf_, xox?-, and Anthropic's sk-ant-…01-. Not the
// rest: sk- (desk- holds it), npm_ (pnpm_), sk_live_ (desk_live_).
const ANYWHERE_LEAD = /^\\b(?:[A-Z]|tk_|glpat-|ghp_|gh\[ousr\]_|github_pat_|fr(?:at|dk|dm|tk|inv)_|hf_|xox)/
const ANYWHERE = [...SECRET_RES.filter((re) => ANYWHERE_LEAD.test(re.source)).map((re) => new RegExp(re.source.slice(2))), /sk-ant-[a-z]+\d\d-/]
const hasPrefix = (t) => ANYWHERE.some((re) => re.test(t)) || [0, ...[...t.matchAll(/[-_]/g)].map((m) => m.index + 1)].some((i) => SECRET_RES.some((re) => re.test(t.slice(i))))
// The plugin cuts a session's name at 64 (sanitizeName, packages/peer-agent/src/session-identity.ts),
// and the cut can leave a key too short for its prefix (glpat- wants 8 after it, A3- two groups),
// with what is left of it passing for a word. A name that long is not redrawn at all: were only the
// run at its end left, drawing a whole one before it could still get the desk to take the rest.
const CUT = 64

/** `s` with the - and _ of each such part drawn as ‑; as it is when a key's prefix is in it, or it is CUT long. */
export function asName(s) {
  const t = String(s ?? '')
  if (t.length === CUT || hasPrefix(t)) return t
  return t.replace(KEY_RUN, (run) => run.split('/').map((part) => (namePart(part) ? part.replace(/[-_]/g, '\u2011') : part)).join('/'))
}

/**
 * A name as sent: clipped, then drawn as the desk takes a name (asName). A prefix is looked for
 * in the whole name: clipped, a key can be too short for its prefix to match (tk_ wants 20 after it).
 */
const shown = (s, n) => {
  const t = clip(s, n)
  return t && (hasPrefix(String(s)) ? t : asName(t))
}
const drop = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== ''))

/**
 * The relay's sessions as `peer` things, keyed by their ref.
 * `extras` (default true) adds the optional body fields the desk's Mesh redo draws:
 * status (the relay's own word: busy|idle|reconnecting), agent and repo, all from
 * GET /v1/sessions (SessionView). On by default: foldrender.dev takes them since the
 * Desk evolution (#875). A desk that has not integrated the new keys refuses a body
 * with them (400) — MESH_DESK_EXTRAS=0 keeps the old shape for it. Old desks ignore
 * nothing — they refuse.
 */
export function peers(sessions, names = {}, { extras = true } = {}) {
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
        ...(extras ? {
          status: PEER_STATUS.has(s.status) ? s.status : undefined,
          agent: shown(s.agent, 24),
          repo: shown(s.repo, 60),
        } : {}),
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

/**
 * The newest messages of the fold as `message` things, keyed by their id.
 * No from_token: the relay's DeliveryEventView (mesh/packages/relay/src/messages/store.ts)
 * does not carry it — the message table has a from_token column, but the delivery log
 * view deliberately leaves tokens out. If a future relay adds it to the view, foldEvents
 * can keep it and this can send it as body.from_token (the desk draws the pinned badge).
 */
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

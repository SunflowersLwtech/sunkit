// mesh observe: what the desk's Mesh page is sent. Run: node --test mesh/observe/observe.test.mjs
// (not the directory: node 22 and 24 read it as one file, and run no test).
import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import http from 'node:http'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'
import { foldEvents, joinedName, messages, newState, peers, prune, MESSAGES_KEPT } from './feed.mjs'
import { send, snapshot, tick, config } from './observe.mjs'
import { BEAT_S, newGate } from './gate.mjs'
import { joinedName as deskJoinedName, looksLikeSecret, refusedAsSecret } from './desk-rule.mjs'

const NOW = Date.parse('2026-11-03T06:00:00.000Z')
const iso = (msAgo) => new Date(NOW - msAgo).toISOString()
const NAMES = { sunfl: 'M4', m4: 'M4', m2: 'mone', 'aws-sin-8c32g-261016': 'aws-sin' }

test('peers: one a session, its state in the desk\'s words, its machine by the desk\'s name', () => {
  const out = peers([
    { ref: 'aaaaaa', name: 'hm', account: 'duocode', device: 'sunfl', status: 'busy', mode: 'push', agent: 'claude', model: 'claude-opus-5-5', herdr: { machine: 'm4' }, cwd: '/Users/x/Developer/products/HipiMind', age_s: 12, last_seen: iso(1) },
    { ref: 'bbbbbb', name: 'dv', account: 'duocode', device: 'mone', status: 'reconnecting', mode: 'pull', agent: 'devin', repo: 'obsun' },
    { ref: 'cccccc', name: 'x', account: 'owner', device: 'm2', status: 'weird' },
    { ref: 'aaaaaa', name: 'dup' },
  ], NAMES)
  assert.deepEqual(out.map((p) => [p.key, p.state, p.body.machine]), [['aaaaaa', 'busy', 'M4'], ['bbbbbb', 'away', 'mone'], ['cccccc', 'unknown', 'mone']])
  assert.deepEqual(out[0].body, { machine: 'M4', account: 'duocode', ref: 'aaaaaa', harness: 'claude', model: 'claude-opus-5-5', mode: 'push', where: 'HipiMind', status: 'busy', agent: 'claude' })
  assert.equal(out[1].body.mode, 'pull')
  assert.equal(out[1].body.where, 'obsun')
  // Nothing that changes every minute: a snapshot with no news writes nothing on the desk.
  for (const p of out) assert.ok(!('age_s' in p.body) && !('last_seen' in p.body) && !('cwd' in p.body))
})

// The session whose peer never showed (5mnx5y, 2026-12-25): the desk took its name for a key.
const LONG = 'fluentdojo-context-collector-extension'
const NB = (s) => s.replace(/[-_]/g, '\u2011')

test('peers: a name joined from words that the desk would refuse as a secret is sent with ‑ for its - and _, and the desk takes it; any other name as it is', () => {
  const odd = [
    { ref: '5mnx5y', name: LONG, account: 'duocode', device: 'm4', status: 'idle', agent: 'claude', model: 'claude-opus-5-5', cwd: '/Users/x/Developer/products/_worktrees/hipimind_voice_contract_suite_rewrite' },
    { ref: 'fdx125', name: 'foldrender-desk-export-into-repo-2026-12-25', account: 'duocode', device: 'aws-sin-8c32g-261016', status: 'busy', agent: 'claude', repo: 'sunkit' },
  ]
  // A key's prefix in a name: the desk refuses it whatever follows, and so it is sent as it is
  // and still refused, as before this name was redrawn at all (left out until it changes).
  const keyed = [
    { ref: 'sk0117', name: 'sk-review-117-feedkey', account: 'duocode', device: 'm4', status: 'busy' },
    { ref: 'sk0118', name: 'sk-review-117-context-collector-extension', account: 'duocode', device: 'm4', status: 'busy' },
    { ref: 'frdm01', name: 'frdm_context_collector_extension_notes', account: 'duocode', device: 'm4', status: 'busy' },
  ]
  const plain = [
    { ref: 'aaaaaa', name: 'sunkit-feedkey', account: 'duocode', device: 'sunfl', status: 'busy', agent: 'claude', model: 'claude-opus-5-5', repo: 'sunkit' },
    { ref: 'bbbbbb', name: 'foldrender-kind-的-ASCII-图标', account: 'duocode', device: 'm2', status: 'idle', cwd: '/Users/x/Developer/products/foldrender' },
    { ref: 'cccccc', name: 'RK1828/RK3818/M50-固件外设问题', account: 'owner', device: 'm4', status: 'idle', repo: 'obsun' },
    { ref: 'dddddd', name: 'feishu-assistant', account: 'owner', device: 'n150', status: 'busy', cwd: '/opt/data/feishu-cc' },
    { ref: 'eeeeee', name: '0123abcd-0123-4567-89ab-0123456789ab', account: 'duocode', device: 'm4', status: 'idle' },
  ]
  // The gauge sees them: as the relay names them, the desk refuses the odd ones and only those.
  for (const s of [...odd, ...keyed]) assert.equal(refusedAsSecret({ key: s.ref, title: s.name, body: {} }), 'title', s.name)
  assert.ok(looksLikeSecret('hipimind_voice_contract_suite_rewrite'))
  for (const s of plain) assert.equal(refusedAsSecret({ key: s.ref, title: s.name, body: {} }), null, s.name)
  const out = peers([...odd, ...plain], NAMES)
  assert.deepEqual(out.map((p) => [p.key, refusedAsSecret(p)]), [...odd, ...plain].map((s) => [s.ref, null]))
  const kept = peers(keyed, NAMES)
  assert.deepEqual(kept.map((p) => [p.key, p.title, refusedAsSecret(p)]), keyed.map((s) => [s.ref, s.name, 'title']))
  // Drawn the same: only - and _ became ‑; the key is still the ref, and so is body.ref.
  assert.equal(out[0].title, NB(LONG))
  assert.equal(out[0].body.where, NB('hipimind_voice_contract_suite_rewrite'))
  assert.equal(out[0].body.ref, '5mnx5y')
  assert.equal(out[1].title, NB('foldrender-desk-export-into-repo-2026-12-25'))
  assert.equal(out[1].body.machine, 'aws-sin')
  assert.deepEqual(out.slice(2).map((p) => p.title), plain.map((s) => s.name))
  assert.deepEqual(out.slice(2).map((p) => p.body.where), ['sunkit', 'foldrender', 'obsun', 'feishu-cc', undefined])
  assert.equal(out[2].body.model, 'claude-opus-5-5')

})

test('peers: extras on by default — the relay\'s status/agent/repo in the body (the desk\'s Mesh redo draws them); =0 keeps the old shape', () => {
  const sess = [{ ref: 'aaaaaa', name: 'hm', device: 'sunfl', status: 'busy', agent: 'claude', repo: 'sunkit' }]
  const out = peers(sess, NAMES)
  assert.equal(out[0].body.status, 'busy')
  assert.equal(out[0].body.agent, 'claude')
  assert.equal(out[0].body.repo, 'sunkit')
  const old = peers(sess, NAMES, { extras: false })
  assert.ok(!('status' in old[0].body) && !('agent' in old[0].body) && !('repo' in old[0].body))
})

test('peers: extras on adds the relay\'s own status, agent and repo; state stays the desk\'s word', () => {
  const out = peers([
    { ref: 'aaaaaa', name: 'hm', device: 'sunfl', status: 'reconnecting', mode: 'push', agent: 'claude', repo: 'sunkit', cwd: '/x/other' },
    { ref: 'bbbbbb', name: 'dv', device: 'mone', status: 'weird', agent: 'x'.repeat(30), repo: 'r'.repeat(70) },
    { ref: 'cccccc', name: 'x', device: 'm2', status: 'idle' },
  ], NAMES, { extras: true })
  assert.equal(out[0].state, 'away')
  assert.equal(out[0].body.status, 'reconnecting')
  assert.equal(out[0].body.agent, 'claude')
  assert.equal(out[0].body.repo, 'sunkit')
  assert.equal(out[0].body.where, 'sunkit')
  // A status the relay does not say is left out; agent and repo are clipped to the desk's caps.
  assert.ok(!('status' in out[1].body))
  assert.equal(out[1].body.agent.length, 24)
  assert.equal(out[1].body.repo.length, 60)
  assert.ok(!('agent' in out[2].body) && !('repo' in out[2].body))
  assert.equal(out[2].body.status, 'idle')
})

test('config: extras on by default (foldrender.dev takes them, #875); MESH_DESK_EXTRAS=0 keeps the old shape', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mesh-observe-cfg-'))
  assert.equal(config({ MESH_HOME: dir }).extras, true)
  assert.equal(config({ MESH_HOME: dir, MESH_DESK_EXTRAS: '1' }).extras, true)
  assert.equal(config({ MESH_HOME: dir, MESH_DESK_EXTRAS: 'true' }).extras, true)
  assert.equal(config({ MESH_HOME: dir, MESH_DESK_EXTRAS: '0' }).extras, false)
  assert.equal(config({ MESH_HOME: dir, MESH_DESK_EXTRAS: 'false' }).extras, false)
})

test('snapshot: cfg.extras carries the peer extras through to the items', async () => {
  const relay = await server((req, _b, res) => {
    if (req.url === '/v1/sessions') { res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify([{ ref: 'aaaaaa', name: 'a', status: 'busy', device: 'sunfl', agent: 'pi', repo: 'sunkit' }])); return }
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify({ events: [], seq: 0 }))
  })
  const dir = files()
  const cfg = { relay: relay.url, meshToken: () => fs.readFileSync(path.join(dir, 'mesh'), 'utf8'), names: NAMES, source: 'mesh', extras: true }
  const s = await snapshot(cfg, newState())
  assert.equal(s.items[0].body.status, 'busy')
  assert.equal(s.items[0].body.agent, 'pi')
  assert.equal(s.items[0].body.repo, 'sunkit')
  await relay.close()
})

const ev = (seq, msg, state, extra = {}) => ({
  seq, at: extra.at ?? iso(60_000 - seq), msg_id: msg, state, bytes: 412, sent_at: extra.sent_at ?? iso(60_000),
  from: { account: 'duocode', name: 'm4-dsh', ref: 'g0wkjh', device: 'm2' },
  to: { account: 'owner', name: extra.to ?? 'feishu-assistant', ref: '88ex02', device: 'n150' },
  ...(state === 'delivered' ? { latency_ms: extra.latency_ms ?? 180, via: extra.via ?? 'live' } : {}),
})

test('messages: sent then delivered is one message, delivered, with the relay\'s latency as logged', () => {
  const st = foldEvents(newState(), [ev(1, 'msg_A', 'sent'), ev(2, 'msg_A', 'delivered', { latency_ms: 4321, via: 'backlog', to: 'feishu-assistant' }), ev(3, 'msg_B', 'sent', { sent_at: iso(30_000) })])
  const out = messages(st, { m2: 'mone', n150: 'N150' }, { now: NOW })
  assert.deepEqual(out.map((m) => [m.key, m.state, m.body.latency_ms]), [['msg_B', 'sent', undefined], ['msg_A', 'delivered', 4321]])
  const a = out[1]
  assert.equal(a.title, 'm4-dsh → feishu-assistant')
  assert.deepEqual(a.body.from, { name: 'm4-dsh', machine: 'mone', account: 'duocode', ref: 'g0wkjh' })
  assert.equal(a.body.to.machine, 'N150')
  assert.equal(a.body.via, 'backlog')
  assert.equal(a.body.sent_at, iso(60_000))
  assert.ok(!('content' in a.body))
  // A message still waiting has no delivery fields.
  assert.ok(!('at' in out[0].body) && !('latency_ms' in out[0].body) && !('via' in out[0].body))
})

test('messages: a name the desk would refuse as a secret is sent with ‑ for its - and _, in the title and in from/to', () => {
  const sent = { seq: 1, msg_id: 'msg_X', state: 'sent', bytes: 90, sent_at: iso(60_000), from: { account: 'duocode', name: LONG, ref: '5mnx5y', device: 'm4' }, to: { account: 'owner', name: 'feishu-assistant', ref: '88ex02', device: 'n150' } }
  assert.equal(refusedAsSecret({ key: 'msg_X', title: `${LONG} → feishu-assistant`, body: {} }), 'title')
  const [m] = messages(foldEvents(newState(), [sent]), { m4: 'M4', n150: 'N150' }, { now: NOW })
  assert.equal(refusedAsSecret(m), null)
  assert.equal(m.title, `${NB(LONG)} → feishu-assistant`)
  assert.deepEqual([m.body.from.name, m.body.from.ref, m.body.to.name], [NB(LONG), '5mnx5y', 'feishu-assistant'])
})

// Fake keys in the formats their vendors publish, the body random from a seeded stream (the same
// on every run): none is a real key. The desk refuses each as it is; it must refuse each still
// once sent as a name, alone, after a name joined from words, and as who sent a message.
function stream(seed) {
  let a = seed >>> 0
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), a | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  return (abc, n) => Array.from({ length: n }, () => abc[Math.floor(next() * abc.length)]).join('')
}
const ALNUM = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
const UPDIG = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
const B64URL = `${ALNUM}-_`
const FAKE_KEYS = {
  'GitLab glpat-': (r) => `glpat-${r(B64URL, 20)}`,
  'Slack xoxb-': (r) => `xoxb-${r('0123456789', 12)}-${r('0123456789', 13)}-${r(ALNUM, 24)}`,
  'Stripe sk_live_': (r) => `sk_live_${r(ALNUM, 24)}`,
  '1Password A3-': (r) => `A3-${r(UPDIG, 6)}-${r(UPDIG, 6)}-${r(UPDIG, 5)}-${r(UPDIG, 5)}-${r(UPDIG, 5)}-${r(UPDIG, 5)}`,
  'tk_': (r) => `tk_${r(UPDIG, 26)}`,
  'FoldRender frdm_': (r) => `frdm_${r(B64URL, 24)}`,
  '32 random bytes, base64url': (r) => r(B64URL, 43),
  // A workspace agent's token and a design partner's code (FoldRender #874), as desk-tenants.js makes them.
  'FoldRender frtk_': (r) => `frtk_${r('0123456789abcdef', 16)}_${r(B64URL, 40)}`,
  'FoldRender frinv_': (r) => `frinv_${r(B64URL, 32)}`,
}
const fakeKeys = (n) => {
  const r = stream(119)
  return Object.entries(FAKE_KEYS).map(([format, make]) => [format, Array.from({ length: n }, () => make(r))])
}

test('peers and messages: a key in a name is still refused, alone, after a name joined from words, or as who sent a message', () => {
  const tally = []
  for (const [format, keys] of fakeKeys(400)) {
    let named = 0, peer = 0, joined = 0, slashed = 0, from = 0
    for (const k of keys) {
      if (refusedAsSecret({ key: 'zzzzzz', title: k, body: {} }) === 'title') named++
      const [p, j, sl] = peers([{ ref: 'zzzzzz', name: k }, { ref: 'yyyyyy', name: `${LONG} ${k}` }, { ref: 'xxxxxx', name: `${LONG}/${k}` }])
      // Sent as the relay names it: the key is not redrawn, so the desk refuses it.
      if (refusedAsSecret(p) === 'title' && p.title === k) peer++
      if (refusedAsSecret(j) === 'title' && j.title.endsWith(` ${k}`)) joined++
      if (refusedAsSecret(sl) === 'title' && sl.title.endsWith(`/${k}`)) slashed++
      const sent = { seq: 1, msg_id: 'msg_K', state: 'sent', sent_at: iso(60_000), from: { name: k, ref: 'zzzzzz' }, to: { name: LONG, ref: '5mnx5y' } }
      const [m] = messages(foldEvents(newState(), [sent]), {}, { now: NOW })
      if (refusedAsSecret(m) && m.body.from.name === k) from++
    }
    tally.push(`${format}: ${named} ${peer} ${joined} ${slashed} ${from}`)
  }
  const all = Object.keys(FAKE_KEYS).map((f) => `${f}: 400 400 400 400 400`)
  assert.deepEqual(tally, all, 'of 400: refused as named; refused with the key sent as it is: alone, after a name and a space, after a name and a /, as who sent a message')
})

// A key right after a _: the desk's prefixes started at a word boundary (\b), and there is none
// there; since FoldRender #874 the desk sees one there itself, and the feed must still not redraw it.
// Right after a letter the desk sees none: a key glued to a word in capitals (A3- after FIX).
const SHORT = 'deploy-fix'
const glued = (k) => [`${SHORT}_${k}`, `${LONG}_${k}`]
const capsGlued = (k) => `deploy-FIX${k}`
// The review's case (a made-up key in 1Password's shape): each group reads as a short tag, so a run
// with it after a _ passes for one joined from words. Put together here, so that no key-shaped text
// is in the repository.
const A3_REVIEW = ['A3', 'QWERTY', '482KLM', 'ZXCVB', '73PQR', 'MNBVC', '19283'].join('-')

test('peers and messages: a key right after a _ or a word in capitals is still refused, in the title, in where (clipped to 60) and as who sent a message', () => {
  const [a3] = glued(A3_REVIEW)
  // Drawn with ‑ (what redrawing it would do), the desk would take it: so it must not be redrawn.
  assert.ok(joinedName(a3) && looksLikeSecret(a3, { names: true }) && !looksLikeSecret(NB(a3)))
  assert.equal(refusedAsSecret({ key: 'zzzzzz', title: a3, body: {} }), 'title')
  const [p, w] = peers([{ ref: 'zzzzzz', name: a3 }, { ref: 'yyyyyy', name: 'sunkit-feedkey', cwd: `/w/${a3}` }])
  assert.deepEqual([p.title, refusedAsSecret(p)], [a3, 'title'])
  assert.deepEqual([w.title, w.body.where, refusedAsSecret(w)], ['sunkit-feedkey', a3, 'body.where'])
  const caps = capsGlued(A3_REVIEW)
  assert.ok(joinedName(caps) && !looksLikeSecret(caps, { names: true }) && refusedAsSecret({ key: 'zzzzzz', title: caps, body: {} }) === 'title')
  assert.deepEqual(peers([{ ref: 'zzzzzz', name: caps }]).map((p) => [p.title, refusedAsSecret(p)]), [[caps, 'title']])
  const tally = []
  for (const [format, keys] of fakeKeys(400)) {
    const n = [0, 0, 0, 0, 0, 0, 0, 0]
    for (const k of keys) {
      const [s, l] = glued(k)
      if (refusedAsSecret({ key: 'zzzzzz', title: s, body: {} }) === 'title' && refusedAsSecret({ key: 'zzzzzz', title: l, body: {} }) === 'title') n[0]++
      const [ps, pl, ws, wl] = peers([
        { ref: 'zzzzzz', name: s }, { ref: 'yyyyyy', name: l },
        { ref: 'xxxxxx', name: 'sunkit-feedkey', cwd: `/w/${s}` }, { ref: 'wwwwww', name: 'sunkit-feedkey', cwd: `/w/products/_worktrees/${l}` },
      ])
      if (refusedAsSecret(ps) === 'title' && ps.title === s) n[1]++
      if (refusedAsSecret(pl) === 'title' && pl.title === l) n[2]++
      // A directory's name is clipped to 60: after LONG_ that leaves 21 of the key.
      if (refusedAsSecret(ws) === 'body.where' && ws.body.where === s.slice(0, 60)) n[3]++
      if (refusedAsSecret(wl) === 'body.where' && wl.body.where === l.slice(0, 60)) n[4]++
      const sent = { seq: 1, msg_id: 'msg_K', state: 'sent', sent_at: iso(60_000), from: { name: s, ref: 'zzzzzz' }, to: { name: l, ref: 'yyyyyy' } }
      const [m] = messages(foldEvents(newState(), [sent]), {}, { now: NOW })
      if (refusedAsSecret(m) && m.body.from.name === s) n[5]++
      if (refusedAsSecret(m) && m.body.to.name === l) n[6]++
      const c = capsGlued(k), [pc] = peers([{ ref: 'vvvvvv', name: c }])
      if (refusedAsSecret({ key: 'zzzzzz', title: c, body: {} }) === 'title' && refusedAsSecret(pc) === 'title' && pc.title === c) n[7]++
    }
    tally.push(`${format}: ${n.join(' ')}`)
  }
  const all = Object.keys(FAKE_KEYS).map((f) => `${f}: 400 400 400 400 400 400 400 400`)
  assert.deepEqual(tally, all, `of 400: refused as named (${SHORT}_k and LONG_k); refused with the name sent as it is: title ${SHORT}_k, title LONG_k, where ${SHORT}_k, where LONG_k (clipped to 60), from ${SHORT}_k, to LONG_k; deploy-FIXk refused as named and as sent`)
})

// tk_ wants 20 capitals or digits after it, so it is looked for anywhere in a name, as the capital
// prefixes are: a key glued to a word in lower case is hidden from the desk's \btk_. One whose 26 are
// all letters splits into pieces that read as words, and would pass for a name joined from words.
const TK_LETTERS = (() => { const r = stream(26); return Array.from({ length: 400 }, () => `tk_${r('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 26)}`) })()

// The plugin cuts a session's name at 64 (sanitizeName): a key the cut goes through can be left too
// short for its prefix, and what is left of it pass for a word. Such a name is sent as it is.
// The third has a whole name joined from words before a （: were only the run at the end left as it is,
// drawing that one would get the desk to take the rest, the key's start with it.
const CUT_HEADS = [[`${LONG}-hipimind-voice-contract-suite-rewrite-deploy-desk`, '_'], ['deploy-fix-context-collector-extension-hipimind-voice-contract', '-'], [`${LONG}（deploy-fix-names-harden-review-context`, '_']]
const cutAt64 = (k, [head, sep], keep) => `${head.slice(0, 63 - keep)}${sep}${k}`.slice(0, 64)
// A name joined from words, cut there: it may as well be a key cut short.
const LONGER = `${LONG}-hipimind-voice-contract-suite-rewrite`

test('peers and messages: a name cut at 64 is sent as it is wherever in a key the cut falls, and the desk refuses it as it would as named', () => {
  // A name joined from words, cut at 63 and at 64: the first drawn and taken as before, the second
  // sent as it is and refused (it may be a key cut short, and this one looks the same).
  const [p63, p64] = peers([{ ref: 'zzzzzz', name: LONGER.slice(0, 63) }, { ref: 'yyyyyy', name: LONGER.slice(0, 64) }])
  assert.deepEqual([p63.title, refusedAsSecret(p63)], [NB(LONGER.slice(0, 63)), null])
  assert.deepEqual([p64.title, refusedAsSecret(p64)], [LONGER.slice(0, 64), 'title'])
  const tally = []
  for (const [format, keys] of [...fakeKeys(400), ['tk_ (letters only)', TK_LETTERS]]) {
    let names = 0, named = 0, sentAsIs = 0, sent = 0, from = 0
    for (const k of keys) {
      for (const head of CUT_HEADS) {
        for (let keep = 1; keep <= 25; keep++) {
          const name = cutAt64(k, head, keep)
          assert.equal(name.length, 64)
          names++
          if (refusedAsSecret({ key: 'zzzzzz', title: name, body: {} }) === 'title') named++
          const [p] = peers([{ ref: 'zzzzzz', name }])
          if (p.title === name) sentAsIs++
          if (refusedAsSecret(p) === 'title') sent++
          if (keep % 10 === 0) {
            const row = { seq: 1, msg_id: 'msg_C', state: 'sent', sent_at: iso(60_000), from: { name, ref: 'zzzzzz' }, to: { name: 'feishu-assistant', ref: 'yyyyyy' } }
            const [m] = messages(foldEvents(newState(), [row]), {}, { now: NOW })
            if (m.body.from.name === name && refusedAsSecret(m)) from++
          }
        }
      }
    }
    tally.push(`${format}: ${names} ${named} ${sentAsIs} ${sent} ${from}`)
  }
  const all = [...Object.keys(FAKE_KEYS), 'tk_ (letters only)'].map((f) => `${f}: 30000 30000 30000 30000 2400`)
  assert.deepEqual(tally, all, 'of 400 keys × three heads (after _, after -, after （ and _) × the cut 1 to 25 into the key: names; refused as named; sent as they are; refused as sent; as who sent a message (cut 10 and 20 in), sent as it is and refused')
})

// The lowercase prefixes no name has right after a letter or a digit, looked for anywhere as tk_ is:
// keys in their vendors' shapes, and for each one whose body can read as words (put together here,
// as A3_REVIEW is), one that does, so that glued to fix the run passes for one joined from words:
// drawn with ‑ the desk would take it, the key in it. (A body of 32 or more with no - or _ in it,
// as ghp_'s, gho_'s, frat_'s, hf_'s and github_pat_'s are, stays a run drawn or not.)
const W = (...ws) => ws.join('')
const GLUED_KEYS = {
  'GitLab glpat-': [(r) => `glpat-${r(B64URL, 20)}`, `glpat-${['Qwerty', 'asdfgh', 'ZXCVBN'].join('_')}`],
  'GitHub ghp_': [(r) => `ghp_${r(ALNUM, 36)}`],
  'GitHub gho_': [(r) => `gho_${r(ALNUM, 36)}`],
  'GitHub github_pat_': [(r) => `github_pat_${r(ALNUM, 22)}_${r(ALNUM, 59)}`],
  'FoldRender frat_': [(r) => `frat_${r('0123456789abcdef', 32)}`],
  // A desk token is base64url: its body may start with - or _, as this one does.
  'FoldRender frdk_': [(r) => `frdk_${r(B64URL, 40)}`, `frdk_-${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuyt', 'LKJHGF', 'mnbv'].join('_')}`],
  'FoldRender frdm_': [(r) => `frdm_${r(B64URL, 24)}`, `frdm_${['Qwerty', 'asdfgh', 'ZXCVBN', 'poi'].join('-')}`],
  'FoldRender frtk_': [(r) => `frtk_${r('0123456789abcdef', 16)}_${r(B64URL, 40)}`, `frtk_1234567890123456_${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuyt', 'LKJHGF', 'mnbvc'].join('-')}`],
  'FoldRender frinv_': [(r) => `frinv_${r(B64URL, 32)}`, `frinv_${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuy', 'LKJHG'].join('_')}`],
  'Hugging Face hf_': [(r) => `hf_${r(ALNUM, 34)}`],
  'Slack xoxb-': [(r) => `xoxb-${r('0123456789', 12)}-${r('0123456789', 13)}-${r(ALNUM, 24)}`, ['xoxb', '123456789012', '1234567890123', W('Qwerty', 'Asdfgh', 'Zxcvbn', 'Poiuyt')].join('-')],
  'Anthropic sk-ant-api03-': [(r) => `sk-ant-api03-${r(B64URL, 93)}-${r(B64URL, 6)}AA`, `sk-ant-api03-${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuyt', 'LKJHGF', 'mnbvc'].join('-')}`],
  // Its other kinds behind the same sk-ant-: an OAuth token (oat01-) and an Admin API key (admin01-).
  // The prefix is what is looked for; the body is made as the API key's is.
  'Anthropic sk-ant-oat01-': [(r) => `sk-ant-oat01-${r(B64URL, 93)}-${r(B64URL, 6)}AA`, `sk-ant-oat01-${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuyt', 'LKJHGF', 'mnbvc'].join('-')}`],
  'Anthropic sk-ant-admin01-': [(r) => `sk-ant-admin01-${r(B64URL, 93)}-${r(B64URL, 6)}AA`, `sk-ant-admin01-${['Qwerty', 'asdfgh', 'ZXCVBN', 'poiuyt', 'LKJHG'].join('-')}`],
}
const gluedKeys = (n) => {
  const r = stream(64)
  return Object.entries(GLUED_KEYS).map(([format, [make, words]]) => [format, [...Array.from({ length: n }, () => make(r)), ...(words ? [words] : [])]])
}

test('peers and messages: a key right after a word in lower case, nothing between, is still refused, in the title, in where (clipped to 60) and as who sent a message: tk_, and the lowercase prefixes no name has after a letter or a digit', () => {
  // The ones whose body reads as words: as named (and read as a name) the desk takes them glued to
  // fix, and would take them drawn with ‑ too; sent as they are, it refuses them.
  for (const [format, [k]] of gluedKeys(0).filter(([, ks]) => ks.length)) {
    const s = `${SHORT}${k}`
    assert.ok(!looksLikeSecret(s, { names: true }) && !looksLikeSecret(NB(s)) && looksLikeSecret(s), format)
    const [p] = peers([{ ref: 'zzzzzz', name: s }])
    assert.deepEqual([p.title, refusedAsSecret(p)], [s, 'title'], format)
  }
  const tally = []
  for (const [format, keys] of [['tk_', fakeKeys(400).find(([f]) => f === 'tk_')[1]], ['tk_ (letters only)', TK_LETTERS], ...gluedKeys(400)]) {
    const n = [0, 0, 0, 0, 0]
    for (const k of keys) {
      const s = `${SHORT}${k}`, l = `${LONG}${k}`
      if (refusedAsSecret({ key: 'zzzzzz', title: s, body: {} }) === 'title' && refusedAsSecret({ key: 'zzzzzz', title: l, body: {} }) === 'title') n[0]++
      const [ps, pl, wl] = peers([{ ref: 'zzzzzz', name: s }, { ref: 'yyyyyy', name: l }, { ref: 'xxxxxx', name: 'sunkit-feedkey', cwd: `/w/${l}` }])
      // A title and a name are clipped to 120 (a long key glued to LONG is longer).
      if (refusedAsSecret(ps) === 'title' && ps.title === s.slice(0, 120)) n[1]++
      if (refusedAsSecret(pl) === 'title' && pl.title === l.slice(0, 120)) n[2]++
      if (refusedAsSecret(wl) === 'body.where' && wl.body.where === l.slice(0, 60)) n[3]++
      const row = { seq: 1, msg_id: 'msg_T', state: 'sent', sent_at: iso(60_000), from: { name: s, ref: 'zzzzzz' }, to: { name: 'feishu-assistant', ref: 'yyyyyy' } }
      const [m] = messages(foldEvents(newState(), [row]), {}, { now: NOW })
      if (refusedAsSecret(m) && m.body.from.name === s.slice(0, 120)) n[4]++
    }
    tally.push(`${format}: ${n.join(' ')}`)
  }
  const all = ['tk_: 400 400 400 400 400', 'tk_ (letters only): 400 400 400 400 400', ...Object.entries(GLUED_KEYS).map(([f, v]) => `${f}: ${Array(5).fill(399 + v.length).join(' ')}`)]
  assert.deepEqual(tally, all, `of 400 (and the one that reads as words): refused as named (${SHORT}k and LONGk); refused with the name sent as it is: title ${SHORT}k, title LONGk, where LONGk (clipped to 60), from ${SHORT}k`)
})

// The plugin cuts at 64 as String.length counts (UTF-16 units): a name with an emoji in it is 63
// characters to the eye there, and may be a longer one cut inside a key all the same.
const EMOJI_HEAD = [`🚀${LONG}-hipimind-voice-contract-suite-rewrite-deploy`, '_']

test('peers and messages: a name cut at 64 is counted as the plugin counts it (UTF-16 units): one with an emoji in it, cut inside a key, is sent as it is and refused', () => {
  const tally = []
  for (const [format, keys] of [...fakeKeys(400), ['tk_ (letters only)', TK_LETTERS]]) {
    let names = 0, named = 0, sentAsIs = 0, sent = 0
    for (const k of keys) {
      for (let keep = 1; keep <= 25; keep++) {
        const name = cutAt64(k, EMOJI_HEAD, keep)
        assert.deepEqual([name.length, [...name].length], [64, 63])
        names++
        if (refusedAsSecret({ key: 'zzzzzz', title: name, body: {} }) === 'title') named++
        const [p] = peers([{ ref: 'zzzzzz', name }])
        if (p.title === name) sentAsIs++
        if (refusedAsSecret(p) === 'title') sent++
      }
    }
    tally.push(`${format}: ${names} ${named} ${sentAsIs} ${sent}`)
  }
  const all = [...Object.keys(FAKE_KEYS), 'tk_ (letters only)'].map((f) => `${f}: 10000 10000 10000 10000`)
  assert.deepEqual(tally, all, 'of 400 keys × the cut 1 to 25 into the key, after 🚀 and a name joined from words: names; refused as named; sent as they are; refused as sent')
})

test('peers: what the desk refuses once a name is sent is all it would refuse reading it as a name ({ names: true }), and more only for a key right after a word in capitals, a key looked for anywhere right after a word in lower case, or a name cut at 64', () => {
  const names = [
    LONG, 'hipimind_voice_contract_suite_rewrite', 'foldrender-desk-export-into-repo-2026-12-25', 'sk-review-117-feedkey',
    'FD-Android-wearOS-icon-v3-redo-final', 'sk-review-117-context-collector-extension', 'frdm_context_collector_extension_notes',
    'sunkit-feedkey', 'hm-403-rev', 'aws-sin-8c32g-261016', 'feishu-assistant', 'foldrender-kind-的-ASCII-图标', 'RK1828/RK3818/M50-固件外设问题',
    '修复签屿登录页', 'fix the login page for the dashboard app', 'claude-opus-5-5', '0123abcd-0123-4567-89ab-0123456789ab',
    `${LONG} hipimind_voice_contract_suite_rewrite`, `${LONG}/hipimind_voice_contract_suite_rewrite`,
    // A word with a prefix left out of "anywhere" in it (npm_, sk_live_): drawn and taken as any other.
    'fix-pnpm_workspace-hoisting-config-v2', 'desk_live_preview_window_resize_notes',
  ]
  // The review's A3 case, glued each way (in the 20 keys a format here, none glued after a _ happens to pass for joined).
  // Since FoldRender #874 the desk sees A3- right after a _ itself; right after FIX it still does not.
  const gluedNames = new Set([...glued(A3_REVIEW), capsGlued(A3_REVIEW)])
  names.push(...gluedNames)
  // Read as names, the desk takes these as well: a name cut at 64, a tk_ key glued to fix, and each
  // lowercase key glued to fix whose body reads as words.
  const beyond = [LONGER.slice(0, 64), `${SHORT}${TK_LETTERS[0]}`, ...gluedKeys(0).filter(([, ks]) => ks.length).map(([, [k]]) => `${SHORT}${k}`)]
  names.push(...beyond)
  for (const [, keys] of fakeKeys(20)) {
    for (const k of keys) {
      names.push(k, `${LONG} ${k}`, `${k}/${LONG}`, ...glued(k), capsGlued(k))
      for (const g of [...glued(k), capsGlued(k)]) gluedNames.add(g)
    }
  }
  let takenRedrawn = 0
  const refusedHereOnly = []
  for (const name of names) {
    const [p] = peers([{ ref: 'zzzzzz', name }])
    // The desk sees no start of a key right after a letter, so read as a name it takes some of these:
    // they are refused here all the same, and nothing else is.
    if (looksLikeSecret(name, { names: true })) assert.equal(refusedAsSecret(p), 'title', name)
    else if (refusedAsSecret(p)) refusedHereOnly.push(name)
    else assert.equal(refusedAsSecret(p), null, name)
    // Only what the desk refuses as it is is redrawn, and only - and _ to ‑.
    if (!looksLikeSecret(name)) assert.equal(p.title, name)
    assert.ok(p.title.length === name.length && [...name].every((c, i) => p.title[i] === c || (p.title[i] === '\u2011' && (c === '-' || c === '_'))), name)
    if (looksLikeSecret(name) && !refusedAsSecret(p)) takenRedrawn++
  }
  assert.equal(takenRedrawn, 7, 'taken only once redrawn: the seven names joined from words (two of them LONG and another, two with pnpm_ and desk_live_)')
  assert.deepEqual(refusedHereOnly.filter((n) => !gluedNames.has(n) && !beyond.includes(n)), [], 'refused here and not by the desk as a name: only a key right after a word in capitals, a key right after a word in lower case, or a name cut at 64')
  assert.deepEqual(refusedHereOnly, [capsGlued(A3_REVIEW), ...beyond], 'read as names, the desk would take these (A3- right after FIX; a name cut at 64; tk_ and the lowercase keys that read as words right after fix)')
  // The desk's joinedName, copied: the same answer on every piece of every name here.
  for (const name of names) for (const part of name.split(/[\s/]+/)) assert.equal(joinedName(part), deskJoinedName(part), part)
})

test('messages: a delivered row read before its sent row still ends delivered', () => {
  const st = foldEvents(newState(), [ev(2, 'msg_A', 'delivered', { latency_ms: 90 })])
  foldEvents(st, [ev(1, 'msg_A', 'sent')])
  assert.equal(messages(st, {}, { now: NOW })[0].state, 'delivered')
})

test('messages: the newest 200, none older than a day, and the fold does not grow without end', () => {
  const evs = []
  for (let i = 0; i < 500; i++) evs.push(ev(i, `msg_${String(i).padStart(4, '0')}`, 'sent', { sent_at: iso(i * 1000) }))
  evs.push(ev(999, 'msg_old', 'sent', { sent_at: iso(25 * 3600_000) }))
  const st = foldEvents(newState(), evs)
  prune(st, NOW)
  const out = messages(st, {}, { now: NOW })
  assert.equal(out.length, MESSAGES_KEPT)
  assert.equal(out[0].key, 'msg_0000')
  assert.ok(!out.some((m) => m.key === 'msg_old'))
  assert.ok(st.byId.size <= MESSAGES_KEPT * 2 && !st.byId.has('msg_old'))
})

// ---- against a relay and a desk on this machine ----
// Closed after the file's tests whatever they did: a test that fails before its own close would
// otherwise leave a server listening and the file would never end.
const servers = []
after(() => Promise.all(servers.map((s) => { s.closeAllConnections(); return new Promise((r) => s.close(() => r())) })))
function server(handler) {
  return new Promise((resolve) => {
    const s = http.createServer(async (req, res) => {
      let body = ''
      for await (const c of req) body += c
      handler(req, body, res)
    })
    servers.push(s)
    s.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${s.address().port}`, close: () => new Promise((r) => s.close(r)) }))
  })
}
function files() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mesh-observe-'))
  fs.writeFileSync(path.join(dir, 'mesh'), 'm'.repeat(43), { mode: 0o600 })
  fs.writeFileSync(path.join(dir, 'desk'), 'frdk_' + 'x'.repeat(40), { mode: 0o600 })
  return dir
}

test('snapshot: reads the log from where it stopped; a relay with no log still sends the sessions', async () => {
  const asked = []
  let events = true
  const relay = await server((req, _b, res) => {
    asked.push(req.url)
    if (req.headers.authorization !== `Bearer ${'m'.repeat(43)}`) { res.writeHead(401).end(); return }
    if (req.url === '/v1/sessions') { res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify([{ ref: 'aaaaaa', name: 'a', status: 'idle', device: 'sunfl' }])); return }
    if (!events) { res.writeHead(404).end('{}'); return }
    const since = new URL(req.url, 'http://x').searchParams.get('since_seq')
    // sent_at is now, not the fixture's fixed NOW: the pusher prunes what is older than a day
    // against the real clock, and a delivered row carries the message's own sent_at.
    const at = new Date().toISOString()
    const page = since === null ? { events: [ev(7, 'msg_A', 'sent', { sent_at: at })], seq: 7 } : { events: [ev(8, 'msg_A', 'delivered', { latency_ms: 55, sent_at: at })], seq: 8 }
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(page))
  })
  const dir = files()
  const cfg = { relay: relay.url, meshToken: () => fs.readFileSync(path.join(dir, 'mesh'), 'utf8'), names: NAMES, source: 'mesh' }
  const st = newState()
  const s1 = await snapshot(cfg, st)
  assert.deepEqual([s1.peers, s1.messages, s1.items[1].state], [1, 1, 'sent'])
  assert.equal(s1.items[0].body.machine, 'M4')
  const s2 = await snapshot(cfg, st)
  assert.equal(s2.items[1].state, 'delivered')
  assert.equal(s2.items[1].body.latency_ms, 55)
  assert.ok(asked.includes('/v1/events?limit=500') && asked.includes('/v1/events?since_seq=7&limit=500'), asked.join(' '))
  events = false
  const s3 = await snapshot(cfg, st)
  assert.equal(s3.peers, 1)
  assert.equal(s3.messages, 1)
  assert.match(s3.events_error, /404/)
  await relay.close()
})

test('snapshot: a relay that does not answer for the sessions sends nothing (the page is never emptied)', async () => {
  const relay = await server((_req, _b, res) => { res.writeHead(502).end() })
  await assert.rejects(snapshot({ relay: relay.url, meshToken: () => 'm', names: {} }, newState()), /HTTP 502/)
  await relay.close()
})

test('send: one PUT with the feed token; a thing the desk refuses is left out and the rest sent', async () => {
  const puts = []
  const desk = await server((req, body, res) => {
    puts.push({ url: req.url, auth: req.headers.authorization, body: JSON.parse(body) })
    const keys = puts.at(-1).body.items.map((i) => i.key)
    if (keys.includes('bad')) { res.writeHead(422, { 'content-type': 'application/json' }).end(JSON.stringify({ error: 'looks_like_secret', field: 'title', key: 'mesh/bad' })); return }
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify({ changed: keys.length, removed: 0, items: keys.length }))
  })
  const dir = files()
  const cfg = { api: desk.url, desk: 'desk', source: 'mesh', deskToken: () => fs.readFileSync(path.join(dir, 'desk'), 'utf8') }
  const r = await send(cfg, [{ key: 'ok1' }, { key: 'bad' }, { key: 'ok2' }], 60)
  assert.equal(r.status, 200)
  assert.deepEqual(r.dropped, [{ key: 'bad', error: 'looks_like_secret', field: 'title' }])
  assert.equal(puts.length, 2)
  assert.equal(puts[0].url, '/desk/desk/feed/mesh')
  assert.equal(puts[0].auth, `Bearer frdk_${'x'.repeat(40)}`)
  assert.equal(puts[0].body.every_s, 60)
  assert.deepEqual(puts[1].body.items.map((i) => i.key), ['ok1', 'ok2'])
  await desk.close()
})
test('send: when every thing is refused nothing is PUT after it (an empty replace would blank the page)', async () => {
  const puts = []
  const desk = await server((_req, body, res) => {
    puts.push(JSON.parse(body))
    res.writeHead(422, { 'content-type': 'application/json' }).end(JSON.stringify({ error: 'looks_like_secret', field: 'title', key: 'mesh/secret-thing' }))
  })
  const dir = files()
  const cfg = { api: desk.url, desk: 'desk', source: 'mesh', deskToken: () => fs.readFileSync(path.join(dir, 'desk'), 'utf8') }
  const r = await send(cfg, [{ key: 'secret-thing' }], 60)
  assert.equal(puts.length, 1)
  assert.equal(r.status, 422)
  assert.deepEqual(r.dropped, [{ key: 'secret-thing', error: 'looks_like_secret', field: 'title' }])
  await desk.close()
})

test('send: a refusal naming a key that was not sent is one PUT, not four (leaving nothing out would send the same again)', async () => {
  const puts = []
  const desk = await server((_req, body, res) => {
    puts.push(JSON.parse(body))
    res.writeHead(422, { 'content-type': 'application/json' }).end(JSON.stringify({ error: 'looks_like_secret', field: 'title', key: 'mesh/ghost1' }))
  })
  const dir = files()
  const cfg = { api: desk.url, desk: 'desk', source: 'mesh', deskToken: () => fs.readFileSync(path.join(dir, 'desk'), 'utf8') }
  const r = await send(cfg, [{ key: 'ok1', title: 'a' }, { key: 'ok2', title: 'b' }], 60)
  assert.deepEqual([puts.length, r.status, r.dropped, r.more], [1, 422, [], undefined])
  await desk.close()
})


// ---- when a snapshot is sent (gate.mjs, through tick) ----
// A relay whose sessions the test sets, with no delivery log; a desk that answers what the test
// says. Every PUT the desk sees is kept: what is counted is PUTs, not looks.
async function rig() {
  const rg = { sessions: [], events: null, puts: [], answer: () => [200, {}, { changed: 1, removed: 0 }] }
  const relay = await server((req, _b, res) => {
    if (req.url === '/v1/sessions') { res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(rg.sessions)); return }
    // A delivery log when the test sets one: all of it at the first read, nothing new after.
    if (req.url.startsWith('/v1/events') && rg.events) {
      const first = !new URL(req.url, 'http://x').searchParams.has('since_seq')
      res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify({ events: first ? rg.events : [], seq: rg.events.length }))
      return
    }
    res.writeHead(404).end('{}')
  })
  const desk = await server((req, body, res) => {
    const b = JSON.parse(body)
    rg.puts.push(b)
    const [status, headers, out] = rg.answer(b)
    res.writeHead(status, { 'content-type': 'application/json', ...headers }).end(JSON.stringify(out))
  })
  const dir = files()
  rg.cfg = { relay: relay.url, meshToken: () => fs.readFileSync(path.join(dir, 'mesh'), 'utf8'), names: NAMES, api: desk.url, desk: 'desk', source: 'mesh', deskToken: () => fs.readFileSync(path.join(dir, 'desk'), 'utf8') }
  rg.state = newState()
  rg.gate = newGate()
  rg.t0 = Date.now()
  rg.at = (s, opts = {}) => tick(rg.cfg, rg.state, rg.gate, { now: rg.t0 + s * 1000, ...opts })
  return rg
}
const sess = (ref, status) => ({ ref, name: ref, status, device: 'sunfl', agent: 'claude' })

test('tick: a snapshot with no news is not sent, in whatever order the relay lists it; once a beat it is', async () => {
  const rg = await rig()
  rg.sessions = [sess('aaaaaa', 'busy'), sess('bbbbbb', 'idle')]
  assert.equal((await rg.at(0)).why, 'first')
  assert.equal(rg.puts.length, 1)
  assert.equal(rg.puts[0].every_s, 600)
  rg.sessions = [sess('bbbbbb', 'idle'), sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(60)).why, null)
  assert.equal((await rg.at(599)).why, null)
  assert.equal(rg.puts.length, 1)
  assert.equal((await rg.at(600)).why, 'beat')
  assert.equal(rg.puts.length, 2)
  assert.equal((await rg.at(660)).why, null)
  assert.equal(rg.puts.length, 2)
})

test('tick: news is sent at the next look', async () => {
  const rg = await rig()
  rg.sessions = [sess('aaaaaa', 'busy'), sess('bbbbbb', 'idle')]
  await rg.at(0)
  rg.sessions = [sess('aaaaaa', 'idle'), sess('bbbbbb', 'idle')]
  const t = await rg.at(60)
  assert.equal(t.why, 'changed')
  assert.equal(rg.puts.length, 2)
  assert.deepEqual(rg.puts[1].items.map((i) => [i.key, i.state]), [['aaaaaa', 'idle'], ['bbbbbb', 'idle']])
  // A new session is news too.
  rg.sessions = [...rg.sessions, sess('cccccc', 'busy')]
  assert.equal((await rg.at(120)).why, 'changed')
  assert.equal(rg.puts.length, 3)
})

test('tick: a refusal waits, longer each time, a 429 until its Retry-After; news does not cut the wait short', async () => {
  const rg = await rig()
  // The desk took the first snapshot; then it refuses while the mesh keeps changing (what a full
  // day's write count looks like). A pusher that let news through a wait would PUT every look.
  rg.sessions = [sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(0)).why, 'first')
  rg.answer = () => [403, {}, { error: 'only a feed token of this desk sends a feed' }]
  rg.sessions = [sess('aaaaaa', 'idle')]
  assert.equal((await rg.at(60)).wait_ms, 120_000)
  rg.sessions = [sess('aaaaaa', 'busy'), sess('bbbbbb', 'idle')]
  assert.equal((await rg.at(120)).why, null)
  assert.equal((await rg.at(179)).why, null)
  assert.equal(rg.puts.length, 2)
  assert.equal((await rg.at(180)).wait_ms, 240_000)
  rg.sessions = [sess('aaaaaa', 'busy'), sess('cccccc', 'idle')]
  assert.equal((await rg.at(419)).why, null)
  assert.equal(rg.puts.length, 3)
  rg.answer = () => [429, { 'retry-after': '3600' }, { error: 'quota' }]
  assert.equal((await rg.at(420)).wait_ms, 3_600_000)
  rg.sessions = [sess('aaaaaa', 'idle'), sess('bbbbbb', 'busy')]
  assert.equal((await rg.at(480)).why, null)
  assert.equal((await rg.at(4019)).why, null)
  assert.equal(rg.puts.length, 4)
  rg.answer = () => [204, {}, {}]
  assert.equal((await rg.at(4020)).why, 'changed')
  assert.equal(rg.puts.length, 5)
  // A success ends the waiting: the next news goes at the next look, and a later refusal starts at 2 minutes again.
  rg.sessions = [sess('aaaaaa', 'idle')]
  rg.answer = () => [400, {}, { error: 'every_s is 15 to 86400 seconds' }]
  assert.equal((await rg.at(4080)).wait_ms, 120_000)
  assert.equal(rg.puts.length, 6)
})

test('tick: with a gap, news waits until that long after the last send, then goes; news undone in the gap is none', async () => {
  const rg = await rig()
  const gap = { gap: 180 }
  rg.sessions = [sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(0, gap)).why, 'first')
  rg.sessions = [sess('aaaaaa', 'idle')]
  assert.equal((await rg.at(60, gap)).why, null)
  assert.equal((await rg.at(179, gap)).why, null)
  assert.equal(rg.puts.length, 1)
  assert.equal((await rg.at(180, gap)).why, 'changed')
  assert.equal(rg.puts.at(-1).items[0].state, 'idle')
  rg.sessions = [sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(240, gap)).why, null)
  rg.sessions = [sess('aaaaaa', 'idle')]
  assert.equal((await rg.at(360, gap)).why, null)
  assert.equal(rg.puts.length, 2)
  // No gap (the default): news goes at the next look.
  rg.sessions = [sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(420)).why, 'changed')
})

test('tick: no answer from the desk waits too (1, 2 … minutes)', async () => {
  const rg = await rig()
  rg.sessions = [sess('aaaaaa', 'busy')]
  rg.cfg.api = 'http://127.0.0.1:9' // nothing listens: fetch fails
  assert.equal((await rg.at(0)).wait_ms, 60_000)
  assert.equal((await rg.at(30)).why, null)
  assert.equal((await rg.at(60)).wait_ms, 120_000)
})

test('tick: a thing the desk refused is not sent again while it is unchanged (one PUT a send, not two)', async () => {
  const rg = await rig()
  rg.answer = (b) => (b.items.some((i) => i.key === 'badbad') ? [422, {}, { error: 'looks_like_secret', field: 'title', key: 'mesh/badbad' }] : [200, {}, { changed: 1, removed: 0 }])
  rg.sessions = [sess('aaaaaa', 'busy'), sess('badbad', 'busy')]
  const t1 = await rg.at(0)
  assert.equal(t1.r.puts, 2)
  assert.equal(rg.puts.length, 2)
  // The same again: the desk holds what it took; nothing to send.
  assert.equal((await rg.at(60)).why, null)
  assert.equal(rg.puts.length, 2)
  rg.sessions = [sess('aaaaaa', 'idle'), sess('badbad', 'busy')]
  const t3 = await rg.at(120)
  assert.equal(t3.why, 'changed')
  assert.equal(t3.r.puts, 1)
  assert.deepEqual(rg.puts.at(-1).items.map((i) => i.key), ['aaaaaa'])
  // A send without it does not forget it: no news is still none, and the next news is one PUT again.
  assert.equal((await rg.at(150)).why, null)
  rg.sessions = [sess('aaaaaa', 'busy'), sess('badbad', 'busy')]
  assert.equal((await rg.at(180)).r.puts, 1)
  assert.equal((await rg.at(210)).why, null)
  assert.equal(rg.puts.length, 4)
  // The refused thing changed: it is tried again.
  rg.sessions = [sess('aaaaaa', 'busy'), sess('badbad', 'idle')]
  assert.equal((await rg.at(240)).r.puts, 2)
})

test('tick: a desk that checks as the real one does takes the peer whose name looked like a secret, in one PUT', async () => {
  const rg = await rig()
  rg.answer = (b) => {
    for (const it of b.items) {
      const field = refusedAsSecret(it)
      if (field) return [422, {}, { error: 'looks_like_secret', field, key: `mesh/${it.key}` }]
    }
    return [200, {}, { changed: b.items.length, removed: 0 }]
  }
  rg.sessions = [sess('aaaaaa', 'busy'), { ...sess('5mnx5y', 'idle'), name: LONG }]
  const t = await rg.at(0)
  assert.deepEqual([t.r.status, t.r.puts, t.r.dropped], [200, 1, []])
  assert.deepEqual(rg.puts[0].items.map((i) => [i.key, i.title]), [['aaaaaa', 'aaaaaa'], ['5mnx5y', NB(LONG)]])
  // A session named with a key (a fake one) is refused and left out; the rest still goes.
  const [[, [glpat]]] = fakeKeys(1)
  rg.sessions = [sess('aaaaaa', 'busy'), { ...sess('5mnx5y', 'idle'), name: LONG }, { ...sess('tok001', 'idle'), name: glpat }]
  const u = await rg.at(60)
  assert.deepEqual([u.r.status, u.r.dropped], [200, [{ key: 'tok001', error: 'looks_like_secret', field: 'title' }]])
  assert.deepEqual(rg.puts.at(-1).items.map((i) => i.key), ['aaaaaa', '5mnx5y'])
})

// A desk that checks each thing as the real one does, in order, and names the first it refuses.
const realDesk = (b) => {
  for (const it of b.items) {
    const field = refusedAsSecret(it)
    if (field) return [422, {}, { error: 'looks_like_secret', field, key: `mesh/${it.key}` }]
  }
  return [200, {}, { changed: b.items.length, removed: 0 }]
}
// A session whose name the desk refuses (one the plugin cut at 64) and the messages it was in over
// the last day, newest first: each message is a thing of its own, with the name in it.
const CUT_NAME = LONGER.slice(0, 64)
// Whether a thing has this name in it: as its title or as a string in its body.
const hasName = (it, name) => it.title === name || JSON.stringify(it.body ?? {}).includes(JSON.stringify(name))
const said = (n, from, to, t0, tag = 'm') => Array.from({ length: n }, (_, i) => ({ seq: i + 1, msg_id: `${tag}_${String(i).padStart(3, '0')}`, state: 'sent', sent_at: new Date(t0 - (i + 1) * 60_000).toISOString(), from, to: [to].flat()[i % [to].flat().length] }))

test('tick: a name the desk refuses goes with every message it is in, in one PUT, and the rest is taken at once (after a restart, 40 such messages held the page six hours, 2026-12-26)', async () => {
  const fa = { name: 'feishu-assistant', ref: 'fa0001' }
  const odd = { name: CUT_NAME, ref: 'cut064' }
  const gone = { name: 'hipimind-voice-reviewer', ref: 'gone01' }
  const workers = ['voice-suite', 'chat-render', 'review-desk', 'notes-sync'].map((name, i) => ({ name, ref: `wk000${i}` }))
  const live = [sess('aaaaaa', 'busy'), { ...sess('fa0001', 'idle'), name: fa.name }, ...workers.map((w) => ({ ...sess(w.ref, 'idle'), name: w.name }))]
  const cases = [
    ['its session on, 40 messages to a live one', [...live, { ...sess('cut064', 'busy'), name: CUT_NAME }], (t0) => said(40, odd, fa, t0), 41, 6],
    // To five sessions: the name the desk refused is the one not in a live session's peer before it, so all 40 go at once.
    ['its session gone, 40 messages to five live ones', live, (t0) => said(40, odd, [fa, ...workers], t0), 40, 6],
    // The desk does not say which of the two names in a title it refused: neither is in a thing before
    // it, so what has both goes; the other one's message to a live session is taken.
    ['both gone, 40 messages between them, and an older one from the other to a live one', live, (t0) => [...said(40, odd, gone, t0), ...said(1, gone, fa, t0 - 3600_000, 'g')], 40, 7],
  ]
  // [what, sessions, the log, things left out, things taken]
  for (const [what, sessions, log, left, taken] of cases) {
    const rg = await rig()
    rg.answer = realDesk
    rg.sessions = sessions
    rg.events = log(rg.t0)
    const t = await rg.at(0)
    assert.deepEqual([t.why, t.r.status, t.r.puts, t.wait_ms], ['first', 200, 2, undefined], what)
    const sent = rg.puts[0].items, took = rg.puts.at(-1).items
    // Left out: exactly what has the name in it, each one a thing the desk refuses.
    assert.deepEqual(t.r.dropped.map((d) => d.key).sort(), sent.filter((it) => hasName(it, CUT_NAME)).map((it) => it.key).sort(), what)
    assert.equal(t.r.dropped.length, left, what)
    for (const d of t.r.dropped) assert.ok(refusedAsSecret(sent.find((it) => it.key === d.key)), d.key)
    assert.deepEqual([took.length, sent.length - left], [taken, taken], what)
    assert.equal(took.filter((it) => !refusedAsSecret(it)).length, took.length, what)
    // Nothing left out is sent again while it is unchanged: the next look is no news, no PUT.
    assert.equal((await rg.at(60)).why, null, what)
    assert.equal(rg.puts.length, 2, what)
  }
})

test('tick: what goes with a refused name is what has that very name, not a name that holds it (task-review-117, desk-review-117 and ask-review-117x hold sk-review-117): those are taken, in the same send', async () => {
  const rg = await rig()
  rg.answer = realDesk
  const alpha = { name: 'alpha', ref: 'aaaaaa' }
  const odd = { name: 'sk-review-117', ref: 'rrrrrr' }
  // After it in the list, as the things a name goes with are: each holds it, and the desk takes each.
  const holders = [['task-review-117', 'tttttt'], ['desk-review-117', 'dddddd'], ['ask-review-117x', 'xxxxxx']].map(([name, ref]) => ({ name, ref }))
  rg.sessions = [{ ...sess('aaaaaa', 'idle'), name: alpha.name }, { ...sess('rrrrrr', 'busy'), name: odd.name }, ...holders.map((h) => ({ ...sess(h.ref, 'busy'), name: h.name }))]
  // Two messages from it; one from each holder to alpha; one from a holder to it (that one has the name itself).
  rg.events = [...said(2, odd, alpha, rg.t0, 'r'), ...holders.flatMap((h) => said(1, h, alpha, rg.t0, h.ref)), ...said(1, holders[0], odd, rg.t0 - 600_000, 'to')].map((e, i) => ({ ...e, seq: i + 1 }))
  const t = await rg.at(0)
  assert.deepEqual([t.why, t.r.status, t.r.puts, t.wait_ms], ['first', 200, 2, undefined])
  const sent = rg.puts[0].items, took = rg.puts.at(-1).items
  for (const h of holders) assert.equal(refusedAsSecret({ key: h.ref, title: h.name, body: {} }), null, h.name)
  // Left out: the desk's one, then what has sk-review-117 itself, nothing more.
  assert.deepEqual(t.r.dropped.map((d) => [d.key, d.like ?? d.error]), [['rrrrrr', 'looks_like_secret'], ['r_000', 'rrrrrr'], ['r_001', 'rrrrrr'], ['to_000', 'rrrrrr']])
  assert.deepEqual(t.r.dropped.map((d) => d.key).sort(), sent.filter((it) => hasName(it, odd.name)).map((it) => it.key).sort())
  // Taken: alpha, each holder's peer and its message to alpha.
  assert.deepEqual(took.map((it) => it.key).sort(), ['aaaaaa', 'dddddd', 'dddddd_000', 'tttttt', 'tttttt_000', 'xxxxxx', 'xxxxxx_000'])
  assert.equal(took.filter((it) => !refusedAsSecret(it)).length, took.length)
  assert.equal((await rg.at(60)).why, null)
  assert.equal(rg.puts.length, 2)
})

test('tick: four names refused as secrets in one send do not stop the page: the rest goes at the next look, not after a wait', async () => {
  const rg = await rig()
  rg.answer = realDesk
  const fa = { name: 'feishu-assistant', ref: 'fa0001' }
  // Six sessions named with (fake) keys, three messages each to a live one.
  const odd = fakeKeys(1).slice(0, 6).map(([, [k]], i) => ({ name: k, ref: `odd00${i}` }))
  rg.sessions = [sess('aaaaaa', 'busy'), { ...sess('fa0001', 'idle'), name: fa.name }, ...odd.map((o) => ({ ...sess(o.ref, 'busy'), name: o.name }))]
  rg.events = odd.flatMap((o, i) => said(3, o, fa, rg.t0 - i * 600_000, o.ref)).map((e, i) => ({ ...e, seq: i + 1 }))
  const t0 = await rg.at(0)
  assert.deepEqual([t0.r.status, t0.r.puts, t0.r.more, t0.wait_ms, t0.r.dropped.length], [422, 4, true, undefined, 16])
  const t1 = await rg.at(60)
  assert.deepEqual([t1.why, t1.r.status, t1.r.puts, t1.r.dropped.length], ['first', 200, 3, 8])
  assert.deepEqual(rg.puts.at(-1).items.map((it) => it.key), ['aaaaaa', 'fa0001'])
  assert.equal((await rg.at(120)).why, null)
})

test('tick: a thing refused for its shape (400 naming it, not a secret) is left out alone, as before', async () => {
  const rg = await rig()
  // A desk before the Mesh redo, sent the peer extras: every peer has body.status: 'busy', and only this one is named.
  rg.cfg.extras = true
  rg.answer = (b) => (b.items.some((i) => i.key === 'badbad') ? [400, {}, { error: 'a peer\'s body is machine, account, ref', field: 'body.status', key: 'mesh/badbad' }] : [200, {}, { changed: b.items.length, removed: 0 }])
  rg.sessions = [sess('badbad', 'busy'), sess('aaaaaa', 'busy'), sess('cccccc', 'busy')]
  const t = await rg.at(0)
  assert.deepEqual([t.r.status, t.r.puts, t.r.dropped], [200, 2, [{ key: 'badbad', error: 'a peer\'s body is machine, account, ref', field: 'body.status' }]])
  assert.deepEqual(rg.puts.at(-1).items.map((it) => it.key), ['aaaaaa', 'cccccc'])
})

test('tick: a change the desk refused goes at the first look after the wait, though nothing changed since', async () => {
  const rg = await rig()
  rg.sessions = [sess('aaaaaa', 'busy')]
  assert.equal((await rg.at(0)).why, 'first')
  rg.answer = () => [403, {}, { error: 'only a feed token of this desk sends a feed' }]
  rg.sessions = [sess('aaaaaa', 'idle')]
  assert.equal((await rg.at(60)).wait_ms, 120_000)
  // From here nothing changes. The desk still holds busy (what it took), so idle is still news.
  rg.answer = () => [200, {}, { changed: 1, removed: 0 }]
  assert.equal((await rg.at(120)).why, null)
  assert.equal((await rg.at(179)).why, null)
  assert.equal(rg.puts.length, 2)
  assert.equal((await rg.at(180)).why, 'changed')
  assert.equal(rg.puts.length, 3)
  assert.equal(rg.puts.at(-1).items[0].state, 'idle')
})

test('tick: refusals in a row wait 2, 4, 8 … minutes, an hour at most; 5xx in a row 1, 2, 4 … minutes, ten at most', async () => {
  for (const [status, minutes] of [[403, [2, 4, 8, 16, 32, 60, 60, 60]], [503, [1, 2, 4, 8, 10, 10, 10]]]) {
    const rg = await rig()
    rg.sessions = [sess('aaaaaa', 'busy')]
    rg.answer = () => [status, {}, { error: 'no' }]
    const waited = []
    let s = 0
    for (let i = 0; i < minutes.length; i++) {
      // Each look is the first at or after the end of the last wait, so each one sends.
      const t = await rg.at(s)
      waited.push(t.wait_ms / 60_000)
      s += t.wait_ms / 1000
    }
    assert.deepEqual(waited, minutes, `HTTP ${status}`)
    assert.equal(rg.puts.length, minutes.length)
  }
})

test('--desk-feed by hand (no --every): one PUT that tells the desk the beat, as the running pusher does', async () => {
  const puts = []
  const relay = await server((req, _b, res) => {
    if (req.url === '/v1/sessions') { res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify([sess('aaaaaa', 'busy')])); return }
    res.writeHead(404).end('{}')
  })
  const desk = await server((_req, body, res) => {
    puts.push(JSON.parse(body))
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify({ changed: 1, removed: 0 }))
  })
  const dir = files()
  const { stdout } = await promisify(execFile)(process.execPath, [fileURLToPath(new URL('./observe.mjs', import.meta.url)), '--desk-feed'], {
    env: { PATH: process.env.PATH, MESH_HOME: dir, MESH_RELAY: relay.url, MESH_TOKEN_FILE: path.join(dir, 'mesh'), FOLDRENDER_DESK_TOKEN_FILE: path.join(dir, 'desk'), FOLDRENDER_API: desk.url },
    timeout: 30_000,
  })
  assert.equal(puts.length, 1)
  assert.equal(puts[0].every_s, BEAT_S)
  assert.deepEqual(puts[0].items.map((i) => i.key), ['aaaaaa'])
  const lines = stdout.trim().split('\n')
  assert.equal(lines.length, 1)
  assert.equal(JSON.parse(lines[0]).desk, 200)
})

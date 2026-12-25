// The desk's own check for what looks like a secret, for the tests only (observe.test.mjs): what
// it refuses in a feed thing, so a test can put what feed.mjs sends through it. Copied as it
// stands from FoldRender workers/artifacts/src/desk.js at 503e2216 (the same lines as at 9ff98031,
// #874: a prefix after any character but a letter or a digit, frtk_ and frinv_): lines 145, 163,
// 165-286, 311-312, 336-338, 360-371. refusedAsSecret is cleanItem's and cleanBody's checks of a
// feed thing's strings (desk.js 375-409, 415-430): the product is asked whole, then cut to 24.
// Copy it again when the desk's rule changes.
const KEY_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$/;
const squash = (s) => String(s ?? "").replace(/[\s\u00a0]+/g, " ").trim();

// Looks like a secret: the prefixes of the keys we and our vendors issue, a
// private key, a JWT, a page link's key, a mesh token, or a long run of
// random-looking characters.
// A prefix starts a key wherever no letter or digit is just before it: after a
// space, a -, a /, a _, a : or =, a quote, a bracket, a Chinese character
// (密钥sk-…). Not \b: _ is a word character, so \b saw no start in x_glpat-… or
// deploy-fix_A3-…, and a key too short for a random run (x_glpat- and 20 is 28
// characters) was let through whole (2026-12-26). A letter or a digit before
// it still makes it part of a word: desk-memory, task-runner. The cost, taken
// by choice: a word, a _ and a prefix with a body long enough for a key is
// taken for one (fix_npm_packages, load_hf_tokenizer); none was found in the
// desk's own strings, note names or branch names. MASK_RES is made from this
// list, so such a key is hidden where it stands: x_[hidden].
const prefixed = (...res) => res.map((re) => new RegExp(`(?<![A-Za-z0-9])${re.source}`));
const SECRET_RES = [
  ...prefixed(/sk-[A-Za-z0-9_-]{8,}/, /ghp_[A-Za-z0-9]{8,}/, /github_pat_/, /gh[ousr]_[A-Za-z0-9]{8,}/, /frat_[A-Za-z0-9]/, /frdk_[A-Za-z0-9]/),
  ...prefixed(/AKIA[0-9A-Z]{12,}/, /ASIA[0-9A-Z]{12,}/, /xox[abprs]-/), /-----BEGIN [A-Z ]*KEY/,
  // A JWT starts where a run of its characters starts: tried at every eyJ of
  // one long run (eyJ-eyJ-…), the match would go back over the run each time.
  /(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/,
  /[?&]k=[A-Za-z0-9_-]{6,}/, ...prefixed(/tk_[0-9A-Z]{20,}/),
  // The prefixes the first list missed, found by trying current token formats
  // through it (2026-10-29): a GitLab personal token (glpat- and 20 characters
  // is 26, under the 32 a random run takes), a Google key, a Stripe live
  // secret, Hugging Face, npm, SendGrid, and our own machine tokens (frdm_).
  // The CLI's PACK_SECRET_RE holds the same prefixes, with no start at all
  // (grep -E has no lookbehind), so it already finds one after a _.
  ...prefixed(/glpat-[A-Za-z0-9_-]{8,}/, /AIza[A-Za-z0-9_-]{8,}/, /sk_live_[A-Za-z0-9]/, /hf_[A-Za-z0-9]{8,}/, /npm_[A-Za-z0-9]{8,}/, /SG\.[A-Za-z0-9_-]{8,}/, /frdm_[A-Za-z0-9_-]{8,}/),
  // (ASIA, next to AKIA above: an AWS key id issued by STS for a while.)
  // A 1Password Secret Key: A3-, then groups of six and five.
  ...prefixed(/A3-[0-9A-Z]{6}-[0-9A-Z]{5,6}-/),
  // A workspace agent's token (frtk_, then the workspace's 16 hex) and a design
  // partner's code (frinv_, then 32 of base64url: its first may be - or _), as
  // the CLI's PACK_SECRET_RE has them. Long enough for a random run, but not
  // in the path of a link the desk lets through (github.com, foldrender.dev),
  // which is not scored: there one was written and read back whole (2026-12-26).
  ...prefixed(/frtk_[A-Za-z0-9]/, /frinv_[A-Za-z0-9_-]/),
];
const LONG_RUN = /[A-Za-z0-9+/_=-]{32,}/g;
// Long, random-looking and common on a desk: a full commit sha, a UUID, a
// Feishu chat's, user's or message's open id (oc_, ou_, om_). A 40-digit hex
// run is also what an old GitHub token looked like: let through, by choice.
const COMMON_ID = /^(?:[0-9a-f]{40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|o[cum]_[0-9a-f]{32})$/i;
// A long name joined from words, for what may let one through (desk memory:
// a note's slug, a long option, test or constant name is what an agent looks
// for later): split at - and _ into three pieces or more, each a word (one
// case, or camel case), a number, or a short tag (letters and digits in at
// most three runs: v2, pr31, AAA000, a000bbbb), with two words of three
// letters or more, and not all of one length: a code made to be read out
// (a recovery or license key, AAAA-AAAA-…) is groups of one length, a name
// hardly ever. A random run hardly ever splits that way; a key with a known
// prefix (SECRET_RES) is hidden before this is asked, whatever its body.
const NAME_PIECE = /^(?:[a-z]+|[A-Z]+|[A-Z]?[a-z]+(?:[A-Z][a-z]+)*|[0-9]{1,16}|(?=.{1,12}$)(?:[a-z]+|[A-Z]+)?[0-9]+(?:[a-z]+|[A-Z]+)?)$/;
export function joinedName(part) {
  const pieces = part.split(/[-_]/).filter(Boolean);
  return pieces.length >= 3 && new Set(pieces.map((p) => p.length)).size > 1 && pieces.every((p) => NAME_PIECE.test(p)) && pieces.filter((p) => /^[A-Za-z]{3,}$/.test(p)).length >= 2;
}
// A run of base64 only (no . _ -) that a / cuts into parts too short to be
// scored one at a time, as an AWS secret key or `openssl rand -base64 32`
// often is: scored whole when it is 40 long or more, with upper case, lower
// case, a digit and a / or + in it, and its characters switch between upper
// case, lower case and digit often, as random ones do. Measured 2026-11-01:
// 0.4 or more in 99.3% of random 40-character keys and 99.6% of 44-character
// ones; at most 0.353 in 414 such runs among 20,101 real note names and
// repository paths (a path is mostly words: /Users/name/Developer/repo/src).
// A part all hex (a sha) is left out of the rate: it is scored on its own.
// After SHA256: (or 384, 512) it is a key's fingerprint, which is public: not
// scored whole here. (One with no / in it is a single part and the part rule
// still hides it, as on main; this keeps only the whole-run rule off it.)
const FINGERPRINT_LEAD = /SHA(?:256|384|512):$/i;
// A run takes in what is assigned to (NAME=value: = is a base64 character):
// the value is what follows its last = that has more after it, and only it is
// scored as a run, and hidden.
const ASSIGNED = /^(.*=)([^=].*)$/;
const valueOf = (run) => { const m = ASSIGNED.exec(run); return m ? [m[1], m[2]] : ["", run]; };
const CASE_CLASS = (c) => (c >= "A" && c <= "Z" ? 0 : c >= "a" && c <= "z" ? 1 : 2);
function randomRun(run, before = "") {
  if (FINGERPRINT_LEAD.test(before) || run.length < 40 || !/^[A-Za-z0-9+/]+=*$/.test(run) || !/[+/]/.test(run) || !/[A-Z]/.test(run) || !/[a-z]/.test(run) || !/[0-9]/.test(run)) return false;
  const cs = [...run.split(/[/+=]+/).filter((p) => !/^[0-9a-f]+$/.test(p)).join("")];
  if (cs.length < 30) return false;
  let switches = 0;
  for (let i = 1; i < cs.length; i++) if (CASE_CLASS(cs[i]) !== CASE_CLASS(cs[i - 1])) switches++;
  return switches / (cs.length - 1) >= 0.4 && entropy(run) > 4;
}
function entropy(s) {
  const n = new Map();
  for (const c of s) n.set(c, (n.get(c) || 0) + 1);
  let h = 0;
  for (const v of n.values()) {
    const p = v / s.length;
    h -= p * Math.log2(p);
  }
  return h;
}
// { names: true } lets a long name joined from words through (joinedName).
export function looksLikeSecret(text, { names = false } = {}) {
  const s = String(text ?? "");
  if (SECRET_RES.some((re) => re.test(s))) return true;
  // A link to where a desk may link (linkOk: no page key in it) has its path
  // let through (a pull request's path looks random by design); the values in
  // its query and its fragment are scored like any other text (a client_secret
  // or a grant there is still a secret). Elsewhere a run is scored a part at a
  // time between slashes, and a sha, a UUID or a Feishu open id is let through.
  const prose = s.replace(/https:\/\/[^\s"'<>]+/g, (u) => {
    if (!linkOk(u)) return u;
    try {
      const url = new URL(u);
      return ` ${[...url.searchParams.keys(), ...url.searchParams.values(), decodeURIComponent(url.hash.slice(1))].join(" ")} `;
    } catch {
      return u; // a fragment that does not decode is scored as it stands
    }
  });
  if (URL_PW_TEST.test(prose)) return true;
  for (const m of prose.matchAll(LONG_RUN)) {
    const run = m[0];
    if (randomRun(valueOf(run)[1], prose.slice(Math.max(0, m.index - 7), m.index))) return true;
    for (const part of run.split("/")) if (randomPart(part, names)) return true;
  }
  return false;
}
const URL_PW_RE = /\b([a-z][a-z0-9+.-]{1,20}:\/\/[^\s:/@[\]]*:)(?!\[hidden\]|\*+@)[^\s@/[\]]+(?=@)/gi;
const URL_PW_TEST = new RegExp(URL_PW_RE.source, "i");
function randomPart(part, names = false) {
  return part.length >= 32 && !COMMON_ID.test(part) && !(names && joinedName(part)) && entropy(part) > 3.5;
}

// Where a link on the desk may go.
const LINK_HOSTS =[/^foldrender\.dev$/, /^[a-z0-9-]+\.foldrender\.dev$/, /^github\.com$/, /^([a-z0-9-]+\.)*feishu\.cn$/, /^([a-z0-9-]+\.)*larksuite\.com$/];
export function linkOk(u) {
  try {
    const url = new URL(u);
    if (url.protocol !== "https:" || url.username || url.password) return false;
    if (url.searchParams.has("k")) return false;
    return LINK_HOSTS.some((re) => re.test(url.hostname));
  } catch {
    return false;
  }
}

/** The field of a feed thing the desk refuses as a secret (key, title, product, body…), or null. */
export function refusedAsSecret(item) {
  if (!KEY_RE.test(String(item.key)) || looksLikeSecret(item.key)) return "key";
  if (looksLikeSecret(squash(item.title))) return "title";
  if (item.product && looksLikeSecret(squash(item.product))) return "product";
  const body = (v, path) => {
    if (typeof v === "string") return looksLikeSecret(v) ? path : null;
    if (Array.isArray(v)) {
      for (const [i, x] of v.entries()) { const f = body(x, `${path}[${i}]`); if (f) return f; }
    } else if (v && typeof v === "object") {
      for (const [k, x] of Object.entries(v)) {
        if (looksLikeSecret(k)) return path;
        const f = body(x, `${path}.${k}`);
        if (f) return f;
      }
    }
    return null;
  };
  return body(item.body ?? {}, "body");
}

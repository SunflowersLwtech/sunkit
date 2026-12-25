# mesh observe

The mesh as the desk's Mesh page shows it (`foldrender.dev/desk/mesh`): who is on it, on which
machine, with which harness and model, busy or idle, and each message it carried — who to whom,
how long it took to arrive, or that it is still waiting. The relay is the "do it" half; this is
the "see it" half.

```bash
node mesh/observe/observe.mjs                          # what would be sent, as JSON; nothing sent
node mesh/observe/observe.mjs --desk-feed              # send one snapshot to the desk
node mesh/observe/observe.mjs --desk-feed --every 60   # look every minute; send what changed, until stopped
```

Data comes from two GETs only — `/v1/sessions` (who is on) and `/v1/events` (the delivery log,
read from where the last read stopped) — with the mesh token in `~/.claude-mesh/token`
(`MESH_HOME`, `MESH_RELAY`, `MESH_TOKEN_FILE` override). The snapshot goes to the desk as one
feed replace (`PUT <api>/desk/<desk>/feed/<source>`, a desk feed token from a 600 file). Nothing
is written to the mesh, and no message's words are read or sent.

## What it sends

One `peer` thing per session (key its ref): state `busy`/`idle`/`away`/`unknown`, body `machine`,
`account`, `ref`, `harness`, `model`, `mode` (`push`/`pull`) and `where` (the repository). One
`message` thing per message (key its id): state `sent` or `delivered`, body `msg_id`, `from`,
`to`, `sent_at`, and when delivered `at`, `latency_ms` (the relay's own number, copied) and
`via`. A body carries only what changes with the state — no ages, no last-seen times — so a
snapshot with no news writes nothing on the desk.

The desk refuses a thing with anything in it that looks like a secret, and a long name can: a
session named `fluentdojo-context-collector-extension` is a run of 38 key characters that looks
random to it. The desk itself lets such a name through when asked to read it as a name (a run
joined from words at `-` and `_`, its `joinedName`), and a key hardly ever splits that way; so in
a part it refuses only for that, the `-` and `_` are drawn as `‑` (U+2011, a hyphen that does not
break a line), which looks the same and is no part of a run (`asName` in `feed.mjs`). Nothing else
is changed, so a key in a name is still refused and the thing left out: a random run that is not
joined from words, and any name with a key's prefix in it (`sk-`, `glpat-`, `xoxb-`, `A3-` …),
which the desk refuses whatever follows. A session named `sk-review-117` is not shown, as before.
A prefix is looked for from the start of the name and right after each `-` and `_` (the desk
sees one there itself since FoldRender #874, and the name is still not redrawn), and most of them
anywhere, with a letter or a digit right before, where the desk does not see one and the run around
it can pass for one joined from words: those that start with a capital (`A3-`, `AKIA` …:
`deploy-FIXA3-…`), `tk_` (it wants 20 capitals or digits after it, which no name has:
`deploy-fixtk_…`), and the lowercase ones no name has right after a letter or a digit (none in
15,690 real note names, branch names, pull request titles and live names): `glpat-`, `ghp_`, `gh?_`,
`github_pat_`, `frat_`, `frdk_`, `frdm_`, `frtk_`, `frinv_`, `hf_`, `xox?-` and `sk-ant-…01-`. Not
`sk-` (`desk-` holds it), `npm_` (`pnpm_`) or `sk_live_` (`desk_live_`). In a field that is clipped
(`where` to 60), a prefix is looked for in the whole name before the clip, as a clipped key can be
too short to match. A name exactly 64 long is not redrawn at all: the plugin cuts a session's name at 64, and a
key the cut goes through can be left too short for its prefix, passing for a word. Such a session
is not shown when the desk refuses its name as it is (of 6,702 real names made session names, 128
are cut there, and 14 of those were shown only once drawn).

The desk's names for machines are `MESH_DESK_MACHINES`, a JSON file of `{"<device or herdr
machine>": "<the desk's name>"}`; `desk-machines.json` is the mapping the N150 pusher runs with.

A relay that does not answer for its sessions sends nothing (the page is never emptied); a relay
without the delivery log still sends the sessions; a thing the desk refuses is dropped and the
rest sent; a `429` from the log is read again on the next send.

The desk names only the first thing it refuses, and a session's name is in its peer and in every
message it sent or took in the last day, each a thing of its own. So a name refused as a secret
takes every thing with it in the same send (`alike` in `gate.mjs`): the desk checks things in order,
so of a message's two names it is the one no thing before it had; when neither was in one, every
thing with both goes. Before (to 2026-12-26) each was refused alone, four a send and then a wait of
2, 4, 8 … minutes: after a restart a refused name in 12 messages held the page 14 minutes, in 40
messages six hours.

## When it sends

Every send costs the desk reads and CPU, news or not, so with `--every` the relay is read every
`--every` seconds but the desk is sent a snapshot only when it differs from the last one the desk
took (compared as a hash of the things in key order, `gate.mjs`), and with no news once a beat
(`--beat`, default 600 s). The beat is also the `every_s` the desk is told; the desk calls a feed
stale after three of them (30 minutes), so a pusher that stops shows within half an hour, and one
that is running is never near it.

A mesh with many sessions has news nearly every minute (a turn starts or ends somewhere), so on a
busy day that alone still sends most minutes. `--min-gap <s>` (default 0: none) holds news back
until that long after the last send; it goes at the first look after, so a change shows within
`--min-gap` + `--every` seconds and a busy hour costs at most 3600 / `--min-gap` sends.

A thing the desk refused is not sent again while it is unchanged (it would be refused again and
cost a second PUT each time). When the fourth PUT of a send is refused as a secret too, every thing
refused is left out from then on and the rest goes at the next look, with no wait (`more` in the
line). Otherwise a refusal is not answered by sending again a minute later, news or not: a `429` waits until its `Retry-After` (an hour when it names none), another `4xx` 2, 4, 8 …
minutes (an hour at most), no answer or a `5xx` 1, 2, 4 … minutes (ten at most); a success ends
the wait. A send by hand (`--desk-feed` with no `--every`) tells the desk the same beat, so it does
not make the page call a running pusher's feed stale. It prints one JSON line a send (`why`:
`first`, `changed` or `beat`; `puts`: the PUTs it took; `dropped`: what the desk refused, `alike`:
how many more things had the same name; `wait_s` after a refusal) and nothing for a look that sends
nothing.

## Running it here

On N150 the pusher runs beside the relay as its own small container (`mesh-observe`), host
network, 128 MB, the repository read-only at /app and the two tokens read-only at /secrets:

```bash
docker run -d --name mesh-observe --restart unless-stopped --network host --memory 128m \
  -v /opt/data/mesh/observe:/app:ro -v /opt/data/mesh/observe/secrets:/secrets:ro \
  node:22-bookworm-slim node /app/observe.mjs --desk-feed --every 60
```

with `MESH_TOKEN_FILE=/secrets/mesh-token`, `FOLDRENDER_DESK_TOKEN_FILE=/secrets/desk-feed-token`
and `MESH_DESK_MACHINES=/app/desk-machines.json` in the environment.

## The contract it proposes

Any agent-messaging system (claude-mesh, DSH Agent Teams, a community plugin) can fill the same
row if it answers four questions: **who → who, did it arrive, how long, who has read it**. The
desk's `message` kind is that row; `/v1/events` answers *arrived, and how long* for every message
the relay carried.

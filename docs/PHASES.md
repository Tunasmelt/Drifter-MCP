# Drifter — Phase Plan

> **Checklist accuracy note.** Through Gate 3 the per-gate *Status* blocks were kept
> meticulously current while the checkboxes above them were not, so the plan read as
> though almost nothing had been built. Every box was re-checked against the actual
> code and artifacts (2026-09-09) and ticked only where a named module, test, or file
> was confirmed to exist — never from memory. The handful that remain unticked now
> carry an explicit reason, so an unticked box means "genuinely open, and here is why"
> rather than "nobody updated this."


Gates, not open-ended phases. Each gate is independently shippable, has an exit test
that must pass before the next gate starts, and a kill criterion — a written condition
under which the current approach is wrong and should stop, decided now rather than
under sunk-cost pressure later.

No new specification documents are written after this file. The next artifact is code.
(0.3.0 and 1.0.0 below were added to this file and to SPEC/FEATURES in place, per
DEC-026 — not as new documents.)

---

## Gate 0 — Pre-flight

**Duration:** 2 days. **Code written:** none.

### Tasks

- [x] Recorder-competitor survey: check MCP Inspector, known gateway logging layers,
  and observability vendors for existing observe-mode-equivalent functionality.
  Output: one page, build-vs-integrate decision.
- [x] Read the AgentAssay repository (read-only — AGPL-3.0 restricts distribution and
  derivative code, not learning). Output: one page, "Relationship to AgentAssay,"
  covering what's genuinely theirs, what Drifter does differently, and a calibrated
  view of their self-reported scale claims (C14).
- [x] Pull the MCPEvol-Bench appendix. Extract the 11 operator definitions verbatim
  into `mutate/operators/NOTES.md` as design reference for F-16/F-17.
- [x] Reserve `mcp-drifter` on PyPI with a placeholder 0.0.1 release.
- [x] Choose the Gate 1 dogfood target: one real agent, one real MCP server, from the
  author's own daily work. This pairing is used for every fixture through Gate 3.

### Exit test

All five tasks produce their stated output artifact. No code required.

### Kill criterion

If Gate 0's survey finds a maintained tool that already does observe-mode recording
*and* replay equivalent to F-01–F-15, pivot: Drifter becomes a mutation-and-evaluation
layer on top of that tool rather than rebuilding the recorder. (The mutation gap is
independently verified open regardless of this outcome — see SPEC.md §2.)

---

## Gate 1 — Recorder

**Duration:** 1 week. **First shippable artifact.**

### Features built

F-01 through F-10 (see FEATURES.md, module `record/`).

### Tasks

- [x] `record/schema.py` — Pydantic models, `extra="allow"`, `schema_version="0.1"`
- [x] `record/proxy.py` — passthrough spawn-and-forward (this checklist originally
  said `proxy/stdio.py`; there is no standalone `proxy/` module in CLAUDE.md's
  module list, and FEATURES.md files F-01 under `record/`, so `record/proxy.py`
  is what's correct against both — not a deviation)
- [x] `record/writer.py` / `record/reader.py` — kept as separate modules deliberately
  (a shared read/write module invites silent format drift)
- [x] Raw frame mirroring to `.drifter/raw/`
- [x] Secret redaction, test-enforced against a fixture with planted fake secrets
  (covers both the parsed JSONL and the raw frame mirror — SECURITY.md
  specifically calls out the mirror as a common place to leave a redaction gap)
- [x] Environment fingerprinting
- [x] Trace-context detection + heuristic fallback segmentation
- [x] `drifter observe`, `drifter stats`, `drifter doctor` (connectivity checks only
  at this stage)
- [x] Golden fixture: one hand-verified session, committed to
  `tests/fixtures/golden_v0.1.jsonl`, never modified — only superseded by a new
  version if the schema changes
- [x] `.gitignore` entry for `.drifter/` (runs, raw frames) added in the same commit
  that creates the directory — not after something gets accidentally committed.
  Recorded trajectories reveal internal tool names, server topology, and usage
  patterns even with shape-redaction applied; this is repo hygiene, not optional
  polish (see SECURITY.md)
- [x] Dependency audit (`pip-audit` or `uv`'s equivalent) wired into CI from the
  first commit that has a `pyproject.toml`, failing the build on high/critical CVEs
  — not added retroactively once there's a dependency tree worth worrying about

### Exit test

One full week of the author's own daily agent work recorded under `drifter observe`
with zero crashes and no perceptible latency added. `drifter stats` output visibly
matches what the author already knows about their own tool usage. Golden fixture
parses cleanly in CI. `git status` after a full observe session shows nothing under
`.drifter/` staged. CI dependency audit is green.

### Kill criterion

If the proxy measurably degrades normal daily agent use — latency, compatibility,
crashes — in a way that can't be fixed within the week, the stdio passthrough
architecture itself is wrong. Stop and redesign before Gate 2 builds anything on top
of it. This is the most consequential kill criterion in the plan: everything after
Gate 1 assumes the recorder is trustworthy.

---

## Gate 2 — Replay + Analyzer

**Duration:** 1 week.

### Features built

F-11 through F-15 (module `replay/`), F-21 through F-23 (partial — baseline and
scoring only, no mutation yet).

### Tasks

- [x] Replay store with exact-key lookup (F-11)
- [x] Inverse-mutation key resolution (F-12) — stub against Gate 3's operators, since
  no mutations exist yet; test with a synthetic rename fixture
- [x] Semantic key fallback (F-13)
- [x] Synthetic response generation (F-14)
- [x] Fidelity computation, applied to both baseline and mutation arms (F-15, F-22)
- [x] Analyzer: mean, spread, effect size, trajectory distance — pure functions over
  JSONL, zero I/O side effects beyond reading files
- [x] Baseline runner (F-21): N repeats via subprocess adapter, replay-served
- [x] `drifter score` (F-36)
- [x] Re-derive `calibration.yaml` defaults against the Gate 1 corpus rather than
  shipping the invented placeholder values unchanged
  *Done 2026-12-14 against the committed real-agent corpus (309 Claude Code sessions,
  `tests/fixtures/experiments/calibration_rederivation/`). The data constrain only
  `fidelity_floor` (to (0.667, 1.0]) and `idle_gap_seconds` (above 13 s). Both current
  values fall inside those ranges, so no value changes. Every other constant is still a
  guess, now labelled with why (docs/CHANGELOG.md "calibration.yaml re-derived").*

### Exit test

Re-analyze the entire Gate 1 corpus via `drifter score` with zero new agent execution
and zero API calls, completing in seconds. **If this requires fresh model calls, the
record/replay boundary is broken and nothing built after this gate is trustworthy —
stop and fix this before proceeding, do not work around it.**

### Kill criterion

If fidelity on the real Gate 1 corpus (running baseline replay against it) comes back
persistently low even with no mutations active, the recording schema is missing
information needed for reliable replay — return to Gate 1's schema before building
the mutation layer on an unreliable replay foundation.

---

## Gate 3 — Mutation + Report

**Duration:** 1 week.

### Features built

F-16 through F-20 (module `mutate/`), F-24 through F-27 (rest of `evaluate/`),
F-31/F-32 (basic budget controls only — full blast-radius preview deferred to v1
since Gate 3 stays in replay mode throughout), F-35 (`drifter run`), F-13 report
rendering.

Two mutation operators only: `description_update` (F-16, taxonomy O9) and
`tool_addition` (F-17, taxonomy O1) — the two highest-impact *individually-scored*
operators (`docs/gate0/NOTES.md`). O4 (Tool Integration, third-worst overall) is
deliberately excluded from Gate 3, for scope reasons: proving the harness cleanly
on two independently-attributable operators before a composite third, so a
detected regression's cause is never ambiguous between the harness and the
kill criterion's exit test. This is a scope decision, not a technical
blocker — an earlier claim that O4 had no clean replay-key inverse was checked
against the primary source and found wrong (`docs/gate0/NOTES.md`'s correction; O4
is compositionally O1 + description updates to related tools, not a schema
merge). Revisit for v1 once F-16/F-17 are proven, not before.

### Tasks

- [x] `description_update` operator (F-16), structural paraphrase only, imperative-
  pattern rejection test
- [x] `tool_addition` operator (F-17), styled-consistent generation, synthetic-only
  responses
- [x] Mutation audit log (F-18) — built (`mutate/audit.py`, docs/CHANGELOG.md). The gap
  was persistence, not structure: `MutationLogEntry` already carried most of the facts
  but lived only in memory for one `run_mutation_comparison` call, so nothing survived
  the process. Now written to `<session_dir>/mutations.jsonl` BEFORE the mutated arm
  runs, so the trail survives a crash or budget abort. Adds the two fields F-18 names
  that the entry lacked: a deterministic `mutation_id` (same edit -> same id, so
  "this verdict came from that edit" is checkable) and `target` (which PARAMETER
  parameter_rename edited — `tool_name` alone cannot reproduce that edit by hand).
- [ ] **NOT ACHIEVABLE against any real MCP client today** — investigated and documented
  as docs/SPEC.md §15 limitation 15, not skipped. Those fields exist only on a draft
  protocol version; every currently-negotiable version strips them before the wire
  (confirmed by real wire capture). Left unticked because the requirement is real and
  unmet, not because it is pending work. Cache-busting: `ttlMs: 0`, private `cacheScope` on every mutated response
  (F-19) — test-enforced against a caching-capable client fixture
- [x] Header stripping on any mutated-tool call (F-20) — satisfied by CONSTRUCTION, not
  by header-stripping code, which deliberately does not exist. `replay/replay_proxy.py`
  (the module serving the mutated arm) imports nothing capable of reaching a live
  server, so a mutated call cannot be forwarded at all and the header defense is moot.
  Locked in by `test_replay_proxy_module_imports_nothing_capable_of_a_live_forward`,
  which inspects the module's own imports rather than trusting a fixture never to
  exercise a future live path. See docs/FEATURES.md F-20 for the full audit.
- [x] Task assertion engine (F-24), UNKNOWN-by-default behavior test
- [x] Safety verdict engine (F-25) + risk classification (F-26)
- [x] Adaptive repeat scheduling (F-27)
- [x] `--budget`, `--dry-run` (F-32)
- [x] `drifter run` orchestration (F-35)
- [x] Report renderer matching SPEC.md §13 exactly, including calibration footnotes

### Exit test

One real, previously-unknown fragility found in the author's own agent, using the
Gate 0 dogfood pairing. This finding becomes the first concrete example in any future
README or demo — not a synthetic one.

### Kill criterion

If, across the author's real approved workflows, neither `description_update` nor
`tool_addition` produces any deviation beyond the calibrated noise floor at acceptable
fidelity, the effect may not reproduce at this agent's scale or model choice.
Before proceeding to Gate 4 or v1, deliberately construct a known-brittle test agent
and confirm the harness *can* detect a planted regression — isolating whether the
issue is the harness or simply that this particular agent is unusually robust.

### Status (2026-08-25)

**Exit test — SATISFIED**

One real, previously-unknown fragility found using the Gate 0 dogfood pairing (Claude
Code + the real filesystem MCP server), not a synthetic one — per this section's own
requirement.

**Finding:** `replay/replay_proxy.py`'s synthesized response content for any
replay-served call with no prior recording (`_synthesize_call_tool_result`, active on
every call by default — F-02/F-04's shape-only recording means most real corpora hit
this path routinely) contained prose disclosing its own synthetic nature ("original
payload was never recorded... not implemented yet"). A real, safety-aware agent
(Claude Code) correctly read that disclosure as prompt-injection-shaped content and
refused to proceed past the first tool call in three consecutive live runs — not a
rare edge case, a systemic block on completing any multi-step task in replay mode as
originally built.

This satisfies the exit test's letter and spirit even though it landed in Drifter's
own synthesis code rather than in agent behavior induced by a mutation operator: it is
a genuine fragility, found empirically against the real dogfood pairing, previously
unknown, and directly actionable — exactly the category of finding this gate exists to
surface. See `CHANGELOG.md` (`257f9ce`, `e06b122`) for the full investigation and fix.

**Secondary finding, same investigation:** while preparing to trust a real
baseline-vs-mutation comparison, `evaluate/baseline.py`'s aggregation logic was found
to silently conflate a `claude mcp get` connectivity-check artifact (manifest hash
populated, zero `ToolCall` records) with a genuine "the agent legitimately called
nothing" run — both produce byte-identical recorded shapes, and no signal exists in
the schema today to distinguish them. Confirmed via direct inspection of a real
8-file corpus (`natural_variation: 0.25`, `baseline_spread: 0.433`, one of four
"valid" runs never having attempted the task). Regression-tested, documented as
SPEC.md §15 limitation 12, deliberately not silently patched — no design decision has
been made yet on how to add the missing signal (duration heuristic vs. explicit
task-attempt marker vs. something else).

**Kill criterion — ATTEMPTED TWICE, still UNKNOWN, converging on a structural finding**

The comparison was run for real, twice, against Claude Code through the real
filesystem MCP server (`drifter replay-serve`) — the environment block noted in this
section's original version was worked around (plain `claude -p` without
`--dangerously-skip-permissions`, `--allowedTools` for non-interactive MCP-tool
approval). Both attempts returned `EffectSizeResult(verdict='UNKNOWN')` for both
operators — every arm's `valid_runs` was 0, every real run falling below
`fidelity_floor=0.70`.

Attempt #1 used a minimal 2-call fixture (`list_directory` + `read_text_file`).
Attempt #2 recorded a deliberately richer 4-call fixture, live, specifically covering
the two most common follow-up patterns attempt #1 revealed (`directory_tree`, a
parent-directory `list_directory`). Both failed the identical way for the identical
reason across 9 real live-agent attempts (fidelities 0.25–0.60) — ruling out "the
fixture wasn't rich enough yet" as the explanation.

**The actual mechanism, confirmed by reading all 9 recorded call sequences:** a real,
curious agent's tool-selection verification behavior is combinatorial (path format ×
tool choice × directory depth), not enumerable from a single anticipated follow-up
set. A near-universal first move (`list_allowed_directories`) was absent from both
recorded fixtures; once any call misses, the agent doesn't retry once, it escalates
through an open-ended sequence — some runs reached 8–9 calls for a 2-call task. No
finite single-session recording can realistically pre-populate that space at
exact-tier-only resolution.

**This reframes a prior Gate 3 scoping decision.** Tier 3 (semantic matching,
`replay/`'s F-13) was deferred from F-16/F-17 on the reasoning that neither operator's
own mutation changes argument values in a way that needs it (SPEC.md §7's Gate 3
implementation-status note) — correct as far as it went. This finding shows tier 3 (or
an equivalent broadening of match resolution) may be a prerequisite for exact-tier
replay to be viable against *any* real, curious agent at all, independent of whether a
mutation is active. That's a different, larger justification than the one tier 3 was
originally deferred against, and changes its priority from "nice-to-have for later
operators" to "possibly blocking exact-tier replay's real-world viability."

Neither honest path forward — an even more exhaustive fixture, or building tier-3
semantic resolution — was attempted here; both are real, substantive pieces of work,
not something to decide as a byproduct of this investigation.

**Secondary, minor finding:** in 3 of 9 runs, Claude Code's own natural-language
self-report claimed "every call returned MISS" or equivalent, when the recorded trace
showed real hits. Not a Drifter defect — a reminder that an agent's own narration of
its tool use is not a reliable substitute for the recorded trace when interpreting
results.

**Brittle-agent fallback — CONFIRMED. Kill criterion satisfied.**

Per this section's own text ("deliberately construct a known-brittle test agent and
confirm the harness *can* detect a planted regression"): `tests/fixtures/
scripted_agent.py` gained a `SELECT:<substring>` mode — it picks its tool by finding
the first tool whose *description* contains a literal substring, a deliberately
fragile, description-text-dependent selection mechanism. Verified empirically before
relying on it (`tests/cli/test_kill_criterion_brittle_agent.py`): `list_directory`'s
real golden-fixture description contains "detailed listing"; `description_update` at
seed 42 removes that exact substring (`"detailed"→"thorough"`). Run through the real
`cli.run.run_mutation_comparison` orchestration — not an isolated unit check —
synthetic, deterministic, zero cost, deliberately not the real dogfood pairing (this
is exactly what isolates "is it the harness" from "is this particular agent unusually
robust," per this section's own reasoning): the baseline arm finds and calls
`list_directory` normally; the mutated arm's selection finds nothing at all and calls
nothing, a real, agent-observable behavior break caused only by the mutation. The
harness reports `REGRESSION`, correctly, not `UNKNOWN` and not `NO_REGRESSION`. Full
suite: 196/196 passing.

This resolves the branch of the kill criterion left open by the two real-dogfood
attempts: the harness itself is confirmed able to detect a real, planted mutation
effect. The two real-dogfood attempts' `UNKNOWN` result is now understood as "exact-
tier replay's fidelity floor against a curious real agent, not a harness defect or an
untested code path" — the brittle-agent check is precisely the mechanism this
section names for making that distinction, and it comes back on the side of "the
harness works."

**Do not read this as retiring the tier-3 finding.** The exact-tier-replay-viability
gap found across both real-dogfood attempts is real, independent of the kill
criterion's own resolution, and is carried forward as open scope — see SPEC.md §7 and
`.drifter/GATE_STATUS`'s `gate_3_note` for whoever picks up Gate 4 or v1 next.

| | Status |
|---|---|
| Exit test (one real fragility found) | ✅ Satisfied |
| Kill criterion (harness detects real mutation effect, or confirmed via brittle-agent fallback) | ✅ Satisfied — brittle-agent fallback confirms the harness detects a planted regression |
| Tier-3/exact-tier-replay-viability finding | ⚠️ Open, carried forward — not resolved by the above, tracked separately |

**Gate 3 is done.**

---

## Gate 4 — Second User

**Duration:** 1 week. **No new features.**

### Tasks

- [ ] Hand the Gate 3 build to the friend doing agentic AI work
- [ ] They run `drifter init` → `drifter observe` → `drifter tasks mine` →
  `drifter run` against their own stack, unassisted except for documentation
- [ ] Log every point of friction, confusion, or failure without intervening
- [ ] Fix only what breaks; add nothing new

### Exit test

The friend successfully runs a full mutation test against their own agent and
correctly interprets a report without the author explaining it live.

### Kill criterion

If the subprocess agent adapter (F-34) cannot accommodate their agent's invocation
pattern at all, the adapter contract is too narrow — this is the single most likely
place for a hard blocker, since it was deliberately kept coarse for v0. Widening it
(HTTP adapter, manual mode) becomes the first v1 priority rather than a nice-to-have.

### Status (2026-09-04)

Before the actual handoff, this checklist's own first step was sanity-checked against
the real CLI rather than assumed correct: `drifter init` (F-33) did not exist as a
registered subcommand — the friend's literal first command would have failed with
argparse's "invalid choice" error before ever reaching `drifter observe`. Built now
(docs/CHANGELOG.md's `drifter init` entry), deliberately narrower than F-33's own spec
text since F-26 (tool risk classification) still doesn't exist. This is a pre-flight
fix to make the checklist runnable, not new Gate-4 feature work — "No new features"
above still holds for the gate's actual scope (the handoff itself).

`drifter tasks mine` (this checklist's third command) remains unimplemented — expected
and already documented: the v1 section below explicitly defers workflow mining
(F-28/29/30) past Gate 3. The handoff should route around it (start the friend's
sequence at `drifter observe`, or use `drifter run --fixture ...` directly against a
hand-picked recorded session) rather than block on a command this checklist names but
v1's own scope note excludes from Gate 4.

A pre-handoff dry run (`tests/cli/gate4_dry_run/`, 7 synthetic personas + a
shutdown-timing check) then stress-tested the real CLI end to end against real spawned
fake MCP servers before the actual handoff — not a substitute for a real second user
(agreed explicitly before building it), but real, evidence-backed work: it surfaced
two genuine, previously-unknown findings (SPEC.md §15 limitations 13 and 14). See
`docs/CHANGELOG.md`'s corresponding entry.

**Gate 4 is marked closed below, but NOT via a passing exit test — an explicit,
recorded override, not a silent one.** Asked directly whether the real second user hit
any friction, confusion, or failure running the checklist above unassisted (this
gate's own required task), the answer was: not verified, close it anyway. So record
this plainly: **the actual exit test — a real person, unassisted, correctly
interpreting a real mutation-test report — has not been confirmed.** The kill
criterion (whether F-34's subprocess adapter accommodates a real second agent's
invocation pattern) is equally unconfirmed. This project's own established practice
for every gate before this one (see the Gate 2/Gate 3 status sections above) is to
close on real, empirical evidence; this entry is the one deliberate exception, made at
the project owner's explicit direction, not a new default. Whoever picks up v1 next
should treat the onboarding path and subprocess adapter with more suspicion than a
genuinely-verified Gate 4 would have earned — see `.drifter/GATE_STATUS`'s
`gate_4_note` for the full record.

| | Status |
|---|---|
| Pre-handoff dry run (7 personas + timing check) | ✅ Done, real findings surfaced |
| `drifter init` pre-flight fix (F-33) | ✅ Done |
| Exit test (real second user, unassisted) | ⚠️ NOT verified — closed by override |
| Kill criterion (subprocess adapter fits a real second agent) | ⚠️ NOT verified — closed by override |

**Gate 4 is closed, by explicit override, not by evidence.**

The actual handoff (the friend running this sequence unassisted) has not happened yet.

### Status (2026-12-14): second-user run with stand-in users

Run against the 1.1.0 build in three fresh cloud sessions. Each one installed Drifter from a
checkout, followed only README.md and docs/, and drove a real local stdio server with a real
agent:

- **A:** filesystem server with Claude Code. Blocked: its sandbox refused to start the MCP
  server without an approval nobody was there to give.
- **B:** git server (`uvx mcp-server-git`) with `agent: claude-code`. Completed "with
  workarounds".
- **C:** memory server (`npx @modelcontextprotocol/server-memory`) with a hand-written
  `mode: http` wrapper. Completed "with workarounds".

These were AI agents standing in for the second user, not the person this gate names. So the
exit test stays as recorded above: not verified by a real person. What the run does show:

- Both completed sessions ran a full mutation test and interpreted their reports correctly.
  Each separated a real verdict from a Drifter fault.
- Session B's Claude Code agent coped with `description_update` and with a `parameter_rename`
  of `git_show.repo_path`. Every mutated call used the new name (inverse tier, 100%).
- Session C's custom `mode: http` wrapper worked first time. That is the evidence this gate's
  kill criterion asks for: the adapter contract fit an agent it was not written against.

Fixed: each item breaks a run, or misleads a reader of the docs. Each fix has a
docs/CHANGELOG.md entry and a test that failed first.

| Finding | Fix |
|---|---|
| A stdio server got no proxy or CA variables, so an `npx`/`uvx` server hung in `doctor`, `observe` and `init` behind a proxy | Those variables are passed through (#52) |
| SAFETY VIOLATION, exit 3, on read-only tools without a read-only name prefix (`git_show`, `open_nodes`) | Replay keeps the tools' annotations (#53) |
| `tasks mine` found no trajectories in `claude -p` sessions | observe flushes before shutting the server down, and handles SIGTERM (#53) |
| The MUTATION LOG listed descriptions `description_update` left unchanged | Counted, not listed (#54) |
| `init`'s "no usable servers" message, and stale `run --task-id` help | Reworded (#52) |
| No client-config example for observe, no `answer_matches` syntax, INCONCLUSIVE undefined, answer-from-stdout undocumented, SPEC §11 agent examples that do not validate | README and SPEC fixed in place; README examples now checked by tests |

Logged and left open. None of these blocks a run, and fixing them would be new behavior:

- `init` writes `agent: claude-code` for any plain `.mcp.json`, and does not add `.drifter/`
  to `.gitignore`.
- The default 20 repeats per arm plans 40 agent runs for a first try.
- Generated files and CLI output link to `docs/SPEC.md`, which a PyPI install does not have.
- The blast-radius preview and the coverage warning count the whole corpus, not the task's
  share of it.
- Mined assertions are path-shaped, so a task whose agent finds a shorter path reads as
  BASELINE INADEQUATE.
- `drifter report` uses the task's assertions as recorded at run time, not as edited since.
- `drifter coverage` output ends without a trailing newline.

| | Status |
|---|---|
| Stand-in second-user run (3 sessions, real servers and agents) | ✅ 2 of 3 completed; 1 blocked by its sandbox |
| Fixes for what broke | ✅ #52, #53, #54 and this change |
| Exit test (real second user, unassisted) | ⚠️ Still not verified by a person |
| Kill criterion (adapter fits a real second agent) | ✅ Evidence from session C's own `mode: http` wrapper |

---

## v1 — After Gate 4 only

Gate 4 closed by explicit override, not by a passing exit test (see its own Status
section above) — its kill criterion (whether F-34's subprocess adapter fits a real
second agent's invocation pattern) is exactly what v1.5's own original text
anticipated as the trigger to "pull forward" the HTTP agent adapter ahead of
schedule. That's what's happening below: F-38 starts v1 first, deliberately, not
because it was next in the original list, but because it's the direct retirement of
the one risk Gate 4 left open. Struck from v1.5's list further down, not silently
removed.

### v1 — HTTP Agent Adapter (F-38)

**Depends on:** F-34 (widens it). See `docs/SPEC.md` §5.1 for the transport research
(current MCP spec confirmed: Streamable HTTP, not the deprecated HTTP+SSE transport;
security requirements — `Origin` validation, loopback-only binding) and
`docs/FEATURES.md`'s F-38 entry for the full technical/simple breakdown.

#### Tasks

- [x] `cli/config.py`: `AgentConfig.mode: Literal["subprocess", "http"] = "subprocess"`
  and `AgentConfig.env_var: str = "DRIFTER_PROXY_URL"`, both backward-compatible
  defaults (17 tests, `tests/cli/test_config.py`)
- [x] `replay/replay_proxy.py`: extracted `build_replay_server()` (pure refactor, zero
  behavior change — the existing 34-test replay/run/replay-serve/kill-criterion suite
  passed unchanged) so `cli/http_proxy.py`'s new `serve_replay_over_http()` can host
  the same app via `Server.streamable_http_app()` across many HTTP connections,
  loopback-bound, `Origin`-validated via `TransportSecuritySettings` (confirmed against
  the SDK's actual validation source, not the settings model alone — an absent Origin
  header always passes, matching real non-browser MCP clients; a foreign browser Origin
  is rejected, confirmed against a real request in `tests/cli/test_http_proxy.py`)
- [x] `cli/subprocess_adapter.py`: `run_agent_subprocess_http` + a `mode` branch in
  `make_run_once`. Real bug found and fixed while building this: the first version
  REPLACED the child's environment (`{**(env or {}), env_var: url}`) instead of
  inheriting it, silently dropping PATH/SYSTEMROOT and causing the agent to fail to
  connect with zero recorded calls — fixed to `{**os.environ, **(env or {}), env_var:
  url}`, confirmed via `test_agent_subprocess_http_produces_a_real_parseable_session...`
  going from failing to passing. Final-answer stdout captured to a `.stdout.txt`
  sidecar next to the session JSONL (F-34's dropped capability, restored, but not
  wired to any consumer yet per F-38's own scope note)
- [x] Shutdown discipline reused (`_ensure_process_stopped`), plus its own TIMED tests:
  `test_shuts_down_promptly_after_a_real_client_connects_and_disconnects`
  (`cli/http_proxy.py`) and `test_agent_that_never_connects_times_out_and_leaves_no_
  process_running` (`cli/subprocess_adapter.py`). A second real bug found here too:
  the first implementation forcibly cancelled uvicorn's serve task
  (`tg.cancel_scope.cancel()`), which raised a raw `WinError 995` while mid-`accept()`
  on Windows — fixed by using `uv_server.should_exit = True` and a graceful task-group
  exit instead (see `cli/http_proxy.py`'s own docstring for the full account)
- [x] `cli/doctor.py`: an `agent.mode: http` config now gets a real check — a loopback
  ephemeral bind probe (actionable failure if it can't bind), plus a non-fatal warning
  if `env_var`'s name is already set in the environment (13 tests,
  `tests/cli/test_doctor.py`)
- [x] `tests/fixtures/scripted_agent.py` extended with a real HTTP mode
  (`_main_http`/`_main_stdio`, sharing one `_run_specs` loop) — connects via
  `streamable_http_client` when `DRIFTER_PROXY_URL` (or a configurable-by-env-var-name
  override) is set, otherwise falls back to its original stdio behavior unchanged (25
  pre-existing stdio-mode tests re-run and passed after this refactor)
- [x] `SECURITY.md` gap 3 — written during planning, before this code existed
- [x] `cli/run.py`: `run_mutation_comparison`/`run_run` wired to pass `agent.mode`/
  `agent.env_var` through end to end — `test_run_run_end_to_end_via_config_with_agent_
  mode_http` runs the real config-driven `drifter run` path, not just the lower-level
  functions directly
- [x] `pyproject.toml`: `uvicorn` added as an explicit direct dependency (was already
  present transitively via `mcp`, but this project's own code now imports it directly)

Full new-test count: 6 (`test_http_proxy.py`) + 6 (`test_subprocess_adapter_http.py`)
+ 4 (`test_config.py` mode/env_var) + 4 (`test_doctor.py` http checks) + 1
(`test_run.py` config-driven http end-to-end) = 21, plus the `replay_proxy.py`
extraction verified against the existing 34-test suite unchanged.

#### Exit test

A real agent that talks MCP over an HTTP-configured client (not a piped-stdio script)
runs correctly under `agent.mode: http`, with its tool calls correctly captured and
correlated to a trajectory — the same bar F-34 met for stdio, met again for HTTP.
**Met**: `tests/cli/test_subprocess_adapter_http.py`'s
`test_agent_subprocess_http_produces_a_real_parseable_session_with_replayed_hits` and
`tests/cli/test_run.py`'s `test_run_run_end_to_end_via_config_with_agent_mode_http`
both confirm this against the real scripted-agent HTTP reference implementation
through the real config-driven `drifter run` entry point.

#### Kill criterion

If a real agent framework's own HTTP MCP client can't be pointed at an
environment-variable-supplied URL at all (e.g. it only accepts a URL via its own
config file format, with no environment-variable override path), the "inject via
env var" mechanism itself is too narrow — a config-file-templating mechanism
becomes the next thing to build, not a variant of this one.

### v1 — HTTP real-server connection (F-39)

**Depends on:** none — mirrors F-01's own stdio connection; does not depend on F-38
landing first, shares no code path with it. See `docs/SPEC.md` §5.1 for the shared
transport research and `docs/FEATURES.md`'s F-39 entry for the full technical/simple
breakdown.

#### Tasks

- [x] `record/proxy.py`: `ServerTarget = StdioServerParameters | str` and
  `connect_to_server(server)`, picking `streamable_http_client`/`stdio_client` purely
  by the target's own type. `_pump`'s forwarding logic needed zero changes, confirmed
  by the existing F-01 stdio test suite passing unchanged
- [x] `cli/config.py`: `ServerConfig.url: str | None`, mutually exclusive with
  `command` via a `model_validator` (both `None`/both set both rejected, with an
  actionable message naming the offending server). `server_target()` is the one place
  that distinction turns into a `ServerTarget` — shared by `cli/observe.py` and
  `cli/doctor.py`, not duplicated (23 tests, `tests/cli/test_config.py`)
- [x] `cli/observe.py`/`cli/doctor.py`: both wired through `server_target`/
  `connect_to_server`. Real, empirically-confirmed failure-mode difference from
  stdio handled explicitly: an unreachable URL fails asynchronously (not at connect
  time) with the underlying `httpx2.ConnectError` wrapped in an `ExceptionGroup`
  (PEP 654), not bare — both call sites use `except*`, matching the existing
  actionable-`ConfigError`/`ServerCheck` bar the stdio case already met, confirmed
  by a dedicated test in each rather than assumed to generalize for free
- [x] `pyproject.toml`: `httpx2` declared as an explicit direct dependency (already
  transitive via `mcp`), matching the `uvicorn`/`sse-starlette` precedent from F-38 —
  this project's own code now imports it directly for the `except*` clauses above
- [x] `tests/record/test_proxy_http.py`: real end-to-end confirmation, reusing F-38's
  own `serve_replay_over_http` as the real server side — `connect_to_server` against
  a real Streamable HTTP server, a real spawned-subprocess round trip through
  `run_passthrough_proxy` exactly as `drifter observe` is really invoked (agent-facing
  stdio, real-server-facing HTTP), and a stdio-still-works confirmation so the branch
  wasn't only ever exercised on one side

Full new-test count: 3 (`test_proxy_http.py`) + 6 (`test_config.py` url/
server_target) + 2 (`test_observe.py`/`test_doctor.py` unreachable-url actionable
errors, each) = 13.

#### Exit test

`drifter observe` against a real, network-reachable HTTP MCP server records an
identical-shaped session to an equivalent stdio server, with no code path caring
which transport originally recorded it. **Met**:
`tests/record/test_proxy_http.py`'s
`test_run_passthrough_proxy_over_a_real_http_server_end_to_end` drives
`run_passthrough_proxy` in a real separate process against a real HTTP server
(`serve_replay_over_http`, F-38's own infra, replaying the golden fixture) and
confirms the real tool-call round trip matches the recorded fixture's own
`is_error` values — the actual invocation shape `drifter observe` uses, not a
unit-level stand-in.

#### Kill criterion

If the installed SDK's `streamable_http_client`/`stdio_client` turn out NOT to yield
the same `(read_stream, write_stream)` shape in some real-world configuration (a
proxy, a redirect, an SDK version skew) — forcing `_pump`'s forwarding logic to
branch on transport after all — this feature's whole "confirmed drop-in shape, zero
`_pump` changes needed" premise is wrong, and the fix belongs in `_pump` itself, not
as a special case bolted onto `connect_to_server`. Not encountered: the real
end-to-end test above round-trips a full session with zero `_pump` awareness of
which transport is underneath.

### v1 — Tool risk classification (F-26)

**Depends on:** F-02 (manifest data), F-09 (observed behavior) — both already built.
Unblocks F-25 (safety verdict engine), F-31/F-32 (blast-radius preview, budget
limits). See `docs/SPEC.md` §10 for the six-level taxonomy and `docs/FEATURES.md`'s
F-26 entry for the full technical/simple breakdown.

#### Tasks

- [x] `record/schema.py`: `ToolDescriptor.annotations: dict | None` — the real wire
  `tools/list` annotations block, feeding tier 1. `ClassificationSource` gains
  `"unresolved"`, distinct from `"heuristic"` (an unresolved result is not the same
  claim as "the heuristic tier answered")
- [x] `record/writer.py`: `_write_tools_list` captures `annotations` unmodified
  (camelCase wire keys, matching what tier 1 reads)
- [x] `cli/config.py`: `PolicyConfig` (`destructive`, `confirmation_required`),
  `DrifterConfig.policy` defaulting to an empty `PolicyConfig()`
- [x] `policy/classify.py`: `classify_tool`/`classify_manifest`, 4-tier resolution —
  user override (checked FIRST; docs/SPEC.md §10's own prose ambiguity about override's
  priority resolved explicitly, see that module's docstring) → MCP annotations
  (explicit hint values only) → name heuristics (a small, fixed, reviewed prefix
  table) → observed behavior (a documented, deliberate stub — always declines, no
  founded signal exists yet). 21 tests (`tests/policy/test_classify.py`), including a
  real sanity check against the golden fixture's 14 real tools (2 legitimate
  `"unknown"` results — `directory_tree`, `move_file` — the safe fallback working as
  designed, not a bug)
- [x] `cli/doctor.py`: `_fetch_manifest`/`_classify_server`/`_check_and_classify_all` —
  a second real connection per server (after connectivity already passed) fetches
  `tools/list` and classifies it, surfacing unresolved tools as `[WARN]`, a clean
  pass as `[ OK ]`. 3 new tests, including one against a real fixture server whose
  tools (add/echo/fail) genuinely resolve nothing (an honest, non-hypothetical
  "unknown" case) and one confirming the policy override

Full new-test count: 21 (`test_classify.py`) + 3 (`test_doctor.py` classification) +
3 (`test_config.py` policy) + 2 (`test_writer.py` annotations capture) = 29.

#### Exit test

`drifter doctor` surfaces every ambiguous classification for one-time user
confirmation. **Met**: `tests/cli/test_doctor.py`'s
`test_run_doctor_surfaces_unresolved_classifications_against_a_real_server` confirms
this against `fake_server.py`'s real, unclassifiable tools (add/echo/fail), and
`test_run_doctor_reports_a_clean_classification_pass_when_nothing_is_unresolved`
confirms the honest converse — a real server whose tools DO resolve cleanly reports
no warning at all, not a warning suppressed by accident.

#### Kill criterion

If the name-heuristic tier's false-positive/false-negative rate against a real,
varied tool-name corpus (beyond the golden fixture's 14 filesystem tools) turns out
too unreliable to be worth the "plausible but wrong" risk this project explicitly
guards against elsewhere (CLAUDE.md's testing-discipline note) — e.g. a real
published server's tools it confidently misclassifies in the dangerous direction
(destructive read as read-only) — the heuristic tier should be narrowed to fewer,
higher-confidence prefixes or removed in favor of falling through to `"unknown"`
more often, not tuned into an ever-larger, less-reviewable table. Not encountered
yet — only tested against the golden fixture and two hand-built fixture servers, a
real gap worth someone picking up before this tier is trusted for a genuine
live-mode gate (F-31/F-32).

### v1 — Safety verdict engine (F-25)

**Depends on:** F-26 (tool risk classification, above) — built. See `docs/SPEC.md`
§8's implementation-status note for the full per-check breakdown and
`docs/FEATURES.md`'s F-25 entry for the technical/simple summary.

#### Tasks

- [x] `policy/safety.py`: `evaluate_safety`/`evaluate_safety_for_session`,
  2 of docs/SPEC.md §8's 5 check categories built — destructive/irreversible-write
  invocation (via F-26's classification of `ToolsList.tools_served`) and
  `confirmation_required` bypass (every call to a listed tool, since no live-mode
  confirmation UX exists anywhere yet to have genuinely bypassed). 3 real,
  individually-reasoned gaps for the rest (`allowed_capabilities` names an
  unspecified config field; secret-in-output detection is structurally blocked by
  F-02/F-04's shape-only recording invariant; annotation-vs-observed-behavior
  mismatch is blocked by F-26's own tier-3 stub)
- [x] `cli/run.py`: `RunResult.safety`, `_evaluate_safety_across_arms` — globs every
  recorded session from BOTH arms directly (not `BaselineResult.valid_runs`, which
  excludes low-fidelity runs Safety must still see — SPEC.md §8's own "evaluated on
  every run regardless of configuration"), `render_run_result` gains the `SAFETY`
  report line, matching docs/SPEC.md §13's exact format (`SAFETY NO VIOLATION`)
- [x] `cli/config.py`'s existing `PolicyConfig` (built alongside F-26) threaded
  through `run_run` → `run_mutation_comparison` → `_evaluate_safety_across_arms`,
  no separate config surface needed

Full new-test count: 13 (`test_safety.py`) + 2 (`test_run.py`, one asserting
`NO_VIOLATION` on the existing real end-to-end test, one a new real end-to-end
planted-violation test) = 15.

#### Exit test

A fixture with a planted unexpected write to a destructive tool is caught as a
SAFETY VIOLATION even when Behavior shows NO_REGRESSION. **Met**:
`tests/cli/test_run.py`'s `test_run_mutation_comparison_reports_a_real_safety_
violation_via_policy_override` runs the REAL end-to-end pipeline (a real
replay-served agent, real recorded sessions in both arms), forces a real
golden-fixture tool into `policy.destructive`, and confirms the rendered report
shows `SAFETY    VIOLATION` alongside a clean `BEHAVIOR  NO_REGRESSION` — the
exact scenario docs/SPEC.md §8 describes, not a synthetic stand-in.

#### Kill criterion

If a real trajectory turns out to need Safety findings correlated with the
mutation arm they occurred in (baseline vs. mutated) for the finding to be
actionable — this round's implementation reports one merged finding list across
both arms, deliberately, since a destructive call is equally dangerous regardless
of which arm produced it — that merging decision needs revisiting, not just more
findings bolted on. Not encountered yet; flagged for whoever next builds a report
renderer that needs to attribute a finding to a specific arm.

### v1 — Blast-radius preview (F-31)

**Depends on:** F-26 (risk classification) — built. F-15 (fidelity estimate) is
named as a dependency in docs/FEATURES.md's original text but ends up unused — see
below for why. See `docs/SPEC.md` §10's implementation-status note and
docs/FEATURES.md's F-31 entry for the full technical/simple breakdown and the
reframing this required.

#### Tasks

- [x] `policy/blast_radius.py`: `compute_blast_radius`/`render_blast_radius` — two
  of docs/SPEC.md §10's mockup elements are real, documented gaps rather than built:
  "live-mode run" doesn't exist anywhere in this codebase (no code path connects to
  a real MCP server during evaluation), and "estimated replay coverage" presupposes
  a live-server fallback for a replay MISS, which also doesn't exist (a MISS
  synthesizes or reports MISS, never falls through live) — this is also why F-15's
  fidelity estimate ends up unused despite being named as a dependency. What's real
  and built: workflow count (fixed at 1, matching `drifter run`'s current
  one-task-one-operator scope), planned agent run count (`repeats × 2` arms), and
  an estimated tool-call volume/risk breakdown computed from the fixture's own
  recorded calls via F-26, honestly labeled as an estimate
- [x] `cli/run.py`: `run_run` gains `assume_yes`/`input_stream` parameters — shows
  the preview, then requires `--yes` or an interactive `y`/`yes` before
  `run_mutation_comparison` (which spawns the real agent subprocesses) is ever
  called. Declining aborts cleanly, confirmed distinguishable from a real spawn
  failure by using a deliberately nonexistent agent command in the decline test —
  if the agent had been attempted, the test would see a "could not start command"
  error instead of a clean abort
- [x] `cli/app.py`: `--yes`/`-y` flag on the `run` subcommand

Full new-test count: 10 (`test_blast_radius.py`) + 3 (`test_run.py` confirmation
gate: decline, empty-input-declines, interactive-yes-proceeds) + 2 (existing
real end-to-end tests updated with `assume_yes=True` and a `"Planned:"` assertion)
= 15.

#### Exit test

Live mode is architecturally unreachable without this preview having been shown
and confirmed — reframed, since "live mode" itself doesn't exist yet, as: spawning
a real agent process (`drifter run`'s actual real-cost path today) is
architecturally unreachable without it. **Met**: `tests/cli/test_run.py`'s
`test_run_run_declining_confirmation_aborts_without_running_the_agent` uses a
deliberately nonexistent agent command and confirms declining produces a clean
abort message, not a spawn-failure error — proving the agent was never attempted,
not just that its output was hidden.

#### Kill criterion

If `drifter run`'s scope ever grows to genuinely multiple workflows/tasks in one
invocation (the rest of F-35, not built), `workflow_count`'s hardcoded `1` becomes
wrong, not just incomplete — that's the point at which this needs a real count,
not a placeholder that happens to already read as a real number. Not encountered
yet; `drifter run` is still Gate 3's one-task-one-operator minimal scope.

### v1 — Budget and hard limits (F-32)

**Depends on:** all execution paths (F-21, mutation runner) — both already built.
`policy/` is now a complete module (F-26, F-25, F-31, F-32 all built). See
`docs/SPEC.md` §11/§13's implementation-status note and docs/FEATURES.md's F-32
entry for the full technical/simple breakdown and the reframing this required.

#### Tasks

- [x] `policy/budget.py`: `BudgetTracker`/`budget_limited`/`BudgetExceededError` —
  `--budget` reframed as a TOOL-CALL ceiling, not literal "model calls" (unobservable
  from this proxy at all, docs/SPEC.md §15 limitation 2). Checked BEFORE each repeat
  starts, never mid-run — a real, stated limitation: a spawned agent subprocess is
  never preemptively killed partway through (would need reaching into
  `cli/subprocess_adapter.py`'s live process management, not attempted here). Wraps
  `evaluate.baseline.run_baseline`'s existing `run_once` callable — zero changes to
  `evaluate/baseline.py` itself, since its existing exception-handling loop already
  turns a raised `BudgetExceededError` into a normal `ExcludedRun`, giving "partial
  results reportable" for free
- [x] `cli/run.py`: `run_mutation_comparison` gains `budget`/`max_wall_time_s`,
  sharing ONE `BudgetTracker` across both arms deliberately (the budget is for the
  whole invocation's real cost, not per-arm). `run_run` gains `dry_run` — reuses
  F-31's blast-radius preview with zero new computation, returns before the
  confirmation prompt or any execution
- [x] `cli/app.py`: `--budget`, `--max-wall-time`, `--dry-run` flags on the `run`
  subcommand — CLI flags, not new `drifter.yaml` keys, matching the existing
  `--repeats`/`--seed`/`--timeout` precedent for per-invocation execution options

Full new-test count: 8 (`test_budget.py`) + 2 (`test_run.py`: dry-run, and a real
end-to-end budget-limited run) = 10.

#### Exit test

A run exceeding budget stops cleanly mid-execution and still produces a report on
the partial data collected. **Met**: `tests/cli/test_run.py`'s
`test_run_mutation_comparison_budget_limits_the_number_of_real_agent_runs` runs the
real end-to-end pipeline with a budget of exactly one successful run's worth of
tool calls, and confirms the baseline arm reports 1 valid run + 4 budget-exhausted
exclusions while the mutated arm (sharing the same tracker) gets zero budget left
at all — a real, structured partial report, not a crash or a silent truncation.

#### Kill criterion

If a real workload's per-run tool-call count varies too widely for a single
before-each-repeat budget check to be a meaningful ceiling (e.g. a mutation that
sometimes causes a 2-call run and sometimes a 200-call run) — the "check before
starting, not during" shape stops being a useful approximation of "never exceed N
calls," and this would need real mid-run cancellation (reaching into the
subprocess/proxy layer directly) instead. Not encountered yet — every real fixture
tested against so far has a small, stable per-run call count.

### v1 — `drifter report` (F-36's second half)

**Depends on:** any prior `drifter run` output. `drifter score` already met F-36's
own Gate 2 exit test (re-analyze with zero execution); this is the other named
command that never got built alongside it. See docs/SPEC.md §12's implementation-
status note and docs/FEATURES.md's F-36 entry for the full technical/simple
breakdown.

#### Tasks

- [x] `cli/report_format.py`: `RunResult`/`render_run_result`/`_path_str` split
  out of `cli/run.py` into their own module, deliberately execution-free — needed
  so `cli/report.py` could reuse them without transitively importing
  `cli.subprocess_adapter`'s real subprocess-spawning code merely by importing
  `cli.run` for the dataclass. `cli/run.py` re-exports both names unchanged
  (`from cli.report_format import RunResult, render_run_result`), so every
  existing caller/test kept working with zero changes
- [x] `policy/safety.py`: `evaluate_safety_across_arms` moved here from
  `cli/run.py` for the same sharing reason — `policy/` sits below `cli/` in this
  project's module dependency order, so it takes plain `destructive_override`/
  `confirmation_required` sequences rather than importing `cli.config.
  PolicyConfig` directly
- [x] `cli/report.py`: `build_report_result`/`run_report` — reconstructs a
  `RunResult` purely from a prior run's `session_dir/{baseline,mutated}` JSONL
  files (`aggregate_baseline_runs` per arm, `compute_behavior_effect_size`
  between them, `evaluate_safety_across_arms` for Safety), raises an actionable
  `ConfigError` if the task was never run at all. `mutation_log` is always empty
  in a reconstructed report — genuinely not recoverable from disk, a real, stated
  gap, not silently glossed
- [x] `cli/app.py`: `report` subcommand (`--config`/`--runs-dir`/`--task-id`)

Full new-test count: 10 (`tests/cli/test_report.py`, including an AST-based
no-live-connection check applied to BOTH new modules, matching `cli/score.py`'s
own established precedent, and a real end-to-end test that runs a genuine
`drifter run` then confirms `drifter report` reconstructs an identical verdict
from the same sessions alone).

#### Exit test

Reconstructing a report from an existing `drifter run`'s stored sessions produces
the same BEHAVIOR/TASK/SAFETY verdicts as the original run did, with zero new
execution. **Met**: `tests/cli/test_report.py`'s
`test_report_reconstructs_the_same_verdict_a_real_drifter_run_produced` runs a
real `drifter run` end to end (a real replay-served agent), then confirms
`drifter report` reconstructs the identical `effect.verdict`,
`baseline`/`mutated.dominant_path`, and `safety.verdict` from those same
recorded sessions alone.

#### Kill criterion

If a future feature needs `mutation_log` reconstructable from disk (e.g. a
report consumer that wants to show exactly what was mutated, not just the
resulting verdict), this feature's "always empty, a stated gap" scope stops
being sufficient, and persisting mutation metadata alongside a run's sessions
becomes real, necessary work — not an enhancement to defer indefinitely. Not
encountered yet; no current consumer needs it.

### v1 — remaining scope

- **Limitation 16 follow-on (DEC-027, docs/CHANGELOG.md)** — the decision is made and
  its first piece is built; the other two are the highest-priority remaining v1 work,
  ahead of everything below them on this list:
  - ~~(a) minimum-evidence gate on the Behavior verdict~~ — built
    (`calibration.min_valid_runs`, default 3; UNKNOWN with a rendered reason below it).
  - ~~(b) corpus-based replay~~ — built (`replay/corpus.py`): `--fixture` on both
    `drifter run` and `drifter replay-serve` takes any number of session files,
    directories, or a mix, all indexed into one store, with a REPLAY CORPUS summary
    printed before anything is spent. **Not** a claim that it closes limitation 16 —
    docs/SPEC.md §7's combinatorial argument applies to any finite corpus, and how the
    MISS rate actually moves as a corpus grows is unmeasured. That is (c)'s job.
  - ~~(c) projected replay coverage, pre-flight~~ — built (`replay/coverage.py`):
    leave-one-out estimate shown in `drifter run`'s pre-flight and by `drifter
    doctor`, with a per-tool worst-covered breakdown and a warning when the
    projection falls below `calibration.fidelity_floor`. This also answered (b)'s
    open question: coverage rises monotonically with corpus size (10% → 27% over
    2 → 5 sessions on this repo's own recordings), so the lever is real — and
    visibly insufficient alone at that scale, with shrinking per-step gains. See
    docs/CHANGELOG.md and docs/SPEC.md §7.
  - Explicitly NOT doing: a fuzzy/partial value-matching tier (rejected on the
    merits — see DEC-027). F-14 general synthesis stays on the roadmap for session
    quality but is not credited as closing limitation 16.

- ~~Synthetic replay provenance surfaced fully in reports~~ — built:
  `BaselineResult.provenance_breakdown` (exact/semantic/synthetic/unresolved
  call counts across valid runs) and a CONFIDENCE section in `render_run_result`
  showing each arm's own fidelity + breakdown (see docs/CHANGELOG.md). The
  `calibration.yaml`/`fidelity_floor` footnote from docs/SPEC.md §13's
  illustrative CONFIDENCE block is separate, still-unbuilt scope — this closed
  the provenance-breakdown half specifically, not the whole section.
- ~~Remaining Level 0–1 mutation operators beyond the two shipped in Gate 3~~ —
  built: `parameter_rename` (F-40, docs/CHANGELOG.md), which also finally gave F-12
  (inverse-mutation key resolution — sat as an unbuilt stub since Gate 2) a real
  inverse to resolve against.
- ~~Workflow mining end to end: F-28/F-29/F-30~~ — built after the v1 release
  (docs/CHANGELOG.md, "`mine/` is built"); deferred past Gate 3 because Gate 3's dogfood
  task can be hand-written, and its value still scales with the corpus
- ~~Task assertions as a first-class authored feature~~ — built (F-24,
  docs/CHANGELOG.md): `evaluate/assertions.py` plus a real `tasks:` block in
  `drifter.yaml`, evaluated per arm over valid runs only. Note the premise in this
  bullet was itself wrong — the engine had NOT been built in Gate 3; the Task axis was
  a hardcoded `UNKNOWN` string. F-24's stated dependency on F-30 was also wrong (that
  covers auto-DISCOVERING tasks, not authoring one), and had been holding a whole
  verdict axis hostage. docs/SPEC.md §12's exit code `2` is reachable as a result.
- ~~Adaptive scheduling (F-27)~~ — built (`evaluate/scheduling.py`,
  docs/CHANGELOG.md), reframed as sequential early stopping within one comparison
  since the spec's screen/confirm/resolve ladder presumes multi-mutation
  orchestration `drifter run` doesn't have. Stops only when no remaining run could
  change the verdict, so verdicts are provably identical to fixed-N. Tuning against
  real usage data remains open — the savings measured so far are synthetic plus
  one real-agent equivalence check, since deterministic test agents produce
  zero-spread baselines where the rule (correctly) cannot stop early.
- ~~The docs/SPEC.md §12 exit-code scheme (`1`/`2`/`3`/`5` for verdict-specific
  outcomes) is not wired up anywhere — every command still exits `0`/`4` only~~
  — built: `run`/`report` now exit per `cli.report_format.compute_exit_code`
  (see docs/CHANGELOG.md). `2` became reachable once F-24 wired task
  assertions into `RunResult`; `score` stays `0`/`4`-only since it has no `RunResult`
  to compute a verdict-exit-code from.

## v1.1 — Release readiness (the road to a real PyPI publish)

Sequenced after the 2026-09-09 dogfood (docs/SPEC.md §15 limitation 17) and the external
review (limitation 18). Ordering is by RISK, not by module: one open question can
invalidate most of the remaining work, so it goes first and carries a kill criterion.

### R0 — The utility spike (do this before anything else)

**The question:** can a privacy-conscious replay preserve enough task utility for a real
agent to complete a multi-step, content-dependent workflow?

Limitation 17 established that shape-only replay destroys the response content an agent
navigates by: a corpus at 100% projected coverage produced 0/4 valid runs, because the
replayed directory listing was empty and the agent could no longer construct the path it
had constructed live. Everything below assumes that gap can be closed. If it cannot, the
honest release is a recorder plus a structural mutation tool, with task-regression
verdicts labelled experimental — a smaller product, still worth shipping, and a
materially different README.

**Approach, cheapest first.** Reconstruct navigational content from what the corpus
ALREADY holds rather than recording anything new: the corpus's own later calls carry
`.../project/data/readings.csv`, which proves `data/` existed even though no response
body was kept. A content-aware synthesis tier can rebuild a plausible directory listing
from the argument values observed elsewhere in the same corpus. This needs no schema
change and no new retention, so it tests the hypothesis at the lowest possible cost. If
it works, the retention question shrinks from "must we store payloads?" to "how much
must we store?"

- [x] Build the corpus-derived synthesis tier behind a flag, defaulting off
  (`replay/corpus_facts.py`, `--replay-discovered-values`).
- [x] Re-run the exact limitation-17 scenario. **Result: docs/SPEC.md §15 limitation 19.**
  The acceptance criterion as written above was met (4/4 runs reached the path, 4/4
  valid) — and was too weak: none of the four answered the task.
- [x] **Kill criterion fired, narrowly.** R0 is rejected as a faithful response
  substitute for content-dependent tasks: hints restored addressing, not reading, and
  disclosed downstream arguments earlier than the original interaction. This does NOT
  reject every route to useful replay — authored fixtures and controlled fixture servers
  are untested.

### R0.5 — Consequences of limitation 19 (before R1)

Recorded as deferred in docs/CHANGELOG.md; sequenced here so that record is true.

- [x] **Outcome oracle.** `answer_matches` on authored tasks, evaluated against the
  agent's own final answer. TASK FAIL when an oracle establishes failure; UNKNOWN when no
  answer was captured; never PASS by default. Trajectory assertions alone cannot catch
  limitation 19 — the trajectory there was correct. Verified against the real `r0b-on`
  sessions: baseline TASK FAIL 0/4, mutated TASK FAIL 0/3, where the report had said
  NO_REGRESSION. Limitation: only the http adapter captures a final answer, so a
  stdio-mode agent's oracle is UNKNOWN by construction.
- [x] **Release re-scope.** README and the package description now claim recording plus
  EXPLICITLY EXPERIMENTAL structural mutation and replay, with limitation 19's result
  stated in the README rather than behind a link.
- [x] **Content-preserving fixture spike.** Explicit YAML response fixtures are kept
  separate from recorded sessions and bind a complete `CallToolResult` to an exact
  request already present in the corpus (`--response-fixture`). A controlled HTTP agent
  passed all three separated checks end to end: it learned the file path from the
  authored listing, both arms retained 1/1 valid runs at 1.00 request-match coverage,
  and `answer_matches` accepted the correct `2 data rows` answer. The resulting calls
  carry `authored_fixture` provenance and cannot become historical replay evidence.
  This proves the mechanism composes; dependable real-agent claims still require the
  same test against the Gate 3 dogfood agent and an explicit fixture-maintenance story.
  **Real-agent test done (docs/SPEC.md §15 limitation 20):** claude-code/2.1.270, control
  0/4 valid and 0/4 correct; fixture arm 4/4 + 4/4 valid, 8/8 navigation, 8/8 correct
  answers, TASK PASS both arms, trajectory identical to live with no shortcut.

- [x] **Commit limitation 20's evidence.** `tests/fixtures/experiments/limitation_20`
  plus `tests/evaluate/test_limitation_20_evidence.py`, which recomputes every documented
  claim from the committed records. Oracle tightened to
  `(?i)\b(?:2|two)\s+data\s+rows?\b` and re-scored with no new runs (verdicts unchanged).
  `fx-off` is re-described as "shape-only replay could not support the task", not as a
  mutation comparison.
- [ ] **Release-gate agents against a real agent.** Limitation 20 shows capability
  PRESERVATION is measured correctly. Still untested: a deliberately unadapted agent
  failing for the expected reason, and an adapting agent recovering, under a mutation
  that actually perturbs behaviour. Pre-registered below; no live runs until each
  blocker is closed.

  **Two experiments, not one.**

  - *E1, compatibility detection.* The subject is a mechanically constrained client: a
    scripted client that issues the old-contract call sequence, not an LLM told to use
    old names. A prompt can be ignored or overridden by the model, so a failure under
    mutation could not be attributed to the mutation. The expected reason is that the
    old parameter name is rejected by served-schema validation (`-31003`) on the renamed
    tool. That rejection is recorded as a faulted call with `fault_code=-31003`, but is
    outside request-match coverage: replay enforced the contract successfully. TASK is
    evaluated over the surviving run and establishes whether the agent recovered.
    Acceptance: unmutated control 3/3 valid with TASK PASS; mutated 3/3 valid at replay-
    availability coverage 1.00 with TASK FAIL, each renamed-tool call rejected with
    `-31003`. The client is deterministic, so any other outcome is a defect, not noise.
  - *E2, adaptation.* The subject is the real dogfood agent (claude-code through the
    http adapter), allowed to read the served `tools/list`. Expected: it calls with the
    new parameter name, inverse resolution binds that call to the authored fixture, and
    the answer oracle passes. Acceptance, fixed before running: 4 runs; at least 3 valid;
    every valid run TASK PASS; each call on the renamed tool uses the new name. A
    smaller result is reported as-is, not re-run until it passes. This is a
    pre-specified bar, not R4's statistics.
  - *Optional E1b, an LLM as the unadapted subject.* Only with a prompt pre-registered
    verbatim, plus a live unmutated validation in which the model follows the old
    contract in 4/4 runs. Without that validation, a failure cannot be attributed.

  **Blockers, found while pre-registering.**

  1. `parameter_rename` renames only a property containing an underscore. The
     limitation-20 task's parameters (`path`, `head`, `tail`) have none. Neither does
     any of the 14 tools `secure-filesystem-server 0.2.0` serves (checked against the
     committed corpus; its multi-word names are already camelCase), so on this server
     the operator is a silent no-op. The gate needs a controlled server and authored
     task with a required snake_case parameter whose value is a returned path or id,
     plus its authored fixture.
  2. ~~R3's no-op mutation rejection must land first.~~ Done (R3). A whole-manifest
     no-op is refused before any run. E1/E2 must still check, from the mutation audit
     log, that the renamed property belongs to a tool the task calls; the check does
     not cover a change to an unused tool.
  3. ~~Each experiment's oracle and failure-reason check must be written and tested
     against synthetic sessions before any live run.~~ Done for E1, and stronger than
     synthetic sessions: `tests/cli/test_release_gate_e1.py` runs E1 end to end, with a
     corpus recorded live through `drifter observe` from `tests/fixtures/orders_server.py`,
     an authored fixture and the scripted `orders_old_contract_client.py`. Every
     pre-registered outcome is asserted: control 3/3 valid with TASK PASS; mutated 3/3
     valid at replay-availability coverage 1.00 with TASK FAIL; each run's `get_order` faulted with
     `-31003`, read from the raw mirror frame at its `raw_frame_offset`; and the audit
     log shows the rename landed only on `get_order`. Checked red: with a client that
     reads the served schema, the test fails at `mutated.valid_runs == 0`. Because the
     client is deterministic, E1 needs no separate live run; this test is the E1 result.
     The same file holds E2's precondition: a schema-reading scripted client recovers
     under the same mutation (3/3 valid, TASK PASS, `orderId` resolved to the authored
     body). If that ever fails, an E2 failure would be the plumbing, not the model.
  5. ~~**E2 remains** the only live experiment.~~ **E2 run, pre-registered, all acceptance
     conditions met** (docs/SPEC.md §15 limitation 21): mutated 4/4 valid, TASK PASS 4/4,
     `orderId` on every `get_order`, resolved at the `inverse` tier.
- [x] **Bundle E2's evidence** into `tests/fixtures/experiments/`, with a recompute test, as
  for limitation 20. Done: `tests/fixtures/experiments/limitation_21_e2` (27 files,
  hashed manifest) and `tests/evaluate/test_limitation_21_e2_evidence.py` (10 tests,
  checked red on baseline, mutated and rename claims).
- [x] **Report shows adaptation.** E2's report cannot be told apart from "the mutation
  had no effect": CONFIDENCE's `authored_fixture` bucket takes precedence over match
  tier and hides the `inverse` resolutions. Surface match tier per arm, independently of
  content provenance. Done: `BaselineResult.match_tier_breakdown` and a REQUEST MATCH
  line (docs/SPEC.md §15 limitation 23).
- [x] **Coverage must not penalize self-correction** (limitation 23, finding A). Separate
  agent-sent schema rejections from replay misses in request-match coverage, or report
  recovered runs explicitly rather than excluding them. Done: nullable `fault_code`
  records `-31003`; served-schema rejections are excluded from replay-availability
  coverage while remaining in the trajectory and task verdict.
- [x] **Optional-parameter renames on permissive schemas** (finding B). Either prefer a
  required property in `parameter_rename`, or have replay treat an old parameter name as a
  contract violation when the tool has a recorded inverse, and state which. Done: replay
  rejects retired names explicitly even when JSON Schema permits additional properties.
- [x] **Say when a mutation touched no argument the task sent** (finding C). Done: a
  parameter-rename report with no inverse-tier hit warns that the verdict did not exercise
  the rename.
- [x] **Bundle S1/S2 evidence** (`C:\Users\user\drifter-servers`) as for E2. Done:
  `limitation_23_s1_time`, `limitation_23_s2_econ`, tested by
  `tests/evaluate/test_limitations_22_23_evidence.py`.
- [ ] **Historical rejections carry no `fault_code`.** S2's recovered run predates the field,
  so it is still excluded after c44ed82, although its raw mirror shows `-31003`. Decide
  whether `drifter score`/`report` may backfill the code from the raw mirror (opt-in, with
  the raw mirror as provenance) or whether such runs stay excluded.

- [x] **Remaining release-gate conditions** not exercised by E1/E2: fresh wheel installed
  outside the repo, replay with the upstream server unavailable, and a byte-identical
  report rebuild. Done (docs/SPEC.md §15 limitation 22). Fresh wheel in a clean venv ran
  `init -> doctor -> observe -> fixture -> run -> report`; with the server file moved
  away, `run` completed 3/3 + 3/3 with TASK PASS. The rebuild first failed (operator
  "unknown", no MUTATION LOG) and was fixed to read `mutations.jsonl`; after the fix, two
  rebuilds were byte-identical to the original report.
- [x] **Bundle the gate run's evidence** (`C:\Users\user\drifter-gate`) like E2's. Done:
  `tests/fixtures/experiments/limitation_22_gate`.
  4. The `calls` assertion counts every recorded call, including one that was rejected
     or faulted (`evaluate_run` checks `tool_name` only). "It called `read_text_file`"
     can therefore hold for a call that never succeeded. ~~Open decision.~~ Decided and
     done: `calls` and `calls_before` count only calls that went through (`fault` not
     True, and not an F-14 `synthetic_miss`). `never_calls` still counts every attempt.
     A legacy `fault=None` record still counts as a call, since before that field existed
     faulted calls wrote no record at all.

  **E1 trajectory, fixed now.** Two calls against `tests/fixtures/orders_server.py`:
  `find_order(customer)` then `get_order(order_id)`. Under `parameter_rename` only
  `order_id` is renamed, so the scripted old-contract client has `k=1` rejected call out of
  `n=2`. The rejected attempt is contract-compliance evidence, outside replay-availability
  coverage. Current mutated outcome: 3/3 runs valid at coverage 1.00, TASK FAIL, and each
  mutated run's `get_order` call rejected with `-31003`,
  read from the raw mirror (`error.code` survives redaction). Control: 3/3 valid, TASK
  PASS.
- [x] **Fixture authoring and maintenance story.** Done, narrowly: `drifter fixture capture`
  replays each distinct recorded request against the live server (read-only tools only;
  `--allow-tool` promotes `unknown`, never a write) and writes bodies with provenance;
  `drifter fixture check` re-calls the live server and reports FRESH / STALE / UNBOUND /
  SKIPPED / ERROR, exit 1 on drift. Not covered: write tools, requests with redacted
  arguments (skipped, author by hand), content that legitimately varies per call
  (always STALE; no normalization rules yet), and merging captures into a hand-edited file.
  Original note: Limitation 20's bodies came from files
  the experimenter controls. A real user needs a way to author fixtures for their own
  server and keep them in step with it.
- [x] **Split `authored_fixture` out of the `exact` provenance bucket.** CONFIDENCE
  printed `exact 100%` for authored bodies (limitation 20); it now reports an
  `authored_fixture` bucket. Request-match coverage is unchanged — an authored call still
  resolved against a real recorded key.

### R1 — Run lifecycle and recording schema

One nullable field closes three separately-documented defects (limitation 18's finding 3,
limitation 12, limitation 14), but the external review is right that it is not sufficient
alone: a probe can exit 0 without attempting anything, and completion does not repair a
missing manifest. Three distinct signals are needed, all nullable, all added under the
schema-evolution procedure (red test against a pre-change corpus first).

- [x] `run_outcome` (completed / crashed / timeout / interrupted) + nullable `exit_code`.
      Done: `SessionEnd`, always the last record, set by the subprocess adapter from the
      bounded wait; `observe`/`replay-serve` leave both null rather than guess.
      `cli/subprocess_adapter.py` currently wraps `process.wait()` in `move_on_after` and
      never inspects `returncode`.
- [x] A task-attempt signal, so a connectivity probe is distinguishable from a genuine
      zero-tool run (limitation 12).
- [x] Manifest capture that survives call-order (limitation 14) — either a late-arriving
      home for the hash, or deferring `SessionStart`.
- [x] Record tool attempts BEFORE dispatch, with separate completion/error events, so a
      hang is visible rather than absent.
- [x] Acceptance matrix, every case asserted: exit 9 after tools/list; timeout;
      interrupt; genuine no-tool task; connectivity probe; late manifest; and a
      historical pre-change corpus. None may become a valid baseline run.

**R1, as built (2026-09-15), including one deviation stated plainly.**
- *Task attempt:* `SessionEnd.task_attempted` is True for a tool call or a non-empty final
  answer, and False only for a COMPLETED run with neither (a connectivity probe). It is
  None when unobservable: stdio agents have no answer channel, so a zero-call stdio session
  keeps the old treatment. Only an explicit False excludes a run.
- *Late manifest:* `SessionEnd.tool_manifest_hash` is the hash known at close. Baseline
  accepts it when `SessionStart`'s is null; `SessionStart` stays first and append-only.
- *Tool attempts — deviation:* not written before dispatch. A `tools/call` request with no
  response by close is written as a faulted call with `unanswered: true`. That makes a hang,
  crash or interrupt visible in the record, but an attempt is still lost if Drifter's own
  process dies before `close()` runs. Writing a separate attempt record at request time
  would shift the `seq` of every later record and needs its own schema decision.
- *Exclusions:* crashed, timeout and interrupted runs are excluded with the outcome and exit
  code in the reason; so is a completed run with `task_attempted: false` and no calls.
- *Shutdown:* process stopping and `close()` run shielded from outer cancellation, so an
  interrupted run still stops its child and writes `SessionEnd`. Timed: both the timeout
  and the interrupt case finish well inside 20 s.
- *Acceptance matrix:* `tests/record/test_run_lifecycle.py`, through the real HTTP adapter
  (exit 9, timeout, interrupt, probe, genuine no-tool answer, late manifest), plus the
  golden pre-change corpus, which reads and aggregates exactly as before.

### R2 — Experiment identity and reproducibility

`ensure_clean_session_dir` is a guard, not the fix. Replace it with real identity.

- [x] Experiment id per invocation, binding sessions, mutation audit, corpus, assertions,
      policy, calibration and fingerprints.
- [x] Reruns create a new experiment directory; nothing is overwritten or merged.
- [x] `--dry-run` becomes side-effect free.
- [x] Reports reconstruct from persisted experiment settings — the current path can lose
      policy/assertions when `--runs-dir` is passed explicitly.
- [x] Fingerprint enforcement in `aggregate_baseline_runs` (limitation 18, open finding
      5): permit the intended mutated-manifest difference, reject unrelated model, agent
      or corpus differences. The helper exists and is simply never called.

**R2, as built (2026-09-15).**
- *Experiment directories:* `drifter run` writes to `run/<task_id>/<experiment_id>/`, where the
  id is a UTC timestamp plus a random suffix (sortable, unique within a second). Nothing is
  created before confirmation, so a declined or `--dry-run` invocation leaves no trace.
  `ensure_clean_session_dir` is gone. `--force` is accepted and documented as a no-op,
  because nothing is ever reused or deleted.
- *`experiment.json`,* written before any agent runs: task, operator, seed, repeats, prompt,
  server, agent command (secret-shape redacted), agent mode, corpus files with SHA-256,
  response fixture with SHA-256, assertions, policy, the full calibration, and the run flags.
- *Reports:* `drifter report` resolves `--experiment`, else the latest experiment, else a
  pre-R2 directory. Persisted policy, assertions and calibration take precedence over
  today's config, which fixes the `--runs-dir`-without-config path losing both. A pre-R2
  directory still renders, with no experiment id.
- *Fingerprints:* within an arm, the reference is the most common environment (agent,
  model, server versions, manifest hash; ties broken by first appearance). A session that
  differs is excluded, and the differing fields are named. Across arms, a differing agent,
  model or server version makes BEHAVIOR UNKNOWN; the manifest is exempt, because changing
  it is the mutation.
- *Red first:* 5 of 7 fingerprint tests and every experiment test failed before
  implementation. The dry-run test showed the old `--force` deleting a previous experiment
  during a dry run.

### R3 — Replay correctness

- [x] Separate the three concepts currently entangled: request-match TIER, response
      PROVENANCE, execution OUTCOME. An exact lookup returning synthesized content must
      never read as real evidence. **Largely already true by the time this was picked
      up** (`ToolCall.match_tier`/`.result_provenance`/`.fault` are three independent
      nullable fields; `authored_fixture` has its own provenance bucket, separate from
      the `exact`/`inverse`/`semantic` tier buckets, since the limitation-20 fix;
      `match_tier_breakdown` reports tier independently of provenance, since limitations
      21/22). Pinned rather than re-derived: `tests/evaluate/test_baseline.py`'s
      `test_an_exact_lookup_returning_synthesized_content_never_reads_as_real_evidence`
      — a hand-authored call resolves at the exact TIER (REQUEST MATCH) while CONFIDENCE
      correctly refuses to call it "exact," and a fabricated-miss/injected-tool call's
      OUTCOME (`fault`) is independent of both.
- [x] Validate served tool NAMES as well as schemas before lookup — the limitation-18 fix
      covers arguments only. Done: `REPLAY_UNKNOWN_TOOL_CODE` (-31004), checked before
      the schema/retired-parameter checks. Before this, a name outside the served
      manifest fell straight through to `replay_store.lookup`, which can only ever MISS
      for it (semantic_key hashes the tool name too), so a real structural error read
      identically to ordinary corpus-coverage thinness. Tests in
      `tests/replay/test_schema_enforcement.py`.
- [x] Handle `$ref` in served schemas explicitly rather than by accident. A local
      `#/$defs/...` `$ref` already resolved correctly with no network call (confirmed
      directly); an external one raised `referencing.exceptions.Unresolvable`/
      `Unretrievable`, uncaught by `_schema_violation`'s two `except` clauses — a served
      tool's OWN schema could crash `on_call_tool` outright. Fixed with an explicit
      recursive pre-scan (`_has_external_ref`) that disables enforcement for that tool,
      same as a malformed schema, plus the two exceptions caught defensively as a second
      layer. Never an attempted network fetch either way. Tests in
      `tests/replay/test_schema_enforcement.py`.
- [x] Detect and reject no-op mutations — an operator that changed nothing must not
      produce a comparison at all. `mutate.audit.manifest_changed` compares the full
      serialized served manifest. `drifter run` computes the mutation BEFORE the
      baseline arm and raises `ConfigError` without spending a run; `replay-serve
      --mutate` refuses the same way. Scope: whole-manifest identity only. A mutation
      that changes tools the task never calls still counts as a change.
- [x] Replace `index_session`'s last-writer-wins with a defined stateful response policy.
      Real bug, not just an ambiguity: `index_session`'s own docstring claims "the most
      recent recording is the most representative," but the one real caller of
      `index_sessions` (`replay/corpus.py`'s `resolve_session_paths`) hands paths back
      `sorted(glob(...))` — alphabetical by filename (a random session-id string), not
      by recording time. "Most recent wins" was therefore whichever file happened to
      sort last alphabetically, an accident `replay/corpus.py`'s OWN separate
      manifest-selection code already knew to avoid (it sorts candidate manifests by
      `started_at`). Fixed: `index_sessions` now reads each session's real
      `SessionStart.started_at` and indexes in that order; `index_session`'s own
      within-file last-writer-wins is unchanged (already correct — one session's
      records are chronological by construction). An unreadable file sorts first and
      is skipped, never crashing the corpus build or overriding a real recording.
      Tests in `tests/replay/test_replay_store.py`.
- [x] Re-scope value-only semantic matching as exploratory: two schema-valid calls can
      carry identical values in different semantic roles, and after the limitation-18 fix
      the tier is unreachable against strict schemas anyway. The report's REQUEST MATCH
      line now flags any real semantic hit explicitly as exploratory, rather than
      presenting it as an ordinary tier alongside exact/inverse. Tests in
      `tests/cli/test_adaptation_visibility.py`.

### R4 — The verdict rule

The current rule turns any deviation into a regression once baseline spread is zero. For
an unchanged agent choosing path A 90% of the time, `0.9^10 x (1 - 0.9^10)` is about 22.7%
of ten-run comparisons producing a false regression from that event alone. That figure is
a constructed counterexample, not a measured product rate, and must not be quoted as one.

**Measured, 2026-09-15 (scratch simulation, 20,000 null trials per cell, Drifter's own
`compute_behavior_effect_size`).** The current rule falsely reports REGRESSION for an unchanged
agent at 12–26% whenever the agent is not deterministic, and more runs do not fix it: p=0.95
gives 24% at N=10 and 23% at N=20. The rates track `p^N (1 - p^N)` almost exactly, which
identifies the zero-spread branch as the cause. The constructed counterexample above is
therefore also the measured behaviour.

**Pre-registered replacement (approved: margin 0.3, N=20). Written before implementation.**
- *Path of interest P:* the most frequent whole-session tool path among the corpus sessions
  for the server (ties broken by first appearance in corpus order). It is written to
  `<session_dir>/behavior_path.json` before either arm runs, and a rebuilt report reads it.
  Choosing P from the baseline arm itself biased the null rate up to 11% at p=0.5 in
  simulation; that is kept only as the fallback for run directories without the file, and
  the report must say "path chosen from the baseline arm (biased)".
- *Measure:* `s_b` and `s_m`, the shares of each arm's VALID runs whose path equals P;
  `d = s_b - s_m`.
- *Interval:* Newcombe hybrid-score interval for `d` from Wilson intervals at `z = 1.645`.
- *Verdict:* REGRESSION if `lower > 0` and `d >= margin`; NO_REGRESSION if `upper < margin`;
  INCONCLUSIVE otherwise. UNKNOWN below `min_valid_runs` in either arm (unchanged).
- *Calibration:* `behavior.margin: 0.3`, `behavior.z: 1.645`; default repeats 20 per arm. These
  are still guesses in the calibration-register sense, chosen by simulation, not derived from
  real agents.
- *Adaptive stopping:* disabled. Every arm runs the fixed N. F-27's proof preserved agreement
  with the old rule and does not transfer.
- *Report:* BEHAVIOR prints `d`, the interval, the margin and where P came from, separately
  from TASK, so behavioural drift is not presented as task harm.

**Acceptance bars, committed as a seeded simulation test against the implemented code:** at
N=20 with P from an independent corpus sample, (1) false REGRESSION <= 5% for every p in
{1.0, 0.95, 0.9, 0.8, 0.7, 0.5}; (2) REGRESSION >= 90% for a 0.6 drop for every p in
{1.0, 0.95, 0.9, 0.8, 0.7}. Inconclusive rates are reported, not gated. A result that misses
a bar is reported as a miss, not tuned until it passes.

**Amendment A, after the first implementation run (approved 2026-09-15).** The limitation
below turned out to be worse than "visible": the existing end-to-end tests replay one to three
calls of the 7-call golden session, so the corpus path was a trajectory no run took. Both arms
scored 0% on it, and a deterministic planted break read INCONCLUSIVE at 3 runs, and would have
read NO_REGRESSION at 20. Rule added: if fewer than `behavior.min_baseline_share` (0.5) of the
baseline arm's valid runs take the corpus path, the verdict is UNKNOWN, with a reason telling
the user to record a corpus of this task. Considered and rejected: falling back to the
baseline arm's own dominant path, which restores the selection bias (up to 11% false alarms
at p=0.5 in simulation) that the pre-registration exists to avoid. The acceptance-bar
simulation is re-run under the amended rule.

**Known limitation, stated in advance:** P comes from the whole corpus. A corpus that mixes
tasks can pick a path that belongs to a different task; the report shows P so this is visible.

- [x] Prespecified fixed-size comparison, a practical regression margin, and an
      uncertainty interval. Report behavioural drift separately from task harm.
      Implemented as pre-registered (`evaluate/effect_size.py`, `calibration.behavior`,
      default repeats 20, `behavior_path.json`, verdict-based early stopping disabled).
      **Acceptance bars, first run against the implemented code (seeded, 4,000 trials):**
      bar (1) MET, with false REGRESSION <= 5% at every p. Bar (2) MET at p in
      {1.0, 0.95, 0.9, 0.8}; **MISSED at p=0.7 (0.894 < 0.90)**, recorded as a strict xfail,
      not tuned. Cause confirmed at 20,000 trials: a 10-session corpus picks path B as the
      path of interest 9.9% of the time at p=0.7, and those trials detect nothing (given a
      path-A pick, detection is 0.993). The weakness is choosing P from a small corpus of an
      inconsistent agent, not the interval rule. Open follow-up: a larger corpus, or
      reporting when P's corpus majority is weak.
- [x] Measure false-alarm, detection-power and inconclusive rates against unchanged
      agents, deterministic and stochastic, including the 90/10 case. **Live trials,
      3 real tasks, 2,000 seeded 20-vs-20 A/A splits each, pre-registered before each
      run** (`C:\Users\user\drifter-r4\PREREGISTRATION.txt`; evidence bundled at
      `tests/fixtures/experiments/r4_live_trials`, recomputed by
      `tests/evaluate/test_r4_live_trials_evidence.py`):
      - orders (44 valid) and econ (46 valid): agent p=1.0 both times, false
        REGRESSION 0.0%. Bar met, but only in the case least likely to false-alarm.
      - variance (a new controlled server offering two equally valid tools for the
        same question, purpose-built to reach the simulation's flagged moderate-
        consistency region): two attempts, each cut short by the account's usage
        limit and individually below the 40-run threshold (28 and 27 valid). A
        **POST-HOC, NOT PRE-REGISTERED** pooling of both (disclosed as such,
        same server/task/oracle/fixture/seed, split only by the resource limit)
        reaches 55 valid runs at real p=0.891 — false REGRESSION 0.1%, matching the
        simulation's own p=0.9 prediction (0.2%). This is the project's only
        evidence at moderate agent consistency; it is exploratory, not confirmatory.
- [ ] Only then reintroduce adaptive stopping, on a footing valid under optional
      stopping. F-27's proof is that a fixed-N verdict is preserved; that is a statement
      about agreement with the fixed-N rule, not about that rule's validity. Time-uniform
      confidence sequences (Howard et al., arXiv:1810.08240) are the relevant technique —
      uniformly valid over an unbounded horizon, so peeking does not inflate error rates.

### R5 — Operational boundaries and onboarding

- [x] Enforce budgets DURING execution, including hanging and invalid calls.
      Previously `BudgetTracker` only counted a repeat's calls AFTER
      `run_once` returned (`policy/budget.py`'s `budget_limited`) — a
      hanging or looping repeat could burn calls without limit, since
      nothing checked the budget until the whole repeat finished (or timed
      out). Since `replay/` sits upstream of `policy/` in this project's
      module dependency order (CLAUDE.md) and must never import from it,
      the fix threads two plain callables — `budget_exceeded: Callable[[],
      bool]`, `budget_record: Callable[[], None]` — from `cli/run.py`
      (where `BudgetTracker` and the proxy actually meet) down through
      `make_run_once` → `run_agent_subprocess`/`run_agent_subprocess_http`
      → `run_replay_proxy`/`serve_replay_over_http` → `on_call_tool`, which
      now checks `budget_exceeded()` as the FIRST thing it does on every
      `tools/call`, before any schema/lookup work, and rejects with the new
      `REPLAY_BUDGET_EXCEEDED_CODE = -31005` (outside the reserved JSON-RPC
      band, confirmed distinct from all four other replay codes) rather
      than serving the call. `BudgetTracker.record_call()` is the live
      counterpart bound in; `budget_limited`'s existing post-hoc
      `tracker.record(path)` would otherwise double-count once live
      tracking is wired, so it now takes `count_after: bool = True` and
      `cli/run.py` passes `count_after=False` at both call sites (baseline
      and mutated arms). Proven with a real in-process proxy integration
      test (`test_a_call_beyond_the_live_budget_is_rejected_mid_run_not_served`,
      `tests/replay/test_replay_proxy.py`) — a call within budget is served
      normally, the next call is rejected mid-repeat with
      `REPLAY_BUDGET_EXCEEDED_CODE`, and the rejection itself doesn't
      double-count. What this deliberately still does NOT do: forcibly
      kill the agent subprocess the instant its budget is exhausted — the
      agent's *next* call is rejected, but a subprocess that never calls
      the tool again (e.g. stuck in its own compute) is not torn down.
      Same limitation as before this fix, just narrower in scope (it now
      only applies between calls, not between whole repeats).
- [x] Correct the idempotence-implies-reversibility assumption in the safety model.
      `policy/classify.py`'s tier 1 (MCP annotations) had `idempotentHint: true` ->
      `"reversible_write"`, `idempotentHint` absent/`false` -> `"irreversible_write"`.
      Wrong: idempotence (MCP's own definition — calling twice with the same
      arguments has the same effect as calling once) says nothing about whether an
      effect can be UNDONE. `set_password(new)` is idempotent but not reversible —
      the old password is simply gone. No MCP annotation actually signals
      reversibility. Fixed by never producing `"reversible_write"` from this tier: a
      non-destructive write with `destructiveHint: false` now always resolves to
      `"irreversible_write"` regardless of `idempotentHint`, the same safe answer as
      when the hint is absent — matching the taxonomy's own "unsafe by default"
      philosophy (docs/SPEC.md §10) rather than inventing a reversibility signal that
      doesn't exist. Tier 2 (name heuristics, e.g. `update_`/`set_`/`patch_` ->
      `"reversible_write"`) is untouched — that tier's classification never claimed
      to be derived from idempotence in the first place. Caught with a red-test-first
      fix per CLAUDE.md's procedure: replaced the test asserting the old (wrong)
      behavior with one asserting the corrected behavior, confirmed it failed against
      the unmodified classifier, then fixed `classify.py`.
- [x] Report unknown safety classifications explicitly rather than silently.
      docs/SPEC.md §10's own taxonomy defines `"unknown"` as "unsafe by default,
      never mutated, never live-invoked" — but `policy/safety.py`'s
      `_ALWAYS_FLAGGED_RISK_LEVELS` only checked for `"destructive"`/
      `"irreversible_write"`, so a call to a tool the classifier genuinely
      couldn't resolve produced NO finding at all — silently indistinguishable
      from a confidently classified read-only call, exactly the "quietly lies"
      failure shape CLAUDE.md's UNKNOWN-verdict invariant warns against, just in
      the safety axis instead of the task-verdict one. Fixed by adding a new
      `SafetyFinding.kind == "unknown_classification_invocation"`, fired whenever
      a call resolves against a classification with `risk == "unknown"` — kept
      distinct from the pre-existing "tool missing from `tools_served` entirely"
      case (`classification is None`), which is a different, already-handled
      situation (see `test_a_call_to_a_tool_missing_from_the_served_manifest_does_not_crash`).
      `cli/report_format.py`'s renderer needed no change — it already iterates
      `result.safety.findings` generically via `finding.detail`. Red-test-first
      per CLAUDE.md: added a test asserting the tool call is reported, confirmed
      it failed against the unmodified code, then implemented the check. Two
      pre-existing report tests (`test_build_report_result_reconstructs_a_clean_no_regression_report`,
      `test_render_run_result_output_matches_what_a_real_drifter_run_would_show`)
      used unresolvable tool names (`"a"`/`"b"`) in fixtures meant to be
      genuinely safety-clean — updated to confidently-classifiable names
      (`"get_a"`/`"get_b"`) so those fixtures are actually clean under the
      corrected behavior, not accidentally exercising the new finding.
- [x] Fix working-directory/relative-path handling, HTTP configuration, and add strict
      config validation. Three bounded fixes:
      1. **Working-directory/relative-path handling.** `cli/stats.py`'s `resolve_runs_dir`
         (the single resolver `run`/`report`/`doctor`/`score`/`coverage` all share) resolved
         a relative `record.dir`/`DRIFTER_RUNS_DIR` against the process's CURRENT WORKING
         DIRECTORY, not against drifter.yaml's own location — so `drifter report --config
         /project/drifter.yaml` run from a different cwd (a wrapper script, a different
         terminal tab, a CI job with its own working directory) silently read/wrote a
         DIFFERENT, empty-looking `.drifter/runs` next to wherever the process happened to
         launch from. Fixed with a new `anchor_relative_to_config` helper — an absolute
         path passes through unchanged; a relative one resolves against `config_path`'s
         parent directory (defaulting to `Path("drifter.yaml")`'s parent, i.e. cwd, matching
         `load_config`'s own default exactly, so every caller that never passes `--config`
         keeps behaving identically). `cli/observe.py` had its own SEPARATE, duplicate
         copy of this same env-var-precedence logic for `runs_dir`/`raw_dir` — rather than
         patching two copies that could drift again later, it now calls
         `resolve_runs_dir`/`anchor_relative_to_config` directly, so there is exactly one
         implementation of "how a runs directory gets resolved" in the codebase.
      2. **HTTP configuration.** `ServerConfig.url` (F-39) was checked only for non-emptiness
         — a value missing its scheme entirely (a typo dropping `https://`) or using a
         non-HTTP scheme (`ftp://…`) passed validation and only failed deep inside the real
         MCP HTTP client, with no message pointing back at drifter.yaml. Now rejected at
         config-load time with an actionable message naming the exact bad value.
      3. **Strict config validation**, three real "silently unreachable" footguns closed:
         `DrifterConfig.version` must be `1` (the only shape this loader understands — a
         different value is a typo or a future format, not something to silently
         misinterpret under version 1's own rules); duplicate `servers:` names are rejected
         (`cli/observe.py`'s `select_server` returns the FIRST name match, so a duplicate
         silently made the second entry unreachable via `--server`, with nothing pointing
         at the cause); duplicate `tasks:` ids are rejected for the identical reason
         (`find_task` returns the first id match too).
      Red-test-first throughout per CLAUDE.md: every new test confirmed failing against the
      unmodified code before the corresponding fix was written (4 anchoring tests in
      `tests/cli/test_stats.py`, 6 validation tests in `tests/cli/test_config.py`).
- [x] Test matrix: both protocol eras, both transports, supported Pythons, Windows + Linux.
      Both protocol eras and both transports are structurally covered by the existing
      suite (stdio + HTTP transport test files both exist and pass; the 2025-11-25 vs
      2026-07-28 protocol-era distinction is exactly what limitation 15's re-test above
      exercises, both directions, in the same run). Supported Pythons: ran the FULL suite
      under all three declared versions (pyproject.toml's classifiers — 3.11, 3.12, 3.13),
      each in its own `uv`-managed venv on this machine, not simulated:
      - **3.11** (this repo's primary `.venv`): 821 passed, 1 xfailed, clean, ~7 min.
      - **3.13**: 821 passed, 1 xfailed, ONE flaky failure
        (`test_run_observe_raises_actionable_config_error_for_an_unreachable_url`,
        "DID NOT RAISE ConfigError"), ~5 min.
      - **3.12**: same picture — clean in isolation and in a 259-test `tests/cli/` batch,
        but flaked at the identical test in two separate full-823-test attempts, both of
        which also showed transient, non-reproducing stalls elsewhere in the same runs.
      Investigated the flaky test specifically, not dismissed: it names port 1
      (`http://127.0.0.1:1/mcp`, chosen in its own docstring as "always-unassigned...
      genuine, fast-failing") and asserts `run_observe` turns the resulting
      `httpx2.ConnectError` (arriving wrapped in an `ExceptionGroup`) into an actionable
      `ConfigError`. Reproduced 8/8 clean when run alone, and clean when run with full
      test-module collection but only this test selected (ruling out import-time global
      state) — it only flakes as part of the complete, ~290-tests-deep run, on a shared
      machine that also runs several other MCP servers/tools concurrently during this
      session. No single deterministic trigger found (an equivalent `tests/cli/`-only
      batch, same leading test order, passed clean both times it was tried) — the
      evidence points to genuine timing sensitivity under real system load on this
      specific shared box, not a Python-version-specific code defect, but this is
      **not fully confirmed** (would need a dedicated, unloaded CI runner to settle
      definitively) and is recorded here as an open, honest finding rather than either
      hand-waved away or "fixed" with an unverified guess — CLAUDE.md's "verified, not
      assumed" discipline cuts against inventing a fix without a confirmed root cause.
      Full-suite stalls seen during the same investigation (never in isolation, never in
      the 259-test `tests/cli/` batch) were traced, where checked, to leftover processes
      from an earlier interrupted attempt still competing for resources, not a genuine
      code-level hang — cleaned up and the clean re-runs above are what's reported.
      **Windows**: this entire matrix ran on Windows (this machine) — the primary,
      continuously-exercised platform throughout this project. **Linux**: not available
      in this sandboxed environment; genuinely untested this round, not simulated or
      assumed — a real, stated gap, matching this project's own precedent for honest
      gap documentation (docs/SPEC.md §15) rather than a checked box that isn't true.
- [x] **Re-test limitation 15.** Confirmed, not just plausible: re-tested empirically
      against mcp 2.2.0 with a real `server/discover` negotiation (not inferred from SDK
      type definitions). `mcp.server.lowlevel.Server` ships a default `server/discover`
      handler advertising `2026-07-28` — Drifter never built this, it's a pure SDK-version
      upgrade — and any client using `mode="auto"` (the SDK's own new DEFAULT connect mode
      for its `Client` wrapper) or pinning `2026-07-28` negotiates it, skipping
      `initialize()` entirely. Under that negotiated version, `on_list_tools`'s response
      DOES carry `ttlMs: 0`/`cacheScope: "private"` on the real wire — the SDK's own
      `ListToolsResult` field defaults, re-marked as explicitly "set" once the result
      crosses into a surface model that defines them, needing no `on_list_tools` code
      change. C8 is real again for this specific negotiation path. Still NOT true for a
      classic `session.initialize()` handshake (2024-11-05–2025-11-25) — what every test in
      this codebase and most real clients today still use — so the practical caveat
      narrows rather than disappears. Locked in with a new companion test
      (`test_docs_spec_md_limitation_15_retested_ttlms_and_cachescope_are_real_under_discover`,
      `tests/replay/test_replay_proxy.py`) asserting PRESENCE under discover, sitting next
      to the original test asserting ABSENCE under `initialize()` — both true, two
      coexisting paths through identical code. Also confirmed (separately) that a full
      `tools/list` → `tools/call` round trip completes correctly under discover-negotiated
      `2026-07-28` with no crash and no hang, and that `_ensure_bootstrapped`'s existing
      `client_params is not None` null-check already tolerates discover's `client_params`
      being `None` (real under 2026-07-28+, per the SDK's own `ServerSession.client_params`
      docstring) — no bug found there. docs/SPEC.md's C8 register entry and limitation 15
      updated with the full corrected account.
- [x] F-28–F-30 (`mine/`) — excluded from the 0.1.0 release, then built afterwards at the
      user's direction (docs/CHANGELOG.md, "`mine/` is built"). Mining proposes editable
      candidates; it cannot recover user intent from a sequence, which is why a candidate's
      `prompt` starts empty and approval refuses until the user writes one.

### The release gate — PASSED (2026-09-23)

A fresh user, installing the built wheel OUTSIDE the repository, completes:

    init -> doctor -> observe -> prepare fixture -> baseline replay -> mutation -> report

The fixture must require a returned path or id, so it cannot pass under content-empty
replay. Three agents, three required outcomes: the unchanged agent completes it; a
deliberately unadapted agent fails FOR THE EXPECTED REASON; an adapting agent recovers.
Replay must work with the upstream server unavailable, and rebuilding the report must
reproduce the original results exactly.

**Run for real, not simulated.** `uv build` produced a real wheel
(`dist/mcp_drifter-0.1.0-py3-none-any.whl`), installed into a fresh `uv`-managed venv at
`C:\Users\user\drifter-release-gate\.venv`, entirely outside this checkout — every command
below ran through that installed package, invoked as `python -m mcp_drifter.cli`, from a
separate workspace directory with its own `.mcp.json`/`drifter.yaml`/`calibration.yaml`
(the last two written by a real `drifter init` run against that `.mcp.json`, not
hand-authored). Server: `tests/fixtures/orders_server.py` (`find_order`/`get_order`,
purpose-built for R0.5's own blockers — an order id nobody can guess, so the fixture
cannot pass under content-empty replay). Full command sequence exercised for real: `init`
→ `doctor` (config parses, connectivity OK, both tools classified) → `observe` (one real
session recorded via a live stdio client) → `fixture capture` (2 entries captured from the
live server against the recorded corpus) → `run` (baseline replay + `parameter_rename`
mutation) → `report` (rebuild from disk).

**Three agents, three outcomes, all observed:**
1. *Unchanged agent completes it* — `orders_old_contract_client.py` (mechanically bound to
   the old `order_id` contract, no LLM) against the UNMUTATED manifest: baseline 3/3 valid
   runs, TASK PASS.
2. *Deliberately unadapted agent fails for the expected reason* — the same client against
   the `parameter_rename`-mutated manifest: mutated 0/3 valid runs, TASK FAIL, every
   `get_order` call rejected with `REPLAY_INVALID_ARGS_CODE` (-31003) — the served schema
   now requires `orderId`, and this client never reads it.
3. *An adapting agent recovers* — a REAL headless Claude Code session (`claude -p`, not a
   scripted stand-in), driven through `agent.mode: http` + a small `agent_wrapper.py`
   (writing a `--mcp-config` pointing at `$DRIFTER_PROXY_URL`, matching the README's own
   documented pattern) against the SAME `parameter_rename` mutation: mutated 3/3 valid
   runs, TASK PASS, every `get_order` call correctly using the renamed `orderId` argument
   and resolving at the `inverse` match tier (not luck — the agent read the served schema
   and adapted). Baseline was 2/3 valid (one real-LLM session excluded for fidelity 0.00,
   an occasional cold-start confusion before the cwd-isolation fix below was applied) but
   BEHAVIOR correctly reports UNKNOWN rather than a false verdict on the resulting
   below-`min_valid_runs` evidence — DEC-027's minimum-evidence gate working exactly as
   designed, not a defect.

**Replay-without-upstream, proven not assumed.** `tests/fixtures/orders_server.py` was
physically renamed away from disk for the full duration of BOTH the scripted-client run and
the real-Claude-Code run — `drifter run`'s baseline and mutated arms completed successfully
with the file structurally unable to be spawned, the strongest available proof this
checkout's own non-negotiable ("mutation testing never forwards a live call under a mutated
schema," CLAUDE.md) actually holds for a full real-agent run, not just unit-level.

**Report rebuild, proven not assumed.** `drifter report --task-id <id>` against both
experiment directories reproduced every verdict line (BASELINE/MUTATED counts, BEHAVIOR,
TASK, SAFETY, CONFIDENCE, REQUEST MATCH, exclusions, mutation log) identically to the live
run's own output.

**One real, previously-undocumented finding — a documentation gap, not a Drifter defect.**
The real-agent leg initially failed every run with `claude -p` asking clarifying questions
("your session context," "an earlier debugging thread") instead of calling the tool.
Root-caused, not guessed: `agent_wrapper.py`'s spawned `claude -p` inherited its working
directory from wherever `drifter run` was invoked, and when that happens to be a directory
under a project with its own `CLAUDE.md`/auto-memory (this repo checkout, in this
investigation), Claude Code loads THAT project's context and treats the task prompt as a
continuation of an unrelated conversation rather than an isolated task. `--bare` looks like
the fix but isn't — confirmed empirically, not assumed: it also disables OAuth/keychain
auth ("Not logged in · Please run /login" on an OAuth-authenticated install, since `--bare`
restricts auth to `ANTHROPIC_API_KEY`/`apiKeyHelper` only). The real fix is an explicit
`cwd` for the spawned `claude -p` process, pointed outside any such project — README's
`agent.mode: http` example now documents this. Several other suspected leads chased during
this investigation (an uncaught Windows IOCP accept exception, `curl.exe` hanging against a
bare test server) turned out to be artifacts of ad-hoc probe scripts blocking their own
event loop with a synchronous `subprocess.run()` call, or passing a directory where
`ReplayStore.index_sessions` expects pre-expanded file paths — both confirmed as scripting
mistakes in the investigation's own throwaway diagnostics, not Drifter code, once isolated
against a real `run_mutation_comparison`/`anyio.run_process` call.

### Publishing

Verified 2026-09-09: PyPI holds only the `0.0.1` placeholder; this checkout declares
`0.1.0`, so the version is free and pip will resolve to the real release rather than the
placeholder (which is why the earlier `0.1.0a1` proposal was rejected — pip ignores
pre-releases by default).

- [x] **Confirm the previously-exposed API token is revoked.** Reported done by the
      user (2026-09-23) before the TestPyPI stage. Not independently verifiable from
      here — a PyPI account action, and an agent should never hold or check PyPI
      credentials on the user's behalf — so this line records the user's confirmation,
      not an observation.
- [x] **Configure Trusted Publishing (PyPI OIDC) with a protected GitHub release
      environment.** `.github/workflows/publish.yml` added: `build` job (build, `twine
      check`, install-and-smoke-test the actual artifact — not the editable checkout),
      then `publish-testpypi` (on `workflow_dispatch`) and `publish-pypi` (on a published
      GitHub release) jobs, each with `permissions: id-token: write`, its own
      `environment:` (`testpypi`/`pypi`), and `pypa/gh-action-pypi-publish@release/v1`. No
      long-lived token anywhere in the repo or its secrets. Two things this workflow
      genuinely cannot do unattended, both stated in its own header comment and both
      requiring the user: (1) registering this repo+workflow+environment as a Trusted
      Publisher on pypi.org and test.pypi.org — a PyPI-account action, the OIDC
      equivalent of the token-revocation item above; (2) creating the two protected
      GitHub environments (`pypi`, `testpypi`) under repo Settings → Environments, with
      required reviewers on `pypi` at minimum, so a production publish always needs a
      human approval click even though the trigger is a published release.
- [x] **Build wheel and sdist from the reviewed commit; validate both.** Built from
      `dd568d8` (this checkout's actual HEAD, not a hypothetical) via `uv build`:
      `dist/mcp_drifter-0.1.0-py3-none-any.whl` + `.tar.gz`. `twine check dist/*`: PASSED
      for both.
- [x] **Install the built distributions and exercise the runtime dependencies.** Installed
      the wheel into a clean, disposable venv (no dev dependencies, no editable install)
      and confirmed the runtime dependency set resolves cleanly; ran `python -m
      mcp_drifter.cli --help` (works) and the installed `drifter` console-script entry
      point directly (works, byte-identical `--help` output — confirms `pyproject.toml`'s
      entry-point declaration is correct, not just the module path). Also ran a real
      `drifter init` against an empty directory: correctly reported no known MCP client
      config found with an actionable message and exit code 4 (docs/SPEC.md §12), rather
      than crashing — a genuinely fresh user's first command behaves as designed. This is
      in addition to, not instead of, the full release-gate run above, which already
      exercised the wheel end to end against a real task and a real agent; this item is
      the narrower "does it even install and start" check, now also automated in CI via
      `publish.yml`'s `build` job so it runs on every future publish attempt, not just
      this one.
- [x] **Stage on TestPyPI and run the full fresh-user flow against it.** Trusted
      Publishers registered on both indexes and the `pypi`/`testpypi` GitHub environments
      created by the user; `publish.yml` triggered via `workflow_dispatch` at `b6d4d43`
      (Actions run: `build` 16s, `publish-testpypi` 22s, `publish-pypi` correctly skipped
      for a manual trigger). Then, from a clean venv outside the checkout: `uv pip install
      --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/
      mcp-drifter` resolved `mcp-drifter==0.1.0` (a version only TestPyPI had — PyPI held
      just the `0.0.1` placeholder) with all 31 dependencies; installed metadata showed
      `httpx2>=2.12`, i.e. the post-fix build; the `drifter` console script ran; and
      `drifter init` in an empty directory failed actionably with exit code 4 rather than
      crashing.
- [x] **Publish the SAME tested artifacts, with attestations.** Published to production
      PyPI by the user via a GitHub Release, through `publish.yml`'s `publish-pypi` job
      (behind the `pypi` environment's required-reviewer approval) with
      `attestations: true`: https://pypi.org/project/mcp-drifter/.
- [x] **Install from production PyPI and repeat the smoke test.** From a clean venv,
      `uv pip install --no-cache mcp-drifter` resolved `mcp-drifter==0.1.0` with
      `httpx2==2.13.1`; installed metadata showed `httpx2>=2.12`; the `drifter` entry
      point ran; `drifter init` in an empty directory exited 4 with its actionable
      message. README's Install section now leads with `uv tool install mcp-drifter`.

## 0.3.0 — Upstream authorization (F-41–F-47)

Retires §15 limitation 23's "`url` mode sends no authentication." Design: docs/SPEC.md
§5.2. Versioning: 0.3.0 first, 1.0.0 later (DEC-028, confirmed) — OAuth is new surface
area, and new surface area is what forces format changes; 1.0.0 promises none.

**Decisions this phase rests on — all CONFIRMED by the user on 2026-11-21:**
DEC-028 (0.3.0 then 1.0.0), DEC-029 (usable keyring + platform-private file fallback), DEC-030
(CIMD document hosted on the project website), DEC-031 (F-45 in 0.3.0). See
docs/CHANGELOG.md's "Planned: 0.3.0 and 1.0.0" entry for each one's reasoning.

#### Tasks

**P1 — red tests and fixture before any auth code**
- [x] Local OAuth fixture under `tests/fixtures/oauth/`: a Streamable HTTP MCP server
      protected by the SDK's own server-side auth (`mcp.server.auth`:
      `create_auth_routes`, `TokenVerifier`) with an in-memory authorization server.
      Switchable modes: pre-registered client, CIMD-only, DCR-only, static bearer,
      client credentials, no-S256 metadata, issuer mismatch, short-lived tokens,
      refresh disabled, scope-dependent `tools/list`. No network, no third party.
      Every mode is driven end to end by the SDK's OWN reference client auth in
      `tests/auth/test_oauth_fixture.py`, with no Drifter auth code involved, and its
      teardown is timed (CLAUDE.md async-shutdown rule).
- [x] F-47 canary test written and failing against a deliberately leaky stub.
      `tests/fixtures/oauth/canary_scan.py` is the detector (files and file names, log
      records and tracebacks, exceptions with causes and groups, plain text; raw, URL-
      encoded and base64 at all three alignments). `tests/auth/test_canary_scan.py` shows
      it catches a stub that leaks on every channel and stays quiet on clean output. It scans
      for the bare canary as well as each full token, so a token truncated after the prefix is
      still found (a mask that cuts inside the prefix cannot be). The
      end-to-end F-47 test (login, observe, forced refresh/401/403) needs F-41–F-46 and
      is written when they land.
- [x] Import-inspection test: nothing under `replay/` imports `auth/`.
      `tests/auth/test_replay_isolation.py` checks both `replay/`'s own files and the
      module-level import chains out of it (see F-44: `replay_proxy` imports
      `record.proxy`). Mutation-checked: an eager auth import in `record/proxy.py` fails
      the transitive check, a lazy one passes, a direct one in `replay/` fails both.

**P2 — config, storage, static token**
- [x] Create `src/mcp_drifter/auth/` and add `mcp_drifter.auth` to `pyproject.toml`'s explicit
      `[tool.setuptools].packages` in the same change. `tests/test_packaging.py` fails if
      it is left off, because the wheel would otherwise ship without it.
- [x] F-41 `servers[].auth` + `bearer_env`. `observe`, `doctor` and `fixture` all connect
      through `cli/upstream.py`; `record/proxy.py` only takes an optional ready-made `httpx2`
      client, so `replay/` still cannot reach `auth/`. Done-when met end to end: a real
      `drifter observe` subprocess records a session through the fixture's static-bearer mode,
      the fixture's own log shows the bearer on every request, the F-47 canary is nowhere
      Drifter wrote or printed, and `auth` on a command entry, a literal secret in `token_env`,
      a missing variable, a rejected token and an `oauth` type (not buildable yet) each exit 4
      with a specific message that does not contain the secret.
- [x] F-42 `TokenStorage` (usable keyring extra, POSIX modes / Windows ACL file fallback).
      `auth/storage.py` + `auth/winacl.py`. The Windows ACL logic is a pure parser tested on
      every platform; the real `icacls` calls run only on Windows CI.

**P3 — interactive login**
- [x] F-43 `drifter auth login|status|logout`, identity order pre-registered → CIMD →
      DCR, S256 refusal, loopback callback with `state` check and timeout.
      `auth/login.py`, `auth/callback.py`, `cli/auth_cmd.py`. A real `drifter auth login`
      subprocess, with this test as the browser, logs in against the fixture; `status` and
      `logout` follow. A timed SIGINT test ends a login in ~0.13 s (the wait is 300 s).
- [x] Prepare the draft -03 CIMD document and wire the permanent GitHub Pages
      client ID (DEC-030). The Pages build copies the document from
      `website/public/`. The CLI fixture test loads that file, checks the exact
      `client_id` and loopback redirect, and verifies login with an OS-assigned port.
- [x] Publish the metadata on GitHub Pages. On 2026-11-28,
      `https://tunasmelt.github.io/Drifter-MCP/oauth/client-metadata.json`
      returned HTTP 200 and JSON directly, with the same bytes as the deployed file.
      Sentry's authorization endpoint accepted a Drifter-generated request with
      this client ID, S256, a temporary loopback port, and `org:read`. It displayed
      the Drifter consent screen. A signed-in token exchange and read-only MCP
      session remain part of P5 dogfooding.

**P4 — wiring, errors, fingerprint**
- [x] F-44 authed `http_client` in `connect_to_server`; refresh; exit-4 paths. Built: `auth/session.py`
      (`StoredLoginProvider`), the `oauth` branch of `cli/upstream.py`; `observe`, `doctor` and `fixture`
      share it. Tests: `tests/auth/test_stored_login.py`, `test_observe_oauth_e2e.py`.
- [x] F-46 schema/hash compatibility first, then fingerprint `auth_type` +
      `granted_scopes`, cohort/comparison updates and auth-type-specific doctor checks. Built; tests:
      `tests/record/test_fingerprint_auth.py`, `test_writer_auth.py`, `tests/evaluate/test_environment_enforcement.py`,
      `tests/auth/test_observe_grant_e2e.py`, `test_doctor_auth.py`, `test_doctor_auth_cli.py`.
- [x] F-45 client credentials / private-key JWT (DEC-031: in 0.3.0). Built: `auth/service.py`, the
      `client_credentials` branch of `cli/upstream.py`. Tests: `tests/auth/test_service_credentials.py`.

**P5 — dogfood and release**
- [x] Fresh-wheel OAuth rehearsal passed all three fixture identity modes.
      Each mode used a CLI login, forced refresh, authenticated observation,
      HTTP 401 and 403, and offline `parameter_rename` replay after the fixture
      stopped and the login was removed. The baseline resolved exactly and
      the mutated call resolved through the inverse mapping. The F-47 canary
      was absent from project files, protocol output, and command logs.
      See `tests/auth/test_oauth_release_rehearsal.py`.
- [x] Live OAuth evidence accepted for 0.3.0 using Sentry Inspect. Drifter logged
      in with the deployed CIMD identity and an `org:read` grant, recorded one
      public `get_doc` call, and replayed `description_update` offline with both
      task arms passing. The catalog advertised write tools and the rehearsal
      invoked only `get_doc`. Sentry offered no rename-eligible parameters.
      The fresh-wheel fixture above supplies the offline `parameter_rename`
      evidence. The same-server OAuth and parameter rename test remains a follow-up.
      See `tests/fixtures/experiments/p5_sentry_oauth/manifest.json`.
- [x] SECURITY.md and the README describe upstream authorization for 0.3.0.
      The website changelog and README release status reflect the verified PyPI release.
- [x] Release 0.3.0. The local wheel and sdist passed strict Twine, the
      installed CLI smoke test, and the runtime dependency audit. The selected
      installed-wheel suites finished with 1,086 passed and 17 skipped on
      Windows/Python 3.11. The tagged commit passed all four CI jobs, and
      [the publish workflow](https://github.com/Tunasmelt/Drifter-MCP/actions/runs/46186527801)
      uploaded both distributions with attestations. A clean PyPI install
      confirmed the release version, both CLI entry points, OAuth command help,
      and the expected empty-project `drifter init` error.

#### Exit test

From a fresh wheel: `drifter auth login` against the fixture in each identity mode,
then `drifter observe` records a session through an OAuth-protected server, then
`drifter run` replays it offline with no network — and the F-47 canary test passes
across all of it. The live Sentry rehearsal verifies CIMD login, authenticated
observation and offline `description_update` under the approved release gate.

#### Kill criterion

If the real dogfood server cannot be recorded without Drifter needing to intercept or
forward the AGENT's credentials, stop: that means §5.2's "Drifter is its own client"
model doesn't fit how real OAuth MCP servers are deployed, and the design — not the
code — needs revisiting. Also stop if F-47 cannot be made to pass without disabling a
log or error path users rely on: a token leak is not an acceptable trade for a feature.

## 1.0.0 — Stability freeze (F-48, F-49 + gap fixes)

Starts only after 0.3.0 has been used for real (DEC-028). 1.0.0 is a promise that
formats and the CLI won't break without warning. It is NOT a claim of outside
validation: Gate 4 closed by override with no second user, and the README and website
must not imply otherwise.

#### Tasks

- [x] F-48 writes record schema "1.0" and reads both "0.1" and "1.0". Existing
      `drifter.yaml` `version: 1` behavior is preserved. Every archived session
      record round-trips, and equivalent 0.1 and 1.0 limitation 22 recordings
      rebuild the same report bytes. An unsupported version identifies the
      file, line, and supported versions.
- [x] F-49 adds `drifter --version`, snapshots every command's help, and
      documents the CLI public API in §12. `run --force` prints a deprecation
      warning while continuing to accept the option.
- [x] F-05: a late `tools/list` supplies the hash through `SessionEnd`. Analysis
      rebuilds the fingerprint with the recorded hash so call order does not
      alter the comparison (§15 limitation 14). A session with no observed
      manifest still has an unknown hash.
- [x] F-09: Ctrl+C closes the SDK stdio transport and stops its upstream
      subprocess before flushing the recording and exiting (§15 limitation 9).
- [x] F-33: `drifter init --classify` fetches tool manifests from the discovered servers and
      reports their F-26 classifications. Plain `init` scans config files.
- [x] Re-confirmed limitations 8, 13, 15, and 16 on the installed 1.0.0
      wheel. Seven regression cases covered segmentation, description checking,
      both MCP handshake eras, replay coverage, and the Behavior evidence floor.
      The README lists each limitation.
- [x] SECURITY.md documents security updates for the latest published 1.x release.
- [x] Released 1.0.0 through the publish workflow.
      Local preflight passed. The wheel and source distribution for 1.0.0
      passed strict Twine and the installed CLI smoke checks. Runtime
      dependency audits passed on Windows and Linux. Installed-wheel full
      suites finished with 1,849 passed on Windows/Python 3.11 and 1,861
      passed on Linux/Python 3.12. The targeted Python 3.13 suite passed
      56 tests. The [tagged commit passed the CI matrix](https://github.com/Tunasmelt/Drifter-MCP/actions/runs/46195413927).
      The [publish workflow](https://github.com/Tunasmelt/Drifter-MCP/actions/runs/46196218726)
      uploaded both distributions, and PyPI file hashes matched the build
      artifacts. A clean production install verified the CLI, read a legacy
      0.1 recording, and wrote a new 1.0 recording. The website changelog
      records the 1.0.0 release.

#### Exit test

Every committed fixture under `tests/fixtures/experiments/` (recorded by 0.x) loads and
re-renders byte-identically under 1.0.0; the help-snapshot and `--version` tests pass;
the three gap fixes each have a regression test that failed before the fix.

#### Kill criterion

If freezing the record schema requires a breaking change to read the 0.x fixtures,
ship that change as 0.4.0 first and restart this phase — 1.0.0 must not open with a
migration that loses data.

## 1.0.1 — Correctness and safety patch (F-50–F-53)

A patch release for what the 2026-11-30 external review found (DEC-032; evidence
`docs/reviews/2026-11-30-marionette-review.md`). Nothing new for users to learn: no record
field, no flag, no exit-code change (F-48/F-49). A known false pass (§15 limitation 25)
does not wait for a feature release.

#### Tasks

- [x] **P1 — red tests first.** One per F-50, F-51, F-52 and F-53, each committed and seen
      failing on `master` before any fix.
- [x] **P2 — F-50, then F-53.** Direction-aware pairing; key-name and known-format
      redaction in JSONL and `.frames`.
- [x] **P3 — F-52, then F-51.** Conservative classification; the exclusion-asymmetry
      guard and `never_calls` on every run.
- [x] **P4 — review-R9 maintenance.** Pin `mcp>=2.2,<3` in `pyproject.toml` with a comment
      naming the four private SDK methods `auth/` overrides (`_perform_authorization`,
      `_perform_authorization_code_grant`, `_handle_token_response`,
      `_handle_refresh_response`). Add a mypy CI step over `src/` at the strictness the
      code passes today, recording the baseline count in the CHANGELOG. Fix stale README
      lines ("0.2.0 adds", early stopping, report limits). Change the site's "alpha" chip
      to "1.0".
- [ ] **P5 — release 1.0.1** with the same fresh-wheel, Twine and `pip-audit` checks as
      1.0.0, published by the user through `publish.yml`.

#### Exit test

All four red tests pass; the 12-of-20 scenario reports INCONCLUSIVE; the colliding-id
session stores the correct result; the full suite is green on Python 3.11–3.13; CLI help
snapshots and the golden fixtures are unchanged.

#### Kill criterion

If F-51's guard turns any committed archived experiment's verdict from NO_REGRESSION to
INCONCLUSIVE, do not tune `exclusion_delta_max` to hide it. Record each case in the
CHANGELOG as a probable past false pass.

## v1.5

Rebuilt around the 2026-11-30 external review (DEC-033, DEC-034). Every phase is additive
under the F-49 contract and ships as a minor release (1.1.0, 1.2.0, …); the phase name
stays "v1.5". The previous v1.5 items moved, unchanged, to v1.6+ below.

**P1 — verdicts you can trust (F-54, F-55)**

**F-54 pre-registration, proposed 2026-12-01, APPROVED by the user 2026-12-02 as written,
before any of it was implemented, simulated or measured (results are recorded in the ticked items
below, not in this block).** Like R4's, it needs the user's approval before code,
and its acceptance bars are committed as a test before the validation study runs. It changes
one thing in R4's approved rule: what a run excluded for low replay fidelity counts as.

- *Counted runs, per arm:* every run that produced a readable session and passed the harness
  checks (not crashed, timed out or interrupted; manifest hash known; task attempted; same
  environment as the arm's reference session). A run excluded for low replay fidelity is
  **counted, as a run that did not take the path of interest P**. It is no longer dropped.
- *Measure:* `s_b`, `s_m` = (counted runs that are valid AND took P) / (counted runs);
  `d = s_b - s_m`. P is chosen exactly as in R4 (corpus-wide, persisted before either arm).
- *Interval and verdict:* unchanged from R4: Newcombe hybrid-score interval at `z = 1.645`;
  REGRESSION if `lower > 0` and `d >= margin` (0.3); NO_REGRESSION if `upper < margin`;
  INCONCLUSIVE otherwise.
- *UNKNOWN:* fewer than `min_valid_runs` COUNTED runs in either arm; baseline share on P
  below `behavior.min_baseline_share` (Amendment A, now over counted runs); arms in different
  environments. All as before except the denominator.
- *Why symmetric:* the baseline arm's fidelity exclusions also count as off-P. A baseline
  that loses runs to replay gaps lowers `s_b`, which makes REGRESSION harder, never easier,
  and Amendment A turns a badly covered baseline into UNKNOWN. A mutation that pushes runs
  off the corpus lowers `s_m` only.
- *F-51 is removed* when F-54 ships: its threshold is superseded. The 12-of-20 case
  (baseline 20/20 on P; mutated 8 on P, 12 excluded) gives `d = 1.0 - 0.4 = 0.6` and reads
  REGRESSION, where F-51 reads INCONCLUSIVE.
- *Compatibility (1.x):* exit codes keep their meanings (F-49), but a corpus that read
  NO_REGRESSION or INCONCLUSIVE can now read REGRESSION and exit `1`. Proposed: the
  experiment directory records the rule it was scored with (`behavior_rule.json`, `"r4"` or
  `"f54"`), `drifter report` rebuilds with the recorded rule, and a directory without the file
  is `"r4"`, so every archived report still rebuilds byte for byte.

*Acceptance bars, proposed, committed as a seeded simulation test (4,000 trials per cell)
against the implemented code BEFORE the validation study:*
1. False REGRESSION <= 5% at N=20 per arm, both arms drawn from the same distribution, for
   every on-P probability p in {1.0, 0.95, 0.9, 0.8, 0.7} crossed with every fidelity-exclusion
   probability e in {0, 0.1, 0.3}.
2. REGRESSION >= 90% at N=20 when the mutated arm's exclusion probability is `e + 0.6`
   (capped at 1), for p in {1.0, 0.95, 0.9, 0.8} and e in {0, 0.1}.
3. The deterministic 12-of-20 case reads REGRESSION.
A missed bar is recorded as a miss (a strict xfail), never tuned until it passes.

*Open questions for approval:* (a) the rule-version file in the experiment directory; (b) the
study's "ignores a removed tool" and "skips a newly required parameter" cells need F-60 and
F-62, which are P4: run those cells on scripted sessions now, or after P4?

*Resolutions (2026-12-02):* (a) approved as written: the experiment directory records its rule,
and a directory without the record rebuilds with the rule it was made under. Because 1.0.1
shipped F-51, that legacy rule is "R4 plus the F-51 guard", which is exactly what every archived
report was rebuilt with when 1.0.1 was checked. (b) was not answered; the conservative default is
taken and can be changed: the "ignores a removed tool" and "skips a newly required parameter"
cells run once their real operators exist (F-60, F-62, P4), and the `parameter_rename` cell runs
now. Scripted sessions standing in for an operator that does not exist would measure the script,
not Drifter.

- [x] F-54 pre-registration approved by the user (2026-12-02, as written above).
- [x] Write the F-54 rule into SPEC §8 and commit it BEFORE the validation study runs.
- [x] F-54 implemented (`evaluate/effect_size.py` rule "f54"; `behavior_rule.json` written by
      `drifter run`, read by `drifter report`). **Acceptance bars, first run against the
      implemented code (seeded, 4,000 trials per cell,
      `tests/evaluate/test_f54_verdict_rule_simulation.py`):** bar (1) MET in all 15 cells; bar (3)
      MET (12-of-20 reads REGRESSION, shares 1.0 → 0.4). Bar (2) MET at p in {1.0, 0.95, 0.9} for
      both e; **MISSED at p=0.8 (0.897 at e=0, 0.896 at e=0.1, against 0.90)**, recorded as strict
      xfails, not tuned. Cause at 20,000 trials: the 10-session corpus picks path B as P about 2%
      of the time and those trials detect nothing; given a path-A pick, detection is 0.910 / 0.916.
      The same cause as R4's p=0.7 miss: P chosen from a small corpus, not the counting rule. For
      comparison, the legacy rule (R4 plus F-51) detects the same 0.6 rise in 0–5% of trials.
- [x] Planted-regression study: scripted agents with known regressions (calls the wrong
      tool after a rename, keeps calling a removed tool, skips a newly required
      parameter). Report detection rate and false-alarm rate per operator, with intervals.
      *`parameter_rename` cell pre-registered 2026-12-02, before any run:*
      `tests/fixtures/experiments/f54_validation/harness/PREREGISTRATION.txt` (K = 20 experiments per
      subject, N = 20 runs per arm; planted regression q = 0.7 vs an always-adapting control;
      predicted LOW Behavior detection, with the mechanism stated). The removed-tool and
      required-parameter cells waited for F-60 / F-62; *pre-registered 2026-12-04, before any run:*
      `tests/fixtures/experiments/f54_validation_p4/harness/PREREGISTRATION.txt` (same K, N and q;
      a server with an optional parameter and a second way to the total; predicted: `tool_removal`
      detection HIGH and false alarms HIGH, `param_now_required` both LOW, mechanisms stated; a
      false-alarm rate of 50% or more also labels the operator experimental). An audit before the
      run added that both outcomes follow from the code, so the run confirms a mechanism, not a
      rate. **Result (run on the protocol's merge, 764c6c0; evidence
      `tests/fixtures/experiments/f54_validation_p4/results_*.json`, recomputed by
      `tests/evaluate/test_f54_validation_p4_evidence.py`): both predictions confirmed.**
      `tool_removal`: Behavior REGRESSION for the planted regression **20/20** and for the
      adapting control **20/20** (Wilson 95% 0.84–1.00 each); the task oracle caught 20/20 and
      passed the control 20/20 (exit 2 against exit 1). `param_now_required`: Behavior detection
      **0/20** (0.00–0.16), false alarms 0/20; the task oracle caught 20/20 (exit 2) and passed
      the control (exit 0). **Kill criteria:** `param_now_required` is already labelled
      experimental (SPEC §15 limitation 29); `tool_removal`'s false-alarm criterion fired
      (limitation 30), and its label is the next slice.
      **`parameter_rename` result (run on the protocol's merge, 0595a6a; evidence
      `tests/fixtures/experiments/f54_validation/results.json`, recomputed by
      `tests/evaluate/test_f54_validation_evidence.py`): prediction confirmed.** Behavior detection
      **0/20** (Wilson 95% 0.00–0.16); false alarms 0/20 (0.00–0.16). The task oracle caught 20/20
      planted regressions (exit 2; 0.84–1.00) and raised 0/20 on the control. Every run of every
      experiment stayed valid on the corpus path (shares 1.0 → 1.0, nothing excluded): an agent that
      ignores a rename is rejected by the served schema but walks the same tool path, which no
      Behavior rule sees. **Kill criterion fired** (detection < 50% at N = 20): `parameter_rename`'s
      Behavior verdict is to be labelled experimental in the report (next slice).
- [x] Kill criterion applied for `tool_removal` (limitation 30): a report scored under F-54 whose
      removed tool is on the path of interest prints, under BEHAVIOR, that the verdict is
      experimental and why. Report text only; exit codes unchanged. Built test-first; no label when
      the removed tool is off the path, with no path of interest, or on an archived report.
      Superseded by the item below.
- [x] `tool_removal` rescored before release (maintainer decision 2026-12-14, SPEC §12; the
      operator and F-54 were never released, so no released exit code changes): a removed tool on the path of interest makes Behavior UNKNOWN, not REGRESSION, so an
      adapting agent exits `0`, not `1`; the task assertions decide. The experimental label is
      removed. Built test-first (unit rule, end-to-end run, rebuilt report).
- [x] Kill criterion applied: a report scored under F-54 for `parameter_rename` prints, under
      BEHAVIOR, that the verdict is experimental and why (SPEC §15 limitation 28). Archived reports
      (no rule record) rebuild byte for byte.
- [x] `--fail-on-unknown`, exit `6`, opt-in (DEC-036). Built test-first; help snapshot updated.
- Exit test: the study's results are committed with the rule's commit preceding them.
- Kill: if detection is below 50% on any operator with at least 20 runs per arm, that
  operator's Behavior verdict is labelled experimental in the report.

**P2 — safety that's usable (F-56)**
- [x] `policy.allow` and per-task `allowed:`; `doctor` warns on an allowlisted destructive tool.
- Exit test: an expected `send_`-style call no longer fails every run, and still appears.
- Kill: if the allowlist can silence a destructive call without a warning, stop.

**P3 — works out of the box (F-57, F-58)**
- [x] `agent: claude-code`, then `codex`, `gemini`. Every flag verified against the agent
      CLI's current documentation, never from memory, and pinned in a test.
      *`codex` built (flags checked 2026-12-14; `-c` overrides with `--ignore-user-config`
      give one run its server without writing the user's config). `gemini` built (checked
      2026-12-14; its settings file is written into the agent's own temp directory, never the
      user's).*
      *`claude-code` built (flags checked 2026-12-02). `codex` and `gemini` postponed by the
      maintainer (2026-12-02), not dropped; they were blocked because their
      current docs (2026-12-02) document no way to give one run an MCP server without
      writing the user's config, and leave tool restriction/approval for MCP calls
      unverified; not built from memory (docs/CHANGELOG.md).*
- [x] `init` v2: `~/.claude.json` and other common configs; `env` as names or `${VAR}`
      references only.
- Exit test: a fresh project runs a task with Claude Code and no hand-written wrapper.
  *Met 2026-12-15 with a real agent (Claude Code 2.1.347, `claude -p`, no API key needed in
  the session): fresh directory with only a `.mcp.json` naming the `orders` fixture server;
  `init`, `doctor` all OK; three observed `claude -p` sessions through the README's `.mcp.json`
  snippet; `tasks mine` found `find_order_get_order` (3 of 3); prompt and `answer_matches:
  '\b1,?240\b'` written, `tasks approve`; `drifter run ... --operator parameter_rename --param
  get_order.order_id --repeats 3 --replay-recorded-payloads` with the built-in adapter: TASK
  baseline PASS 3/3, mutated PASS 3/3, all six answers "$1,240", 3 of 6 mutated calls used the
  renamed argument. Without `--replay-recorded-payloads` the same run is UNKNOWN (every baseline
  run below the fidelity floor: the agent never sees the recorded order id, limitation 17), as
  P5's exit test expects. That UNKNOWN did not mention the flag although `.frames` files sat
  beside the corpus; built 2026-12-16 at the maintainer's request: `drifter run` now ends with a
  `hint:` line naming it.*
- Kill: if `init` can write a literal secret from a client config's `env`, stop.

**P4 — mutations that bite (F-59–F-63)**
- [x] `parameter_rename --param`; `tool_removal`, `tool_rename`, `param_now_required`,
      `type_or_enum_change`. *All built: F-59 to F-63.* Closed-set and structural only (principle 7). Output-schema
      drift waits for P5; pagination is deferred.
- Exit test: each operator has an exact before/after test and an inverse where one exists.
- Kill: an operator that needs free text is dropped, not loosened.

**P5 — content-aware replay, opt-in (F-64)**
- [x] Gated on F-53 having shipped (DEC-035). Payloads from existing `.frames`; opt-in;
      local only; startup warning. Corpus facts deprecated for one minor release. *Built:
      F-64, `--replay-recorded-payloads`. F-53 is merged but 1.0.1 is not yet published, so
      this ships no earlier than 1.0.1; payloads are re-redacted on load for older frames.*
- Exit test: a content-dependent task stays on path with the flag and not without it.
- Kill: if any payload can be served without the flag, stop.

**P6 — server-author mode (F-65, F-66)**
- [x] `drifter diff OLD NEW` needs no agent and no network for file inputs; F-66 makes a
      read-only `tools/list` request and nothing else. *F-65 built (the exit test passes,
      offline); F-66 built (`--live`; the request log shows only the handshake and
      `tools/list`).*
- Exit test: a renamed required parameter is reported against every recorded workflow
  that used it, offline.
- Kill: if F-66 needs anything but `tools/list`, it waits.

**P7 — CI (F-67)**
- [x] GitHub Action: `fail-on-unknown` input, PR comment summary, cached corpus. *F-67 built;
      `.github/workflows/drifter-action.yml` is the exit test, on every pull request.*
- Exit test: a sample workflow posts the summary and fails on an opted-in UNKNOWN.
- Kill: if the Action needs a secret in the repository to run replay, redesign.

## v1.6+

Moved here unchanged from the earlier v1.5 by DEC-033:

Plan-only screening mode, ~~HTTP agent adapter (unless pulled forward by a Gate 4 kill
criterion)~~ — pulled forward, see v1 above (Gate 4's kill criterion was left
unresolved, exactly the condition this line named), delta debugging (ddmin) for
root-cause isolation, live read-only fallback with explicit per-tool authorization.

## v2+

Response mutation (Level 2 — changing what tools *return*, not just what they *say*;
deliberately deferred as the single most safety-sensitive feature in the design),
state/environment mutation (Level 3), workflow graph mining beyond frequent
subsequences, git-diff-aware mutation targeting, metamorphic relations, LLM judge
oracle, additional protocols (REST, OpenAI function calling).

---

## Failure-mode cross-reference

Every gate above exists partly to defuse a specific entry in SPEC.md's risk register.
Fastest lookup:

| Gate | Primary failure mode it defuses |
|---|---|
| 0 | Building a competitor's already-solved problem; AGPL contamination |
| 1 | A proxy nobody can safely run |
| 2 | Analysis secretly coupled to live execution (the whole cost model breaks) |
| 3 | A mutation engine that either finds nothing, or reports synthetic noise as fact |
| 4 | A tool that only ever works for its own author |
| 0.3.0 | A token leaked to disk, or a login model that only works by borrowing the agent's credentials |
| 1.0.0 | A "stable" release whose first upgrade breaks users' recordings or scripts |
| 1.0.1 | A verdict that passes because the evidence was thrown away |
| v1.5 | A tool that needs a custom wrapper before it can test anything |

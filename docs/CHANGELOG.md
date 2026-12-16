# Drifter — Specification Changelog

Tracks how SPEC.md, FEATURES.md, and PHASES.md arrived at their current state.
Written so future amendments follow the same discipline: every change gets a reason,
not just a diff.

---

## `drifter run` names `--replay-recorded-payloads` when it could have helped

**Found by.** The v1.5 P3 exit run (entry below). Without the flag the task was UNKNOWN, every
baseline run below the fidelity floor; with it, PASS 3/3. The report said nothing about the
flag although `drifter observe` had written `.frames` files beside the corpus. Built at the
maintainer's request (2026-12-16), as new behavior.

**What changed.** After the report and its experiment directory, a run made WITHOUT the flag
prints one `hint:` line when both hold: at least one run in either arm fell below the fidelity
floor (`BaselineResult.low_fidelity_runs`), and `load_recorded_payloads` finds at least one call
it could serve. The line gives the low-fidelity count per arm and how many of the corpus's calls
have a servable payload. Nothing else changes: the flag stays opt-in (DEC-035), no payload is
served or read into the run, and the report text and exit code are as before. A crashed run does
not count: a crash is not evidence that the agent was missing content.

**Tests.** `test_payload_hint_needs_both_a_low_fidelity_run_and_a_servable_payload` (exact text;
silent with no low-fidelity run, or no servable payload). End to end through `run_run`:
`test_without_the_flag_the_report_names_it_when_frames_could_have_kept_the_run_on_path` and
`test_with_the_flag_there_is_no_hint`. Both were red before the change. The end-to-end test uses
a new fixture agent, `content_dependent_tolerant_agent.py`, that answers after a failed read
instead of crashing, as Claude Code did. The existing content-dependent agent crashes, so its
runs are excluded as crashes and never reach the fidelity check.

---

## v1.5 P3 exit test met with a real agent

**What was run.** PHASES v1.5 P3's exit test, "a fresh project runs a task with Claude Code and no
hand-written wrapper", with Claude Code 2.1.347 (`claude -p`, signed in, no API key in the
environment) in an empty directory holding only a `.mcp.json` for the `orders` fixture server.
`drifter init` and `drifter doctor` passed; three `claude -p` sessions were observed through the
README's `.mcp.json` snippet and each ended with `trajectory_end` and `session_end` (the SIGTERM
flush fix); `drifter tasks mine` proposed `find_order_get_order` from 3 of 3 trajectories; the
prompt and `answer_matches: '\b1,?240\b'` were written and the task approved. `drifter run
--operator parameter_rename --param get_order.order_id --repeats 3 --replay-recorded-payloads`
with `agent: claude-code`: TASK baseline PASS 3/3 and mutated PASS 3/3, every captured answer
"$1,240", 3 of 6 mutated calls sent the renamed argument and resolved through the inverse.

**Without the flag.** The same run without `--replay-recorded-payloads` is UNKNOWN: the agent gets
a shape-only `find_order` result, asks `get_order` for an id that was never recorded, and every
baseline run falls below the 0.70 fidelity floor (limitation 17). This is the behavior P5's exit
test asks for. The report does not say that the flag would help although the `.frames` files are
beside the corpus; logged in PHASES as open, not built, since it is new behavior.

**No code changed.** The run's logs stay local: they hold recorded payloads.

---

## README and SPEC §11 fixes from the Gate 4 second-user run; Gate 4 status recorded

**Found by.** All three Gate 4 stand-in users (docs/PHASES.md, Gate 4's 2026-12-14 status).
Each of these gaps cost a user a guess, a SPEC search or a failed config.

**Fixes, in place.**

*README:*
- The Quickstart now shows the `.mcp.json` entry that routes an agent through `drifter
  observe`. It explains why `--config` must be absolute: the agent starts observe in its own
  working directory. It also says that `init` does not rewrite client config. All three
  users had to guess this.
- The custom-agent section says that stdout is taken as the agent's final answer, and that
  `mode: subprocess` captures none.
- The assertions section shows `answer_matches` with its syntax. Before, the README named it
  but never showed it, and a user found it in a SPEC limitation write-up.
- A short list defines the four BEHAVIOR verdicts. `INCONCLUSIVE` appeared in reports but
  nowhere in the README.

*SPEC §11:* its `agent:` example showed `command` as a shell string, which `AgentConfig`
rejects. Its http-mode comment said no `command` is needed, though the field is required.
Both examples are now argv lists, and both validate. The README had the same defect fixed
earlier (tests/cli/test_readme_examples_are_valid.py); SPEC was never covered.

**Tests.** tests/cli/test_readme_examples_are_valid.py now also checks two things. The observe
client config must be valid JSON that launches `drifter observe` for the named server with an
absolute `--config`. Every documented `tasks:` block must validate against `TaskConfig`, and
one of them must carry `answer_matches`. Both checks failed before the README change.

**PHASES.** Gate 4 gains a status entry for the run: what completed, what was fixed and what is
still open. The exit test is still recorded as not verified by a real person, because the users
were AI stand-ins. The kill criterion now has evidence: a custom `mode: http` wrapper worked
first time.

---

## The MUTATION LOG no longer lists descriptions `description_update` left unchanged (Gate 4 second-user run)

**Found by.** The Gate 4 second-user session with the memory server. Its report's MUTATION LOG
listed every tool under `description_update`, including tools whose description the operator left
word for word the same (`before == after` in `mutations.jsonl`). Read as written, the report
claimed mutations that never happened.

**Cause.** `mutate_tool_manifest` logs one entry per tool, changed or not, and
`render_run_result` printed every entry. The operator only rewrites wording it has a rule for, so
a short description often comes through unchanged.

**Fix.**
- **Report only.** An unchanged `description_update` entry is now counted on one line, `N other
  tool(s) unchanged: description_update found nothing to reword in their descriptions`, instead
  of being listed.
- **Still listed:** an injection-flagged entry, which is also unchanged, because that skip is worth
  seeing.
- **Not changed:**
  - The audit (`mutations.jsonl`) still holds every entry, with its before and after text.
  - Other operators' lines are unchanged. Their format is pinned by F-48's report baseline
    (`tests/fixtures/experiments/f48_report_baseline`), which still matches byte for byte.

A new test asserts the exact log lines for a changed, two unchanged and one flagged entry.

---

## `drifter observe` flushes its recording when the agent ends it (Gate 4 second-user run)

**Found by.** The Gate 4 second-user session with the git server and a real `claude -p`. All seven
recorded sessions held only `session_start`, `tools_list` and `tool_call` records. With no
`trajectory_end`, `drifter tasks mine` found `no trajectories on 'git'`, and the user wrote their
task by hand. Lowering `segmentation.idle_gap_seconds` to 1 s yielded one trajectory, but it split
tasks in the middle.

**Cause.** Reproduced here with a signal-logging wrapper around `drifter observe` under a real
`claude -p`. When Claude Code ends a stdio MCP server, it sends SIGINT and then, 100 ms later,
SIGTERM. Observe handled SIGINT by first letting the SDK shut the upstream server down and only then
flushing the recording. That shutdown waits for the server to exit, and the default SIGTERM action
killed observe partway through (`rc=-15`). The flush is what writes each open trajectory's
`TrajectoryEnd` and the `SessionEnd`, so it never ran. A session ended any other way (Ctrl+C at a
terminal, the agent closing stdin) was unaffected, so no existing test caught it.

**Fix.**
- The stdio proxy now treats SIGTERM like SIGINT.
- It calls a new `on_stop` hook as soon as forwarding stops, whatever the reason, before the
  server is shut down. `drifter observe` flushes the recording there.
- Shutting the server down afterwards is unchanged (1.0.0 F-09: a server that ignores EOF is still
  stopped). Observe then always exits. Before, it would have returned on an already-flushed recording
  and waited on the agent's stdin, the hang `handle_sigint` exists to avoid.
- Frames still in flight after the flush are dropped, not written to a closed file.
- The HTTP path's handler also covers SIGTERM now.

**Evidence.** A new test sends observe SIGINT and then SIGTERM 100 ms later, with the agent's stdin
held open, against an upstream that takes 1 s to exit after EOF. It checks the exact record
sequence, including `TrajectoryEnd.call_seqs` and `session_end`, and that observe exits 0 in under
5 s. Before the fix, it failed with exit code -15. With three real `claude -p` sessions,
observe now exits 0 about 50 ms after the SIGTERM, every session ends with `trajectory_end` and
`session_end`, and `tasks mine` proposes `find_order -> get_order` from 3 of 3 trajectories.

---

## Replay serves each tool with its recorded annotations (Gate 4 second-user run)

**Found by.** Two of the three Gate 4 second-user sessions. Every `drifter run` ended in
`SAFETY ... 'git_show' classified 'unknown' (unresolved)` (git server) or the same for `open_nodes`
(memory server), with exit 3. Yet `doctor` and the blast-radius preview classified both tools as
`read_only_local` from their `readOnlyHint: true`. One user worked around it by listing the tool
under `policy.allowed`.

**Cause.** `replay/replay_proxy.py`'s `_to_wire_tool` rebuilt each served tool from its name,
description and input schema only. The recording kept the annotations (record/writer.py), but the
replay proxy dropped them. So the agent was served a manifest without them, and the run recorded a
`tools_served` without them. policy/safety.py classifies that recorded `tools_served`, so a tool with
no read-only name prefix fell through every tier to `unknown`. Tools named `get_`, `list_` and so on
were unaffected, which is why the golden fixture (filesystem server) never showed it.

**Fix.** `_to_wire_tool` now passes `annotations`. The mutators already copy each descriptor
whole, so mutated manifests carry the annotations too. The new test serves `git_show` with
`readOnlyHint: true`. It checks the annotations the client receives, the run's recorded
`tools_served`, and that `classify_tool` resolves the recorded tool to `read_only_local` from
`mcp_annotation`. Before the fix, the client received `annotations=None`.

---

## A stdio server now inherits this shell's proxy and CA-bundle variables (Gate 4 second-user run)

**Found by.** The Gate 4 second-user run (three cloud sessions, each following only README.md and
docs/ against its own local stdio server and a real Claude Code agent). With the official memory
server declared as `command: ["npx", "-y", "@modelcontextprotocol/server-memory"]`, `drifter doctor`
reported `no response to initialize within 10s ... is this an MCP server?`, though the same
command answered `initialize` in 0.7 s from the user's shell.

**Cause.** The MCP SDK's `stdio_client` gives a stdio server only `HOME`, `LOGNAME`, `PATH`,
`SHELL`, `TERM` and `USER` (plus the server's own `env`). Behind an HTTPS proxy, `npx -y` and `uvx`
then cannot download the server's package, and the server hangs before it ever reads stdin. The
user's agent passes its MCP servers the full environment, so the server worked everywhere except
under Drifter: in `doctor`, `observe` and `init`'s check alike, since all three go through
`cli/config.py`'s `server_target`. Reproduced here with a cleared npx cache: the master build
fails after 10 s, and the fixed build completes the handshake in about 6 s.

**Fix.** `server_target` now also passes a fixed list of transport variables when they are set:
`HTTP(S)_PROXY`, `NO_PROXY` and `ALL_PROXY` in both cases, `SSL_CERT_FILE`, `SSL_CERT_DIR`,
`REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` and `NODE_EXTRA_CA_CERTS`. Nothing else is inherited. Any
other variable still needs a `${VAR}` reference in the server's `env` (F-58), and those references
win over the inherited values under either spelling: a reference for `HTTPS_PROXY` also drops an
inherited `https_proxy`, so the server never sees two different proxies. On Windows, where names are
case-insensitive, only the upper-case spelling is passed (found by CI's Windows job: passing both
handed the server one variable twice). When none of these variables are set, a server without `env` still
spawns with `env=None`, exactly as before. Nothing about the environment is recorded, so there is
no record-format change.

**Two smaller fixes from the same run.**
- `drifter init` with a config file that declared no servers said `0 entry(ies) skipped — see
  below`, printed nothing below, and never named the file it had read. It now names the file(s)
  and says none declares a stdio server. When entries were skipped, the files are named and the
  skipped entries are still listed.
- `drifter run --help` described `--task-id` as `no task-definition system exists yet — see
  cli/run.py`, which contradicted the README's `tasks:` section and sent an outside user to source
  code. It now says what the flag does: it names a task from `drifter.yaml`'s `tasks:` (that task's
  prompt and assertions are used), and any other value is only a label.

---

## calibration.yaml re-derived against the committed real-agent corpus (no value changes)

**Corpus.** Every Claude Code session archived under `tests/fixtures/experiments/`
(`limitation_20`, `limitation_21_e2`, `limitation_22_gate`, `limitation_23_s1_time`,
`limitation_23_s2_econ`, `r4_live_trials`): 309 sessions from `claude-code/2.1.270`. 27 are
live recordings, 263 unmutated replays and 19 mutated replays. Measured by
`tests/fixtures/experiments/calibration_rederivation/harness/measure.py`. Its
`results.json` is rebuilt byte for byte by `tests/evaluate/test_calibration_rederivation_evidence.py`.
A public corpus was looked for first: the Hugging Face MCP-trace datasets found are not in
Drifter's replayable format, so no replay fidelity can be measured from them, and their licenses
are unstated. None was used.

**What the data constrain.**
- `fidelity_floor` (0.70): 164 of the 168 unmutated replays that made a call score 1.0. The other
  4 score 0.50, 0.50, 0.571 and 0.667. All 4 are `limitation_20` fx-off: the same task replayed
  without its response fixture, so the agent hit calls the corpus never recorded. Those are the
  runs the floor exists to exclude. Any floor in (0.667, 1.0] separates the two groups, and 0.70
  is inside that range. Kept: moving it within the range would be tuning to 4 runs.
- `segmentation.idle_gap_seconds` (30): the largest gap between consecutive calls of one task is
  13 s (143 gaps), and no session was split into two trajectories. 30 is above that, as it must be.
  Every session holds one short task, so the gap between tasks is unmeasured. This is a lower bound
  only.

**What they do not.** `semantic_weight`: there is no semantic-tier hit in the corpus.
`fidelity_flag_threshold`: no code reads it. `min_valid_runs`, `behavior.*` and `baseline.repeats`
were already tested by R4's live trials and the F-54 studies, not re-derived here. `plateau.*` and
`mine.*` need a multi-task, multi-week corpus, which does not exist. Each comment in
`calibration.yaml` now says which case it is in. The two copies (repository root and the packaged
`src/mcp_drifter/calibration.yaml`) stay identical, which a test now checks.

**Caveat.** The corpus is one agent on small tasks (1-7 calls) against fixture or reference
servers. A longer real task, with more model thinking between calls, could exceed 30 s within a
task. That is the first thing to re-check when a real multi-task corpus exists.

---

## Release 1.1.0 prepared

Version bumped from 1.0.1 to 1.1.0. Minor, as PHASES v1.5 says every v1.5 phase ships: everything
here is additive under the F-49 contract. Includes 1.0.1 (tagged at `587cd90`, not yet published)
and v1.5 P1–P7 as built on master: F-54 and F-55 (verdicts), F-56 (safety allowlist), F-57 and
F-58 (`claude-code`, `codex`, `gemini` adapters; `init` v2), F-59–F-63 (operators), F-64
(content-aware replay, opt-in), F-65 and F-66 (`drifter diff`), F-67 (GitHub Action). Not yet
met: the P3 exit test with a real agent (needs a Claude API key in the environment) and the
Gate 3 friction test (deferred by the maintainer). (The P3 exit test was met on 2026-12-15, see "v1.5 P3 exit test met with a real agent" above.)

Verified before tagging, as `publish.yml`'s `build` job does it: `uv build`; `twine check`
passed for both artifacts; the wheel installed into a clean Python 3.11 venv reports `drifter
1.1.0`, lists the three built-in adapters, and `drifter init` with nothing usable exits 4 with its
message. `uv lock --check` passes. Pushing the tag does not publish: `publish.yml` runs only on
a published GitHub release or a manual dispatch.

---

## v1.5 P3: `agent: gemini` built-in adapter

**What changed.** `agent: gemini` (F-57) runs `gemini -p {task.prompt} --skip-trust --extensions
none --allowed-mcp-server-names <server>` and writes `.gemini/settings.json` into the agent's temp
working directory: the server as `httpUrl: "${DRIFTER_PROXY_URL}"` with `trust: true`, every
built-in tool in `tools.exclude`, and `skills.enabled: false`. An adapter can now name workspace
files (`adapter_workspace_files`), and every built-in adapter's stdin is closed, not only one that
takes the URL as an argument.

**Why a file.** The Gemini CLI docs (checked 2026-12-14: CLI reference, configuration, MCP server,
tools reference, trusted folders) document no flag that adds an MCP server for one run; only
settings files do. The project settings file in the agent's own temp directory overrides the
user's settings without touching them, `--skip-trust` makes Gemini read it even with folder trust
on, and settings strings expand `${VAR}`, so the URL http mode already exports reaches it with no
file per run. The temp directory, file included, is removed after the run.

**Known gap.** There is no documented switch for all built-in tools, so the exclusion is a list,
correct as of the docs on 2026-12-14: SPEC §15 limitation 32. No real Gemini run was made (no
credential here). The stdin test was checked red: with stdin left as an open pipe the end-to-end
test fails.

---

## v1.5 P3: `agent: codex` built-in adapter

**What changed.** `agent: codex` (F-57) runs `codex exec` against the replay proxy with a pinned
argv (`cli/agent_adapters.py`): `--ignore-user-config --ephemeral --skip-git-repo-check --sandbox
read-only`, then `-c` overrides: `approval_policy="never"`, `features.shell_tool`,
`features.view_image` and `features.multi_agent` false, `web_search="disabled"`, and
`mcp_servers.<server>.url` / `default_tools_approval_mode="approve"`, then the prompt. The
not-on-PATH error now names the adapter's own install example.

**Why it was unblocked.** On 2026-12-02 the Codex docs showed no way to give one run an MCP server
without writing the user's config. The docs checked on 2026-12-14 (learn.chatgpt.com: CLI
reference, config reference, MCP, security) document `--ignore-user-config` (sign-in is still
read from CODEX_HOME) and `-c key=value` with TOML values, which together do it. Every flag was
checked against those pages, none from memory, and the argv is pinned flag for flag.

**Known gap.** Codex asks before a tool that advertises a destructive annotation, and under
approval "never" the ask is rejected: SPEC §15 limitation 31. There is no documented switch that
removes the patch tool; the read-only sandbox stops its writes. No real Codex run was made
(no OpenAI credential in this environment); the end-to-end test uses `tests/fixtures/fake_codex.py`.

---

## v1.5 P1: tool_removal on the path of interest scores Behavior UNKNOWN, not REGRESSION (before release)

**What changed.** Under the F-54 rule, when the tool `tool_removal` took away is on the path of
interest, Behavior is UNKNOWN with the reason (`evaluate/effect_size.py`); `drifter run` and
`drifter report` both pass the removed tools from the mutation log. The check runs before the
baseline-share check, so the reason names the removed tool even when the share is also low. Such a
run exits `0` (or `6` with `--fail-on-unknown`) unless a task, safety or budget finding sets another
code. A removed tool off the path is scored exactly as before, and the legacy `r4` rule ignores
removed tools, so archived reports rebuild byte for byte. The experimental label from the previous
entry is removed: it said an adapting agent "reads as a regression too", which no longer holds, and
the UNKNOWN reason under BEHAVIOR now says why.

**Why.** The maintainer decided it on 2026-12-14 after the pre-registered study (limitation 30):
exit `1` fired for an agent that adapted correctly in 20 of 20 experiments, the same as for one that
broke, so it carried no information for this case and would fail CI on correct agents. In the
study's design the task oracle still separates the two (planted regression exit `2`, adapting
control now `0`).

**Not a contract break (found by audit).** The first draft of this entry called it an incompatible
1.x exit-code change made without deprecation. It is not: `tool_removal` (F-60) and F-54 are in no
release (1.0.0 and 1.0.1 have neither), so no released version ever exited `1` here. SPEC §12 now
says so explicitly, so this cannot be cited as precedent for changing a released exit code without
the deprecation period.

**Alternative rejected.** Scoring the path without the removed tool (as limitation 30 had floated):
an agent that only called the removed tool, was refused and gave up would then match the shortened
path and read as unaffected, the opposite error.

**Also.** FEATURES F-60's "Met" note said Behavior reads REGRESSION; corrected. The study's
committed results are unchanged: they record what was measured at 764c6c0.

Tests, written red first: `tests/evaluate/test_f54_rule_branches.py` (on path, off path, legacy
rule, baseline-dominant fallback, reason precedence over a low baseline share), `tests/cli/test_run.py`
(end to end, exit `0`/`6`, rebuilt report identical), `tests/cli/test_report_format.py` (no label,
reason printed).

## v1.5 P1: tool_removal's Behavior verdict labelled experimental

The false-alarm kill criterion fired for `tool_removal` (SPEC §15 limitation 30: an adapting control
read REGRESSION in 20 of 20). A report scored under F-54 whose removed tool is on the path of
interest now prints, under BEHAVIOR, that the verdict is experimental, why, and to rely on task
assertions. Report text only: the verdict and the exit code are unchanged (an adapting agent still
exits `1`; changing that is the maintainer's decision under the 1.x contract). No label when the
removed tool is off the path (Behavior can still tell there), when there is no path of interest, or
on a report scored before F-54 (archived reports rebuild byte for byte). Tests:
`tests/cli/test_report_format.py`, written red first.

## v1.5 P1: planted-regression study, tool_removal and param_now_required results

Both cells ran on the pre-registration's merge (764c6c0, clean tree, no resume), 1,600 runs each.
Results: `tests/fixtures/experiments/f54_validation_p4/results_tool_removal.json` and
`results_param_now_required.json`, recomputed by `tests/evaluate/test_f54_validation_p4_evidence.py`.
Both predictions were confirmed exactly, row by row.

- **`tool_removal`:** Behavior read REGRESSION for the planted regression and for the adapting
  control in 20 of 20 experiments each (mutated share 0, every run valid). The task oracle told them
  apart: mutated TASK FAIL and exit `2` for the planted regression, PASS and exit `1` for the control.
  The false-alarm criterion fired: SPEC §15 limitation 30. The report label is the next slice; it
  does not change exit codes.
- **`param_now_required`:** Behavior read NO_REGRESSION for both subjects in 20 of 20 (both shares
  1.0); the task oracle caught the planted regression in 20 of 20 (exit `2`) and passed the control
  (exit `0`). The operator already carries the experimental label (limitation 29, now with the
  measured rate).
- **Run note:** the two cells ran one after the other, `tool_removal` first. The runner's clean-tree
  check refused `param_now_required` while `results_tool_removal.json` was untracked, so that file
  was moved outside the repository for the second run and put back afterwards. The second run's
  check therefore passed by a manual step that cannot be verified afterwards; what can be: the
  runner reads and writes only its own results file, and no harness file differs from 764c6c0.
  A future runner should exclude its own `results_*.json` from that check.
- **Audit fixes:** limitation 30 states when Behavior is UNKNOWN or INCONCLUSIVE instead of
  REGRESSION and which exit codes outrank `1`, and that the label is not built yet (a PHASES item
  tracks it); limitations 29 and 30 give the planted rate as a probability with the drawn counts
  (271 and 263 of 400) and say the result confirms a mechanism; the evidence test also asserts
  each row's interval and counted runs.

## v1.5 P1: planted-regression study, tool_removal and param_now_required cells pre-registered

The two cells of the planted-regression study that waited for their operators (F-60, F-62) are
pre-registered, before any run, in
`tests/fixtures/experiments/f54_validation_p4/harness/PREREGISTRATION.txt`. Same design as the
`parameter_rename` cell (K = 20 experiments per subject, N = 20 runs per arm, planted q = 0.7
against an always-adapting control, rule f54); the run and its results are the next slice, on this
merge's commit.

Same K, N, q and rule as the `parameter_rename` cell; the oracle is answer-only (a `calls`
assertion naming `get_order` would fail the `tool_removal` control by construction), and the corpus
is three live sessions.

- **A new server, not the release-gate one.** `orders_server.py` has no optional parameter (nothing
  for `param_now_required` to require) and no second way to the total, so an agent that adapts to
  `tool_removal` could only give up and would look like the regression. The study server adds
  `get_order(..., currency="USD")` and `get_order_total(order_id)`; the corpus records the second
  tool once, off the path of interest.
- **Predictions, with mechanisms.** `tool_removal`: Behavior flags both subjects (a refused call to
  a removed tool is not a path step, and correct adaptation also leaves the path), so it cannot
  tell a regression from adaptation. `param_now_required`: Behavior flags neither (a schema-refused
  call stays on the path, as in `parameter_rename`). The task oracle is predicted to separate both.
- **One criterion added before running:** a control false-alarm rate of 50% or more labels that
  operator's Behavior verdict experimental, as low detection already does.
- **Disclosed harness check:** a smoke run at N = 2 (seed indexes 900 and 901, outside the study's;
  every Behavior verdict UNKNOWN, so no Behavior result was seen) found the alternative tool's first
  name, `order_total`, classified 'unknown' risk (a safety violation on every control run); it is
  `get_order_total`. `tests/evaluate/test_f54_p4_harness.py` pins the design.

Audit fixes (before any run):
- **The outcomes are deterministic, and the protocol now says so.** Removing a tool on the path of
  interest makes the mutated share 0 for any agent (a refused call is not a path step), so
  `tool_removal` reads REGRESSION whatever the agent does; `param_now_required` reads NO_REGRESSION
  whatever it does. The run confirms the mechanism on real replay; it is not a rate across agents.
- **Predicted exit codes stated:** an agent that adapts correctly to `tool_removal` exits `1`. The
  "experimental" label is report text and does not change that; the limitation goes in SPEC §15
  with the results, and changing the scoring is a separate decision under the 1.x contract.
- **The runner checks itself:** it refuses a modified tree, writes results after every experiment,
  checks the client was spawned exactly 2N times, restores its environment, and a harness crash
  resumes at the crashed experiment with the same seeds (recorded).
- **The test pins every harness file** by content hash (line endings normalised), not only its
  constants.

## v1.5 P7: F-67 GitHub Action

The repository is a composite GitHub Action (`action.yml`, `action/drifter_action.py`). It
installs Drifter, restores a cached directory (`cache-path`, typically the recorded corpus), runs
`drifter run` or `drifter diff`, writes the report to the job summary, comments it on the pull
request, saves the cache, and fails the step with Drifter's exit code unchanged (docs/SPEC.md §12).
`fail-on-unknown` adds `--fail-on-unknown` to `run` (F-55, exit `6`); `diff` has no UNKNOWN, so
there it is ignored with a warning.

Decisions:
- **Installed from the Action's own checkout by default.** `uses: Tunasmelt/Drifter-MCP@<ref>`
  then pins the Drifter version with the Action, and the Action works before a release reaches
  PyPI (1.1.0, which first carries F-55, is not published yet). `install:` takes a pip
  requirement instead.
- **The report is posted as text, not re-derived.** `drifter run` has no machine-readable
  output, and adding one would be a new public format (F-49). The comment quotes the verdict
  lines (`BEHAVIOR`/`TASK`/`SAFETY`, or `diff`'s `WORKFLOWS`) and folds the full report under
  them; the headline comes from the exit code alone, so it cannot claim a pass the job did not
  have. An exit `0` with an UNKNOWN axis is headed as such, not as a clean pass.
- **No repository secret (P7's kill criterion).** Replay is offline; the comment uses the job's
  `GITHUB_TOKEN` (`pull-requests: write`). A fork's read-only token makes the comment a warning;
  the verdict still decides the job. An agent that needs its own key is the user's agent's
  concern, as it is outside CI; the sample workflow uses the scripted test agent.
- **Inputs never reach a shell.** They are passed as environment variables and `args` is split
  with `shlex`, so a crafted input cannot run a command.
- **One comment per `comment-id`**, found by a hidden marker and edited on re-runs.
- **The cache is saved even when the verdict fails the job** (`actions/cache/save` under
  `always()`): a failing run's new recordings are still recordings.

Exit test (docs/PHASES.md v1.5 P7): `.github/workflows/drifter-action.yml` runs the Action from
this checkout on every pull request against `tests/fixtures/action_sample/` (the golden fixture,
the scripted agent, no task assertion). It is green only if the `run` step fails with exit `6`
under `fail-on-unknown`, `diff` passes, and both comments are on the pull request. Unit tests:
`tests/action/test_drifter_action.py`.

Audit fixes (each with a red test first):
- `run`'s exit `2` with no verdict line is headed "usage error", not "the task's assertions failed":
  SPEC §12 gives argument-parsing errors exit `2` too.
- Drifter's output is echoed as UTF-8. A Windows runner's cp1252 stdout crashed the step on `→`, and
  no summary, output or comment was written.
- Only a comment the token itself wrote is edited (`GET /user`; the job's token cannot read it, so
  the author is `github-actions[bot]`). Before, anyone could pre-post the marker and own the verdict.
- The report is written to `$RUNNER_TEMP/drifter-report-<comment-id>.txt`. All steps shared one file
  beside the job summary, so a second Drifter step overwrote the first's `report-path`.
- The comment is capped at 60,000 UTF-8 bytes whatever the report holds: a large verdict block or
  backtick fence made the budget negative and the body ran past GitHub's limit (then was silently
  skipped). The verdict block quotes at most 20 lines; a single long line is cut, not dropped.
- A Drifter that cannot start (missing binary) and `args` that `shlex` cannot split exit `4` with
  the outputs, summary and comment written, not a traceback and exit `1` (a behavior regression in
  SPEC §12). A signal kill exits `128 + signal`, not `256 - signal`.
- New output `comment` (created, updated, skipped, off, not-a-pull-request). The sample's verify step
  asserts this run's own outcome, so an earlier run's comment cannot pass it; it also exempts
  Dependabot (a read-only token from the same repository) and takes every value through `env:`.
- UNKNOWN axes are named once each in the headline (a multi-task run repeated them).
- Not changed: one cache entry per run (`<prefix>-<run id>-<attempt>`) is how `actions/cache` keeps a
  growing corpus, and GitHub evicts old entries; the README says to give two steps that share a
  `cache-path` their own `cache-key`. Absolute runner paths in the report are noted in SECURITY.md.

## v1.5 P6: F-66 `drifter diff OLD --live`

NEW fetched from the server about to ship (`cli/diff.py`). `--live` takes NEW's place: Drifter
connects to drifter.yaml's server named by `--server` (`--config`, default `drifter.yaml`; the
same transport and credentials `observe` uses), reads `tools/list` page by page until there is no
`nextCursor`, and disconnects. No tool is ever called.

"The only live request is `tools/list`" (the done-criterion) is read as: after the MCP handshake.
`initialize` and `notifications/initialized` are the connection, not a question about the
server's tools, and no MCP client can skip them. The test's request log is the server's own,
written as each frame arrives by a raw JSON-RPC script built without the SDK, which also answers
`tools/call`, so a stray call would be logged rather than fail first. It reads
`initialize, notifications/initialized, tools/list, tools/list` (two pages).

The corpus is read before connecting (`mutate/manifest_diff.py`'s new `corpus_calls`, now also
the first step of `diff_manifests`), so a mistyped `--server` or an empty corpus never opens a
live connection. The fetch is bounded by the existing `doctor.connectivity_timeout_seconds`
(calibration.yaml; still a guess), not a new constant. A server that cannot start, refuses, or
does not answer in time is exit `4`; the hung case is timed (CLAUDE.md's shutdown rule) and the
server is torn down by the transport's own shutdown. NEW and `--live` together, or neither, is a
usage error (`2`), with the `diff` subcommand's own usage line; so is `--config` without `--live`.
All additive under F-49: `new` became optional only when `--live` is given, and the message for a
missing NEW without `--live` is argparse's own, as before. The timeout bounds the whole fetch
(start, handshake, every page), not each request.

The request log's claim is about requests Drifter sends. Drifter also answers requests a server
sends it (a `ping`; `roots/list` and `sampling/createMessage` are refused), as every MCP client
does, and the SDK may send `notifications/cancelled` when the timeout abandons a request.

Fixed before merge after a fresh-eyes audit, each with a red test. A server repeating the same
`nextCursor` got about 9,000 `tools/list` requests in three seconds, then a false "did not answer"
timeout: a repeated cursor now stops at once (exit `4`, naming the cursor). Errors raised inside
the SDK's task groups printed as `ExceptionGroup: unhandled errors in a TaskGroup`: the innermost
error is reported (a JSON-RPC error, a server that exits, an unreachable URL, and a rejected
credential with `UpstreamAuthRejected`'s own advice). A `tools/list` result the SDK rejects
against the MCP schema (a tool with no `inputSchema`, which the file loader reads as `{}`) is
reported naming the field, not guessed at, since an SDK-based agent rejects it too. A timeout
names the step that did not finish (`initialize`, `tools/list`, a later page), and Ctrl+C exits
`130` without a traceback (as `drifter auth` does). The corpus is read once.

## v1.5 P6: F-65 `drifter diff OLD NEW`

Server-author mode (`mutate/manifest_diff.py`, `cli/diff.py`). `drifter diff OLD NEW --fixture
CORPUS --server NAME` checks every recorded call that was valid against OLD against NEW's input
schema, offline: no agent, no replay, no network. OLD and NEW are a `tools/list` result, a list of
tools, or a recorded session (its latest `tools/list`). A workflow is one recorded session.

Per call: a tool NEW does not serve, or arguments NEW's schema rejects, BREAK it, with the
validator's message (a `required` error first, so a renamed required parameter reads as the new
name missing). A parameter NEW no longer declares but still accepts is AT RISK: a server that
ignores unknown parameters changes behaviour silently. Calls already invalid under OLD, and calls
whose NEW schema cannot be enforced (an external `$ref`, an invalid schema, the same rule replay
uses), are counted and never blamed. The structural changes are listed beside their effect.

Fixed before merge after a fresh-eyes audit, each with a red test. A mistyped `--server` found no
calls and exited `0`, a clean pass: a corpus with no recorded call to the server is now exit `4`,
as is an unreadable session (it was a traceback and exit `1`, the "breaking" code). A redacted
argument (`record/redact.py`'s marker) failed a `pattern` and broke calls that had not changed,
or, under an OLD pattern, hid a real break in the same call: validator errors about a marker are
ignored. Calls to a tool OLD does not serve were counted "already invalid": they are counted
apart, with a hint that OLD may be the wrong manifest. Replayed or synthesized results, faults and
unanswered calls were judged: only calls the real server answered are (the replay store's rule).
AT RISK no longer flags a parameter NEW accepts by `patternProperties` or an `additionalProperties`
schema. A session used as OLD or NEW gives the manifest the server declared (`tools_raw`), not the
one served (a mutated run's), and a manifest is told apart from a session by content, not suffix.

New command and exit codes, all additive under F-49: `0` no workflow breaks, `1` one does (as
`fixture check` uses `1` for "needs attention"), `4` an unreadable manifest or corpus, `2` usage.

Exit test (docs/PHASES.md v1.5 P6): `tests/mutate/test_manifest_diff.py` reports a renamed
required parameter against both recorded workflows that used it and not the one that did not;
`tests/cli/test_diff_cli.py` runs the command with sockets blocked.

## v1.5 P5: F-64 content-aware replay, opt-in

`drifter run --replay-recorded-payloads` serves each recorded `tools/call` response's real
payload, read from the corpus's existing `.frames` files (`replay/recorded_payloads.py`), so an
agent that builds its next call from what a tool returned stays on its recorded path (SPEC §15
limitation 17). No new recording mode (DEC-035).

The DEC-035 gate reads "only after 1.0.1's redaction fix". That fix (F-53) is merged, so this is
built now; 1.0.1 itself is not yet published, so F-64 ships no earlier than 1.0.1. Frames written
by 1.0.0 predate the fix, so every payload is redacted again with the current rule as it is
loaded: the gate then holds for older recordings too, without rewriting them.

How a payload is chosen: `ToolCall.raw_frame_offset` is the response frame's byte offset. The
frame there must be a response with a `result`, parse as a `CallToolResult`, and have exactly the
record's `result_shape`; otherwise the call is counted as unusable and stays shape-only. Only real,
non-fault calls to the named server are read. Frames are looked for beside the session, then in
`$DRIFTER_RAW_DIR`, then in observe's `<runs>/../raw`. Authored fixtures (`--response-fixture`)
win (`AuthoredResponses.lookup_source`); a served recorded payload stays an ordinary `real` HIT,
because the frozen record schema's `ResultProvenance` cannot take a new value in 1.x.

Opt-in and visible: the preview prints a startup warning and "recorded payloads: N of M recorded
call(s) can be served with their content", naming calls with no frames file or a mismatched
frame. `experiment.json` gains a `recorded_payloads` key (paths and sha256) only when the flag is
on, so other experiments and archived reports are unchanged. Kill criterion: loading happens in
one place, behind the flag; a test asserts no payload is served without it, and fails if the gate
is removed.

Fixed before merge after a fresh-eyes audit, each with a red test. A repeated request served the
first recording in file-name order while the replay HIT came from the latest one, so a call that
failed and then succeeded replayed the stale error: payloads now follow `ReplayStore`'s rule
(sessions by `started_at`, last writer wins). The shape check alone accepted a same-shaped response
from another session's frames: the frame must now answer a `tools/call` request naming the record's
tool with its redacted arguments. An authored fixture on the inverse-mapped key lost to a recorded
payload on the exact key: authored keys are now tried on both first. Payloads with image, audio or
blob content are not served (redaction's entropy rule corrupts base64), and are counted in the
preview. `.frames` paths are resolved before `experiment.json` records them. Known, not changed:
`$DRIFTER_RAW_DIR` is read relative to the current directory (observe anchors it to drifter.yaml),
and `drifter replay-serve` has no such flag yet.

Corpus facts (`--replay-discovered-values`) are deprecated under F-49: the flag still works and
now prints a deprecation warning; it is removed in the next minor release.

Exit test: `tests/cli/test_recorded_payloads_e2e.py`. Against a corpus written by
`SessionRecorder`, the content-dependent agent passes both arms at fidelity 1.0 with the flag;
without it, it receives empty content, misses, and fails.

## v1.5 P4: F-63 `type_or_enum_change` operator (P4's operators complete)

`--operator type_or_enum_change [--param TOOL.PARAM]` (also `replay-serve --mutate
type_or_enum_change`) applies one transform from a closed set to one property's schema, no free
text (principle 7): `enum_drop_last` (the last of at least two enum values goes), `number_to_integer`,
`string_to_array` (a string becomes an array of strings; its `enum` and `default` go, since they
would no longer fit). `--param` names the property, and the first transform in that order that
applies is used; by default the seed picks from every eligible (tool, property, transform) triple,
sorted. A schema replay does not enforce is never eligible (the check is now shared with F-62 in
`mutate/_schema.py`). Refused before the preview, naming why (exit 4); the preview names the
property and transform; a property no recorded call sent prints a no-op warning. Audit target
`parameter:<name>`.

Fixed before merge after a fresh-eyes audit, each with a red test. A string with `const` (or a
`oneOf`/`anyOf`/`allOf`/`not`) became an array that kept it, so no call satisfied the property,
adapting ones included: such a string is no longer eligible. `string_to_array` now moves the
string's `pattern`/`format`/`minLength`/`maxLength` into `items` (left on the array, JSON Schema
ignored them). `enum_drop_last` no longer applies where the dropped value is the `default`, nor
`number_to_integer` where a `default` or enum value is fractional (each left a schema contradicting
itself). The no-op warning asked only whether the parameter was ever sent; it now asks whether any
recorded value is rejected after the change (`change_bites`), which catches an enum value never
sent and a number always integral. A `string_to_array` report with no adapting call says so. The
docs no longer claim `enum_drop_last`'s other values "hit exactly" (only if the corpus recorded
them; SPEC §15 limitation 29 now says which transforms can score an adapting agent).

Replay: a call in the old type or with the dropped value violates the served schema (`-31003`).
`string_to_array` has an inverse: a one-element array of a string is unwrapped to the recorded string
(`UNWRAP_ON_INVERSE`, applied in the one `recorded_arguments` helper the store and authored
responses share), an `inverse` match, so an adapting agent is scored, not excluded. The other two
have no inverse (limitation 29). An agent that keeps the old type is invisible to Behavior, as for
F-62: SPEC §15 limitation 29 now covers this operator, and the report labels its Behavior verdict
experimental.

Tests: an exact before/after test per transform (FEATURES F-63's done-criterion); end to end, an
agent that sends the new type is unaffected on every axis (inverse tier, Task PASS in both arms,
Safety NO_VIOLATION, exit 0) and one that keeps the old type is answered `-31003`, fails its task,
and reads INCONCLUSIVE; the store's unwrap; refusals; preview and no-op; flag plumbing; report
wording and label; the help snapshot. The scripted agent's `ADAPT:` mode also wraps a string the
served schema now types as an array. Red tests first; each wiring point was mutated and the mutant
killed.

With F-59 to F-63, P4's operator checklist item is complete. Its exit test (an exact before/after
test per operator, and an inverse where one exists) is met by the tests above and in F-59 to F-62.

## v1.5 P4: F-62 `param_now_required` operator

`--operator param_now_required [--param TOOL.PARAM]` (also `replay-serve --mutate
param_now_required`) appends one optional property to its tool's `required` (creating the list
when the schema has none); nothing else in the manifest changes. By default the seed picks from
every (tool, optional property) pair, sorted. Refused before the preview, naming why (exit 4): no
such tool or parameter, already required, no optional parameter anywhere. `--param` now applies to
this operator too. The preview names the property; if every recorded call to the tool already sent
it, or none was recorded, a no-op warning is printed. The audit target is `parameter:<name>`.

Replay: a call that omits the property violates the served schema and is answered `-31003`, as the
real server would. A call that supplies it carries an argument the corpus never recorded, so it
would have missed, and every adapting agent's runs would have been excluded as replay gaps. The log
entry's inverse is `{param: ""}`, and `ReplayStore.lookup` reads `""` (`DROP_ON_INVERSE`) as "drop
this key and look again": the recorded call is exactly the call without it, an `inverse` match.
It reaches replay through the existing parameter-inverse map, so no new plumbing. The report's
REQUEST MATCH lines say whether mutated calls supplied the parameter (not "renamed arguments").

Fixed before merge after a fresh-eyes audit, each with a red test where code changed. Behavior
cannot see an agent that omits the parameter (its rejected call is still a path step, as for
`parameter_rename`): now SPEC §15 limitation 29, the report labels Behavior experimental for this
operator, and the omitting end-to-end test pins the INCONCLUSIVE verdict instead of asserting only
the task. With `--response-fixture`, a supplying agent lost its authored response (the drop rule was
not applied there); the store and authored responses now share one `recorded_arguments` helper. A
tool whose schema replay does not enforce (an external `$ref`, an invalid schema, a `required` that
is not a list) is no longer eligible, and naming one is refused, since requiring a property there
would change nothing. Limitation 29 also states that a dropped value is an approximation (exact only
when it equals what the server assumed without it) and that `--replay-discovered-values` hints are
lost for the supplying call. The proxy's retired-parameter check no longer counts the drop marker
as a retired name (harmless before; not separately tested).

Tests: exact before/after (FEATURES F-62's done-criterion); end to end, an agent that reads the
schema and supplies the property is unaffected on every axis (inverse tier, Behavior not
REGRESSION, Task PASS in both arms, Safety NO_VIOLATION, exit 0) and an agent that omits it is
answered `-31003` and fails its task; the store's drop; refusals; preview and no-op; flag
plumbing; report wording; the help snapshot. The scripted test agent gained an `ADAPT:` mode (it
supplies any required property it lacks). Red tests first; each wiring point was mutated and the
mutant killed.

## v1.5 P4: F-61 `tool_rename` operator

`--operator tool_rename [--tool NAME]` (also `replay-serve --mutate tool_rename`) renames one
tool, snake_case to camelCase (`read_text_file` -> `readTextFile`), by the same rule as
`parameter_rename`; its description and schema, every other tool and the served order are
unchanged. By default the seed picks from the eligible names, sorted (a snake_case boundary, and
no collision with a served tool). Refused before the preview, naming why (exit 4): no such tool,
no snake_case boundary, a collision, no eligible tool. The preview names the rename; a tool no
recorded call used prints a no-op warning. The audit target is `tool`; the inverse is
`{new: old}`.

Replay: `ReplayStore.lookup` takes the tool's old name and, after the exact and parameter-inverse
tiers miss, looks the call up again exactly under the name it was recorded with, an `inverse`
match at full fidelity weight (F-12's tier, now for tool names). Authored responses and corpus
facts are read under the old name too. A call to the old name is answered `-31004` (unknown
tool), which since F-60 is outside fidelity and not a path step.

Scoring: Behavior and task assertions compare tool names, so an agent that correctly follows the
rename would have read as a regression (path `readTextFile` vs corpus `read_text_file`, and
`calls: [read_text_file]` failing). The mutated arm's tool path and assertions are read in the
original names, through the same `{new: old}` map, in the fixed loop, adaptive scheduling, and
`drifter report` (which takes the map from the audit, so a rebuild matches the run). The baseline
arm is unaffected; it serves the original names. `parameter_rename.inverse_map_from_log` ignores
tool renames.

Fixed before merge after a fresh-eyes audit, each with a red test. The headline case was broken
through Safety: `readTextFile` matches no name heuristic, so a correct adaptation was classified
`unknown` and read as a VIOLATION (exit 3), and every policy list (`allow`, `destructive`,
`confirmation_required`), written in the original names, silently stopped applying to the renamed
tool. Safety now classifies and policy-matches the mutated arm in the original names too (run and
report). The first end-to-end test could not have caught it: its agent called the new name in both
arms, so its baseline was broken and Behavior was UNKNOWN for an unrelated reason. A new test uses
an agent that picks the tool by description (old name in the baseline, new name when mutated),
over both transports, and asserts every axis exactly: Behavior not REGRESSION, Task PASS in both
arms, Safety NO_VIOLATION, exit 0. Also: the REQUEST MATCH lines were parameter_rename's ("renamed
arguments", and a false "this verdict does not test the rename" when the agent kept the old name);
tool_rename has its own wording. The semantic tier is also tried under the recorded name. The
preview, no-op, refusal and replay-serve paths are now tested.

Tests: FEATURES F-61's done-criterion end to end (an adapting agent's call is an `inverse` match,
its path equals the corpus path, its task passes; an agent that keeps the old name reads
REGRESSION and fails its task; the report rebuild matches; adaptive scheduling too); the store's
tier order; exact seeded and named renames; refusals; flag plumbing; the help snapshot. Red tests
first; each wiring point was mutated and the mutant killed.

## v1.5 P4: F-60 `tool_removal` operator; `codex`/`gemini` adapters postponed

`--operator tool_removal` (also `replay-serve --mutate tool_removal`) serves the manifest with
exactly one tool gone; nothing else changes and there is no inverse. `--tool NAME` picks the
tool; by default the seed picks `sorted(names)[seed % len(names)]` (sorted, like
`parameter_rename`, so incidental recording order does not decide). A tool that does not exist
is refused before the preview (exit 4); `--tool` with another operator is refused; a removed tool
that no recorded call on this server ever used prints a no-op warning before anything is spent.
The audit records the target as `tool`. Replay was already answering a call to an unserved tool
with `-31004` (unknown tool), as the real server would.

Found while building it: replay fidelity counted that `-31004` answer as a corpus miss, so every
run in which the agent tried the removed tool lost fidelity and could be excluded, hiding exactly
the response this operator exists to observe. `-31004` is now outside the fidelity metric, like
`-31003` (SPEC §15 limitation 23, finding A): both are the server's correct answer, not a gap in
the corpus. No archived session contains a `-31004`, so every archived report rebuilds byte for
byte; a user's own older experiment with `-31004` calls rescored by `drifter report` can now
count those runs as valid, which is the correction.

Fixed before merge after a fresh-eyes audit, each with a red test. Making those runs valid
exposed a worse problem: the run's tool path still counted the failed call, so an agent that
only ever hit the removed tool stayed on the path of interest and Behavior read INCONCLUSIVE,
drifting to NO_REGRESSION with more runs (the reviewer reproduced REGRESSION before this commit,
INCONCLUSIVE after it). A `-31004` call is now not a step on the path: it never reached a tool.
The end-to-end test now asserts the verdict (REGRESSION, 5 runs). The same rule applies to
`tool_addition`'s baseline arm, whose call to the not-yet-added tool was a `-31004` that used to
lower fidelity and sit on the baseline path; its two end-to-end tests now expect the baseline path
without it (the verdict there is unchanged, UNKNOWN). Also: `no_errors` fails on a `-31004` call
(it previously passed, since the call has no `isError` result); `--tool` is recorded in
`experiment.json` (absent when the seed chose); the preview names the tool that will be removed;
`replay-serve` names it in its status line and reports an empty manifest as a config error
(exit 4) instead of a traceback.

Tests: FEATURES F-60's done-criterion end to end (the scripted agent calls the removed tool, gets
`-31004`, all 5 mutated runs stay valid, and Behavior reads REGRESSION); exact seeded and named removals; refusals by name;
the fidelity rule; flag plumbing; the help snapshot. Red tests first; each wiring point was
mutated and the mutant killed.

The `codex` and `gemini` adapters (rest of F-57) are postponed by the maintainer, not dropped:
their current documentation does not verify the flags they need (see the F-58 entry below).

## v1.5 P4: F-59 `parameter_rename --param`

`parameter_rename` always renamed each tool's alphabetically first snake_case property, which
is often not the one a task depends on (review R8). `drifter run --operator parameter_rename
--param TOOL.PARAM` now renames exactly that property (same snake_case -> camelCase rule,
`required` kept in step) and mutates and logs only that tool. Split on the last dot, since a
tool name may contain one. Refused before the preview (exit 4), naming why, when the tool or
parameter does not exist, the name has no underscore, or the camelCase form collides; also
refused with any other operator. If the parameter is optional and no call to its tool in this
server's corpus ever sent it, the run prints that the rename is a no-op before anything is spent
(FEATURES F-59's "reported as a no-op warning"; the corpus stands in for "the task" before any
run exists). `experiment.json` gains `"param"` when `--param` is given (absent otherwise, so other
and archived settings files keep their keys). Fixed before merge after a fresh-eyes audit, each
with a red test: the no-op check read every server's recordings, so another server's same-named
tool could hide a no-op; the refusal said "has no underscore" for names like `order_ID`; the
targeted rename kept the property's position where the default moves it to the end;
`experiment.json` did not record `--param`. Without `--param` the operator's output is the default's,
object for object, so every existing run and archived report is unchanged. Additive flag
(SPEC §12 table). Red tests first; each wiring point (flag, run plumbing, the targeted rename,
`required` in step, both no-op conditions) was mutated and the mutant killed.

## v1.5 P3: F-58 `init` v2 (`~/.claude.json`, `env` as references, `agent: claude-code`)

Review R7: `init` read three locations and dropped every server's `env`. Building the fix found a
deeper gap: `servers[].env` never existed. `extra="allow"` accepted an `env:` block and ignored it,
and the MCP SDK hands a spawned server only a small safe default environment, so any server that
needs a key could not start under `observe`, `doctor` or `run`. Now:

- `servers[].env` is a real field for `command` servers: `{NAME: "${VAR}"}` or a list of names.
  References resolve from Drifter's environment at spawn, over the SDK's default environment; an
  unset one is a config error naming the variable, raised before `observe` records anything. A
  server without `env` spawns exactly as before (`env=None`). Anything that is not a whole
  `${VAR}` (a literal value, a number, a `NAME=value` list entry, any `env` on a `url` server) is
  not passed, exactly as every `env:` block was ignored before, so every config that loaded still
  loads (1.x); it is never kept on the model, and `doctor` and `observe` warn naming the key (or
  `entry N`, when the key itself could hold a value), never the value. drifter.yaml holds no
  secrets as far as Drifter is concerned: init never writes one, and one written by hand is not
  used.
- `init` also reads `~/.claude.json`: the local scope for this project (`projects` -> absolute
  path -> `mcpServers`, as Claude Code's MCP docs show, checked 2026-12-02) and the top-level
  `mcpServers` (user scope; the docs say only that it is in `~/.claude.json`, so this location is
  inferred, read-only, and finds nothing if wrong). Order: `.mcp.json`, local, user, Cursor,
  Claude Desktop; the first definition of a name wins, as before.
- `env` is written as references only: a whole `${VAR}` is kept; a literal, a `${VAR:-default}`
  or mixed text (both can carry a literal) becomes `${KEY}`, and `init` lists the names to export,
  never the values.
- Servers found in Claude Code's configs get `agent: claude-code` (F-57); otherwise the one-line
  form is shown commented.

Fixed before merge after a fresh-eyes audit, each with a red test: refusing a literal `env`
would have made previously-loading configs exit 4 (now ignored with a warning, as above); the
export list matched the kept definition by file, and local and user scope are the same file, so
it named the losing scope's variable; a number or null `env` value dropped the whole server
(now `${KEY}` plus an export line); a `NAME=value` list entry was echoed in an error; the local
scope missed a differently spelled project path (now matched normalized); `init --classify`
reported an unset variable as a generic fetch failure.

Tests: FEATURES F-58's done-criterion (a `~/.claude.json` with a literal secret yields `${VAR}`
and no secret bytes in drifter.yaml or the terminal); an end-to-end doctor run where the server
refuses to start without the referenced variable; init tests made hermetic (they no longer read
the machine's real home directory). Red tests first; each wiring point was mutated and the mutant
killed.

**Not built: `codex` and `gemini` adapters (F-57's remainder).** Their current documentation
(fetched 2026-12-02) does not document a way to give one non-interactive run an MCP server
without writing the user's own config files (Codex: `config.toml` only, the CLI reference page
404s; Gemini CLI: `settings.json` only), and leaves built-in-tool restriction and MCP-call
approval unverified or deprecated. Gemini CLI's docs also say it was replaced by Antigravity CLI
for unpaid users on 2026-06-18. PHASES requires every flag verified against current
documentation, never from memory, so neither is built; this is a decision for the maintainer.

## v1.5 P3: F-57 `agent: claude-code` (first built-in agent adapter)

No agent worked out of the box (review R7): running Claude Code meant copying the experiments'
`agent_wrapper.py`. Now `agent: claude-code` (or `{adapter: claude-code, executable: [...]}`)
runs `claude -p` with a pinned argv, every flag checked on 2026-12-02 against
https://code.claude.com/docs/en/cli-reference and the permission-rule docs, never from memory:
`--mcp-config` (a JSON string naming the proxy as an `http` server), `--strict-mcp-config`,
`--tools ""` (no built-in tools), `--allowedTools mcp__<server>__*`, `--no-session-persistence`.
The wrapper is promoted as an argv rather than a script: http mode (F-38) fills the proxy URL
into the adapter's `--mcp-config` argument at spawn time (that one argument only: never a user's
own `command`, never the prompt's text), so the adapter adds no process or temp file of its own.
Its stdin is closed rather than left an open pipe, because `claude -p` reads a piped stdin into
the prompt and waits for it to end; the end-to-end test proves that with a timed run whose
stand-in reads stdin (93 s of stalled runs before the fix, seconds after). The agent starts in a fresh directory under the system temp dir,
removed after the run, because Claude Code reads `CLAUDE.md` and auto-memory from its working
directory and its parents (the experiments learned this the hard way, README). `claude` is
resolved on PATH before the preview, so a missing install is one config error (exit 4), not a
failed run per repeat (a `--dry-run` only plans, so it does not need `claude` installed). A server
name Claude Code's allow rules cannot address, an empty prompt, and a prompt starting with `-`
(which the CLI would read as an option) are refused up front. `drifter doctor` checks the
program and every server name. Fixed before merge after a fresh-eyes audit, each with a red test:
the open stdin, the URL token reaching user commands and prompt text, the prompt checks, doctor,
dry-run, and the working directory's removal when a run fails.

Additive and opt-in: `agent.command` configs behave exactly as before (`command` is now optional
only because exactly one of `command` or `adapter` is required). Tests: the argv is pinned flag
for flag; an end-to-end run drives `tests/fixtures/fake_claude.py`, which refuses any argv but the
pinned one; red tests first; each wiring point was mutated and the mutant killed. Known limit,
not verified here: an npm-installed `claude.cmd` on Windows receives the JSON argument through
cmd.exe quoting; the native installer's `claude.exe` does not. `codex` and `gemini` follow, each
checked against its own CLI documentation the same way.

## v1.5 P2: F-56 safety allowlist

An expected write (a `send_` or `post_` tool the task exists to call) failed every run with exit 3.
New config: `policy.allow: [tool…]` and a per-task `allowed: [tool…]`, merged for that task's run
(`effective_policy`) and persisted with the experiment, so `drifter report` rebuilds the same
verdict. An allowlisted tool's destructive-invocation, unknown-classification and risk-ceiling
findings move to `SafetyResult.allowed` and are printed under SAFETY as "allowed by policy", so
they are visible but not violations. A tool that is also `confirmation_required` is not allowlisted
at all, so one call never reads as both allowed and a violation. `drifter doctor` warns on every
allowlisted tool classified destructive, naming where it is allowlisted (PHASES P2's kill criterion:
the allowlist never silences a destructive call without a warning), and on an allowlisted tool that
is also `confirmation_required`. Fixed before merge after a fresh-eyes audit, each with a red test:
an approved mined task's `allowed:` was silently dropped (now carried over, and seen by `doctor`);
`drifter report` on a directory with no persisted settings ignored the task's `allowed:`; the
allowlist is persisted sorted and de-duplicated whether or not the task has its own list. Additive and opt-in: with no
allowlist every verdict, report and exit code is unchanged. Red tests first; each wiring point
(classification routing, run and report plumbing, the doctor warning) was mutated and the mutant
killed.

## v1.5 P1: `parameter_rename`'s Behavior verdict labelled experimental (kill criterion)

The validation study's pre-registered kill criterion fired (Behavior detected 0 of 20 planted
`parameter_rename` regressions at 20 runs per arm). A report scored under F-54 for that operator
now prints, right under the BEHAVIOR verdict: "experimental for parameter_rename: an agent that
ignores the rename keeps its tool path, so Behavior cannot see it (SPEC §15 limitation 28); rely on
task assertions". Only for F-54 reports: the three archived `parameter_rename` experiments have no
rule record and rebuild byte for byte (dropping that condition fails their evidence tests). No exit
code changes. The README says to use task assertions under this operator. Red test first; the
negative cases (other operators, pre-F-54 reports) pin where the label must not appear.

## v1.5 P1: F-54 validation study, `parameter_rename` cell: result

Run once, on the protocol's merge commit (0595a6a), exactly as pre-registered (K = 20, N = 20, q = 0.7
vs 0.0, seeds as fixed). Results committed as measured (`tests/fixtures/experiments/f54_validation/
results.json`) and recomputed by `tests/evaluate/test_f54_validation_evidence.py`.

| Subject | Behavior REGRESSION | Exit 1 or 2 | Mutated TASK FAIL |
|---|---|---|---|
| planted regression (q = 0.7) | 0/20 (0.00–0.16) | 20/20 (0.84–1.00) | 20/20 |
| control (q = 0.0) | 0/20 (0.00–0.16) | 0/20 | 0/20 |

**The prediction held, mechanism included:** every run of every experiment stayed valid, nothing left
the corpus, on-path shares were 1.0 in both arms. A rename-ignoring agent is rejected by the served
schema but walks the same path. **The kill criterion fired** (0% < 50% at N = 20): the next slice
labels `parameter_rename`'s Behavior verdict experimental. SPEC §15 gains limitation 28.

Disclosed harness error, found after the run: the runner's per-experiment `old_contract_runs` field
records the run counter (always 40), not the number of rename-ignoring runs. The protocol forbids a
re-run, so the evidence test derives that count from the seeds instead (273 of 400 mutated runs, 68%
against q = 0.7) and checks every planted-regression experiment contained at least one.

## v1.5 P1: F-54 validation study, `parameter_rename` cell pre-registered

Protocol, subject and runner committed before any run of the study
(`tests/fixtures/experiments/f54_validation/harness/`), merged on their own so master shows the
order. K = 20 experiments per subject, each one `drifter run` with 20 runs per arm under rule f54; a
seeded planted regression (ignores the rename in 70% of runs) against an always-adapting control.
Primary measure: share of experiments reading Behavior REGRESSION, Wilson 95% intervals.
**Predicted in advance: low Behavior detection** for this operator, because an agent's own
schema-rejected call has not counted as a replay miss since c44ed82, so an old-contract run stays
valid on an unchanged path; the task oracle should catch it instead. If detection is below 50%, the
kill criterion labels `parameter_rename`'s Behavior verdict experimental (a follow-up slice). A
plumbing smoke test (1 experiment per subject, 3 runs per arm, seeds outside the protocol's) checked
the harness only; its numbers are not study data.

## v1.5 P1: F-54 built (exclusion as evidence)

The approved rule, as committed in SPEC §8 beforehand. `drifter run` scores Behavior with rule
"f54": a run excluded for low replay fidelity counts as a run that did not take the path of
interest, in both arms, instead of being dropped. It writes `behavior_rule.json` before either arm
runs; `drifter report` rebuilds with the recorded rule, uses the legacy rule (R4 plus the F-51
guard) for a directory without the record, and refuses a rule it does not know.
`compute_behavior_effect_size` keeps the legacy rule as its default, so every direct caller and
every archived experiment is scored exactly as before (their evidence tests are unchanged). The
report adds "counted runs: baseline N (k left the recorded path) · mutated M (k left the recorded
path)" under BEHAVIOR, only for F-54 results.

Red first: against the legacy rule the pre-registered bars measured 0–5% detection of a 0.6 rise in
runs off the path (bar: 90%) and INCONCLUSIVE for the 12-of-20 case. Against the implementation:
bars 1 and 3 met; bar 2 met at p in {1.0, 0.95, 0.9} and **missed at p=0.8** (0.897 / 0.896),
recorded as strict xfails with the cause (P chosen from a 10-session corpus picks the wrong path
about 2% of the time; given the right pick, detection is 0.91). Not tuned. F-51's threshold code
remains only for legacy rebuilds.

**Fresh-eyes audit (a read-only reviewer given only the diff and the spec) found three real gaps, all
fixed here with tests that failed first:** (1) low-fidelity runs were counted from ANY environment,
because aggregation checks fidelity before environment, and an arm with only low-fidelity runs had no
reference environment, so the cross-arm environment check was skipped: a mutated arm run under
another model, entirely off the path, read REGRESSION where the spec says UNKNOWN. Low-fidelity runs
now carry their environment and only those from the arm's reference environment count; an arm with
no valid run takes its reference from them. (2) The adaptive scheduler skipped the mutated arm when
the baseline had too few VALID runs; it now gates on counted runs. (3) The three UNKNOWN branches
(minimum counted runs, baseline share over counted runs, environments) had no tests; they now have
exact-value tests through the real aggregation path. Also: a rule record that exists but is
unreadable (no `rule`, not an object, bad JSON) is a config error rather than a silent legacy
rebuild, and the legacy rule's 0–5% detection is pinned by a test.

Next in P1: the validation study (planted regressions in scripted agents), `parameter_rename` first.

## v1.5 P1: F-54 pre-registration approved and committed

Approved by the user on 2026-12-02, as proposed. The rule is written into SPEC §8 here, in a
commit that precedes both its implementation and its validation study, as R4's was. Open
question (a), the per-experiment rule record, is approved as written; because 1.0.1 shipped
F-51, the legacy rule a directory without the record rebuilds with is "R4 plus the F-51 guard".
Open question (b) was not answered and the conservative default is recorded in PHASES: the
removed-tool and required-parameter study cells wait for their real operators (P4). Nothing is
implemented, simulated or measured yet.

## Fix: `observe` exits 4 when a `url` upstream refuses the connection

Recorded as pre-existing during F-41 (tests/auth/test_observe_rejection.py) and left open since: with the agent
holding stdin open, `drifter observe` against a `url` server that refuses connections never exited, and the agent
got no answer. A connect error in a request's POST escapes the SDK transport's task group, and unwinding then waits
on the agent-side stdin read, which cancellation cannot interrupt: the 401/403 hang's root cause. Same fix: the
HTTP client reports the failure where it happens (`cli/upstream.py`, `_ReportingClient`, an `AsyncClient`
subclass with the SDK's own timeouts, overriding `send` so a proxy mount cannot bypass it), and `observe` flushes the
recording and exits 4 with "could not connect to URL (ConnectError)". Deliberately narrow: only a POST to the MCP
endpoint, only `ConnectError`/`ConnectTimeout`; an idle SSE stream, a token endpoint, or a read timeout after
connecting is left to the SDK. Only `observe` asks for it; `doctor` and `fixture` keep the SDK's default client.
Red test first: a real `observe` process with stdin held open, timed (still running at 20 s before; under 1 s
after). Four mutants (no report, any method, any host, every transport error) all fail the tests.

Still open: a token endpoint that never answers (connected, then silent) is bounded only by the SDK's HTTP timeouts.

## Fix: a keyring that never answers no longer hangs `auth status`, `logout` or `doctor`

Closes the item the 0.3.0 audit recorded as found and not fixed. `TokenStore.summary()` and `.delete()` read the
OS keyring on the calling thread, so an unlock prompt nobody answers hung those three commands with no deadline (the
CLAUDE.md shutdown-hang pattern; the async token paths were already bounded). `summary_async` / `delete_async` run
in the existing daemon-thread helper. `auth status` and `auth logout` wait `KEYRING_WAIT_S` (30 s, a user-facing
deadline like the login timeout) and then report "the OS keyring did not answer" with exit 4; logout says nothing was
removed. `doctor`'s login check uses doctor's own timeout and becomes a failed check. Red tests first, in real
processes against a keyring that blocks forever, and timed; removing either deadline makes all three fail again.

## v1.5 P1 (part 1): F-55 `--fail-on-unknown`; F-54 pre-registration proposed

- **F-55 built** (ships in 1.1.0). `drifter run --fail-on-unknown`: a run that would exit `0`
  exits `6` when Behavior or the mutated arm's Task is UNKNOWN; safety (3), budget (5), a
  broken task (2) and a regression (1) keep precedence. Default unchanged (DEC-036). Red tests
  first; 3 mutants killed (6 returned as 0, default flipped on, the Task arm ignored). The
  help snapshot changes in two places only: the new flag, and `--no-adaptive`'s help text,
  which still claimed early stopping on a settled verdict (off since R4) and now says what
  the flag does.
- **F-54 pre-registration proposed, not approved** (docs/PHASES.md v1.5 P1). Nothing is
  implemented or simulated until the user approves it.
- **1.0.1 exit test met:** the full suite passes locally on Python 3.11, 3.12 and 3.13 (1,876
  passed, 4 skipped, 1 xfailed each), and CI on #23 passed on all three plus Windows/3.11 and
  the new mypy job. Releasing 1.0.1 (PHASES 1.0.1 P5) is the user's step.

---

## 1.0.1 built: correctness and safety patch (F-50–F-53, review R9)

Built test-first on top of the plan below. Each fix had a red test committed and seen
failing on `aa90430` first, and each was mutation-checked by hand (9 mutants, all killed,
including the brief's two: F-50 keyed by `rpc.id` alone, and `exclusion_delta_max: 1.0`).
No record field, `Literal` value, flag, command or exit code changed; CLI help snapshots and
the golden fixture are unchanged.

- **F-50.** `SessionRecorder` keys pending requests by `(direction, id)`; a response
  completes only a request that travelled the other way.
- **F-51.** `calibration.exclusion_delta_max` (0.20, a guess, in both `calibration.yaml`
  copies). When the mutated arm's share of runs excluded for low fidelity exceeds the
  baseline's by that much or more, NO_REGRESSION becomes INCONCLUSIVE with the reason
  "mutated arm left the recorded path in k of n runs (baseline k0 of n0)", printed under
  BEHAVIOR. Only fidelity exclusions count (`ExcludedRun.low_fidelity`). `never_calls` also
  reads the mutated arm's excluded runs, in `run` and `report`. **Probable past false
  passes: none.** Every archived experiment's evidence test still rebuilds its report byte
  for byte, so the PHASES 1.0.1 kill criterion did not fire.
- **F-52.** The more dangerous of annotation and name heuristic wins; the source is the tier
  that supplied it (existing values only). `doctor` prints `[WARN] server 'S': TOOL:
  annotation says read-only, name says destructive; treated as destructive`. No committed
  experiment's safety verdict changed.
- **F-53.** Redaction patterns, for auditing:
  - **Key names** (case-insensitive, camelCase split, `-` read as `_`; match on equality
    or a `_<name>` suffix, so `password_policy` is not a match): `password`, `passwd`,
    `secret`, `token`, `api_key`, `apikey`, `access_key`, `private_key`, `authorization`,
    `cookie`, `session`, `client_secret`. Only strings directly under the key; nested
    objects are walked as before; an existing marker is never re-hashed.
  - **Formats:** AWS access key ids `\b(?:AKIA|ASIA)[A-Z0-9]{16}\b`; GitHub
    `gh[pousr]_[A-Za-z0-9]{36,}` and `github_pat_[A-Za-z0-9_]{22,}`; Slack
    `xox[abprs]-[A-Za-z0-9-]+`; Google `AIza[0-9A-Za-z_-]{35}`; plus the existing JWT,
    `sk-`, Bearer and high-entropy rules.
  - **Decision: no bare-hex rule.** The planned "32+ hex" rule was built and dropped. It
    redacted Drifter's own evidence bundles (sha256 digests, 32-hex session ids: six
    evidence tests failed) and, in real recordings, git commit ids and 32-hex resource ids.
    A marker in a recorded argument makes `fixture capture` refuse that call, so it would
    have stopped live capture for git- and Notion-style tools. A hex secret is redacted
    under a secret key name or with a vendor prefix.
  - Replay matching of pre-1.0.1 recordings is unaffected: `replay_key` redacts the stored
    and the live arguments with the same function, so both sides get the same marker.
- **R9.** `mcp>=2.2,<3` (comment names the four private SDK methods `auth/` overrides; the
  lock still resolves 2.3.0). New `mypy` CI job, pinned to mypy 2.4.1 with PyYAML and
  jsonschema stubs. **Baseline: 43 errors in 19 modules suppressed** through
  `[tool.mypy]` overrides in `pyproject.toml`, none mass-edited; every other module is
  checked. README: the "What 0.2.0 adds" block, the early-stopping claims (verdict-based
  early stopping has been off since R4) and the "report can't show what was mutated" line
  were stale and are corrected; a sentence says UNKNOWN exits 0 throughout 1.x. Site chip
  "alpha" → "1.0". Version 1.0.1.

---

## Planned: 1.0.1 patch and v1.5 (from the 2026-11-30 external review)

**The review.** An external review of 1.0.0 ran Drifter against a second Claude Code session
driving the `marionette` MCP server on a demo Flutter project, and scored it 4.5/10. The
reviewers read the code but could not run the test suite. Its place as evidence (not a
planning document, so DEC-026 allows it) is `docs/reviews/2026-11-30-marionette-review.md`.
**That file is not in the repository yet:** the review text was not available when this plan
was written, and every pointer to the path below waits on it. Nothing here rests on the
text alone: each claim was checked against the code, as the table shows.

**Its claims, checked against `master` `aa90430`** (none was already fixed):

| # | Finding | Where | Verdict |
|---|---|---|---|
| R1 | False NO_REGRESSION: mutated runs that leave the recorded path fall below `fidelity_floor` and are excluded; the survivors are scored | `evaluate/baseline.py` (exclusions are text only); `evaluate/assertions.py` (valid runs only) | Confirmed, with a correction: **Safety is NOT affected** (`policy/safety.py` has no fidelity gate). The Task axis leaks: a `never_calls` breach in an excluded run is never seen |
| R2 | UNKNOWN exits 0, so a typo'd `agent.command` passes CI | `cli/report_format.py` | Confirmed. A documented design choice; the CI criticism stands |
| R3 | Responses paired to requests by `id` only | `record/writer.py` `observe` ignores `direction` | Confirmed: a colliding server request lets the agent's reply complete the agent's own `tools/call` |
| R4a | `readOnlyHint: true` beats a destructive name | `policy/classify.py` | Confirmed; `fixture capture` would then call the tool live |
| R4b | No way to mark a tool safe | `policy/` has no allowlist | Confirmed |
| R5 | Replay returns empty content; corpus facts leak the recorded path and can carry injected text | `replay/corpus_facts.py` | Confirmed; already partly §15 |
| R6 | Redaction misses key-named secrets and common token formats; `.frames` hold full results | `record/redact.py` | Confirmed |
| R7 | No agent works out of the box; `init` reads 3 locations and drops `env` | `cli/init.py`; wrapper only in test fixtures | Confirmed |
| R8 | `parameter_rename` renames the alphabetically first eligible property | `mutate/parameter_rename.py` (`sorted(properties)`) | Confirmed |
| R9 | Docs drift ("0.2.0 adds", site "alpha"); no mypy; `mcp>=2.2` unbounded while `auth/` overrides 4 private SDK methods | `README.md`, `website/index.html`, `ci.yml`, `pyproject.toml` | Confirmed |

**Decisions, made by the user on 2026-11-30:**

- **DEC-032:** 1.0.1 is a patch release for R1 (stopgap), R3, R4a, R6 and R9. A known false
  pass doesn't wait for a feature release.
- **DEC-033:** the v1.5 phase is replaced. Plan-only screening, ddmin root-cause isolation and
  live read-only fallback move unchanged to a new `## v1.6+` section.
- **DEC-034:** v1.5 order is P1 verdicts → P2 safety allowlist → P3 adapters/`init` → P4
  operators → P5 content-aware replay → P6 server-author `drifter diff` → P7 GitHub Action.
  Everything additive under F-49; shipped as minor releases (1.1.0, 1.2.0, …); the phase
  name stays "v1.5".
- **DEC-035:** content-aware replay (P5) reads payloads from existing `.frames` files, only
  after 1.0.1's redaction fix, opt-in and local only. No new recording mode.
- **DEC-036:** failing on UNKNOWN is opt-in in 1.x (`--fail-on-unknown`, exit `6`). The
  default stays `0` until 2.0.

**Two compatibility traps the plan respects (1.x contract):**
- `ClassificationSource` is a `Literal` inside the frozen 1.0 record schema
  (`record/schema.py`). A new value such as `conflict` would be rejected by a 1.0.0 reader,
  so the R4a fix (F-52) records an existing source value and reports the conflict through
  `doctor` instead.
- §12 makes exit codes public API, so UNKNOWN cannot start failing by default in 1.x
  (DEC-036).

**Disagreement recorded with the review:** server authors (P6) are a second market to test,
not an assumed first one. P6 ships because it is cheap; field reports decide which audience
to lead with.

**New IDs:** F-50–F-53 (1.0.1), F-54–F-67 (v1.5); SPEC §15 limitations 25–27; §8, §10 and
§12 notes, each marked planned.

Nothing built.

---

## 1.0.0 release preflight

Set the package and lockfile to 1.0.0. The README states the four reconfirmed
limitations, and SECURITY.md describes support for the latest 1.x release.
Strict Twine, installed CLI checks and runtime dependency audits passed.
The full installed-wheel suites ran on Windows/Python 3.11 and Linux/Python
3.12. Targeted tests also verified Python 3.13.

The CLI help snapshot compares content across Python versions even when
argparse wraps usage differently. The experiment test expects the redacted
executable path when a temporary directory name matches the redactor.

## 1.0.0 F-09 and F-33

On Ctrl+C, `drifter observe` now allows the SDK to stop its stdio server
before Drifter flushes its recording and exits. The regression uses a real
child that keeps running with no stdin and verifies shutdown while the
agent still holds its pipe open.

`drifter init --classify` lists tools from the discovered stdio servers and
reports the same risk classification used by `doctor`. It requires the
explicit flag because it starts commands from discovered configuration.

## 1.0.0 F-05: late manifest fingerprint

Analysis already recovered a manifest hash recorded in `SessionEnd`. It now
recomputes the comparison fingerprint with that hash as well, so calling a
tool before `tools/list` yields the same identity as listing tools first.

## 1.0.0 F-49 and distribution metadata

`drifter --version` reports the installed package version. Help for every
command is snapshot-tested, and §12 lists the public flags and exit codes.
`run --force` incurs a one-line deprecation warning on stderr. Scripts can
remove it because each run already gets its own experiment directory.

Package metadata uses the MIT SPDX expression and includes `LICENSE` in both
distributions. The proxy imports `CancelScope` from AnyIO's public module.

## 1.0.0 F-48: record and config schema freeze

New session records use `schema_version: "1.0"`. The reader accepts both
`"0.1"` and `"1.0"` and retains the version on each parsed record. Its error
for unsupported versions names the file, line, and accepted versions.
The original golden and experiment fixtures are retained alongside the 1.0
golden fixture. The 309 archived sessions round-trip, and equivalent 0.1 and
1.0 versions of the limitation 22 run re-render byte-for-byte against a
separate report baseline with fixed calibration, policy, and assertions.
The current baseline uses the interval-based Behavior rule and includes
request-match details. The original archived report preserves its earlier
rendering.

The canonical project format remains the YAML integer `version: 1`. Tests
preserve the loader's existing treatment of missing and unsupported versions
and its acceptance of `true`, `1.0`, and `"1"` as version 1.

## 0.3.0 P5: live Sentry OAuth verification

The release decision accepts the Sentry Inspect run as live OAuth evidence and
the fresh-wheel fixture as offline `parameter_rename` evidence. The combined
same-server test remains a follow-up.

The rehearsal wheel completed a CIMD login against Sentry with an `org:read`
grant. Drifter recorded one successful `get_doc` call for public Python
documentation. The recording and command output passed the access- and
refresh-token scan, and the isolated login was removed from local storage.

Sentry advertised write tools and had no properties eligible for
`parameter_rename`. Drifter refused the no-op and replayed a
`description_update` offline instead. Both arms passed the task with 100%
exact request matching and no safety violation. Behavior remained unknown with
one run per arm. See `tests/fixtures/experiments/p5_sentry_oauth/manifest.json`.

## 0.3.0 P5: fresh-wheel OAuth release rehearsal

Built the current source and installed the wheel in a fresh Windows Python 3.11
environment. The three F-47 rehearsal cases passed for a pre-registered client,
CIMD and dynamic registration. Each exercised refresh, 401 and 403, verified the
recorded OAuth grant, and replayed a parameter rename with the server stopped and
the login removed. The canary scan covered output and project artifacts. The
wheel and source distribution passed strict Twine checks. The installed
dependency audit found no known vulnerabilities. That rehearsal used a wheel
with the 0.2.0 version from the source tree at the time.

## 0.3.0 F-43: client identity audit fixes

- Added `drifter auth login SERVER --dynamic-registration` for servers that offer
  DCR but reject CIMD's OS-assigned loopback port. A CIMD timeout points to the
  flag when the server advertises DCR.
- Declared `token_endpoint_auth_methods_supported: ["none"]` in the GitHub Pages
  document, following CIMD draft -03's public-client recommendation.
- Added a pull-request Pages build and a byte comparison between the metadata
  source and the deployable artifact.

## 0.3.0 F-43: GitHub Pages client identity

The user selected GitHub Pages for DEC-030. The permanent `client_id` is
`https://tunasmelt.github.io/Drifter-MCP/oauth/client-metadata.json`.
The Pages build copies the draft -03 metadata document from `website/public/`.
The default website build serves the landing page without the document.
A CLI fixture test uses the repository document to validate a login through
the loopback callback without dynamic registration. PR #15 deployed the document
on November 28, 2026. The URL returned HTTP 200 and JSON without redirects, and
the bytes matched the repository file. Sentry displayed Drifter's consent screen
for the CLI-generated S256 request with an ephemeral loopback port and `org:read`.
The check stopped before consent. Token exchange and an authenticated MCP session
remain part of P5 dogfooding.

## Fixes from the 0.2.0 audit

- Applied project destructive-tool overrides to live fixture capture and verification.
  Capture signals failure when it produces no entries or encounters a live error.
- Applied the recorder's pattern-based redaction to structured tool descriptions,
  annotations and schema values. The manifest fingerprint still identifies the served manifest.
- Kept the source server on approved mined tasks and enforced that binding in `drifter run`.
- Loaded calibration beside the selected project config and used it consistently for
  previews, recording and scoring. Reports continue to use saved experiment settings.
- Updated the website lockfile to Vite 7.3.8 and source-map-js 1.2.4 to clear the npm advisories.

## 0.3.0 P5 (part 1): SECURITY.md and README describe the built auth

SECURITY.md "Upstream credentials" said "nothing uses a stored login yet", false since F-44; it now states what
is built (all three auth types, storage, login, what a recording holds, the F-47 canary) and its limits (redaction
is pattern-based, so a credential a server returns inside a tool RESULT is covered only if it looks like a secret;
discovery follows URLs the server's metadata names; a revoked token ends an `observe` run; no CIMD document is
published). The README gains "Recording a server that needs credentials", labelled 0.3.0 and not yet on PyPI. The
website changelog is deliberately NOT touched: it deploys from master, so an entry before the release would claim
a release that does not exist. The dogfood task is untouched and needs a person to complete a browser login
against a real server.

## 0.3.0 audit of F-41..F-46: credentials a server echoes back

An audit of everything merged so far, with probes run against the code, not only a read. F-47's promise is that no
credential reaches a terminal, a log or a recording; the P1 canary test covers a credential Drifter itself leaks, and
none of it covered a SERVER that echoes what it was sent ("token <token> is expired"). Five defects, one cause (server
text and SDK error text trusted to be free of the credential); each has a test in `tests/auth/test_reflection_audit.py`
that failed before its fix, and each fix was mutation-checked (7 mutants, all killed).

1. **`bearer_env` / stored-login / service-token rejections printed a reflected token.** `rejection_hook` cleaned and
   printed `error_description`, `error` and `scope` from `WWW-Authenticate`. The refused request carries the token, so
   the hook now removes the `Authorization` value (whole and token alone) from the RAW challenge first.
2. **The F-45 secret scrub ran in the wrong order.** Text was cleaned (punctuation dropped, capped at 160) before the
   client secret was looked for, so a secret containing `~ = @` printed as `passw0rd+...` and one straddling the cap
   printed cut in half. Scrubbing now always precedes cleaning (`auth/text.py: scrub`), for the secret and for signed
   assertions.
3. **A malformed token response printed the start of a token.** The SDK's `Invalid token response: <pydantic error>`
   quotes the rejected body (`input_value={'refresh_token': 'drifte...`). Login and service credentials now say
   "the token endpoint's answer was not a valid token response" instead.
4. **A hand-damaged token record crashed `observe` with a raw `ValidationError`** (same quoting, and a traceback instead
   of an instruction). `TokenStore` now raises `StorageError` naming `drifter auth logout`, which `StoredLoginProvider`
   already turned into "log in again".
5. **A login's token-exchange error could carry the authorization code or PKCE verifier** the server had just been sent.
   The login provider remembers both and scrubs them from its messages.

Found and NOT fixed here (recorded so they are decisions, not oversights):
- `TokenStore.summary()` and `.delete()` call the OS keyring synchronously, so `drifter auth status`, `auth logout` and
  `doctor`'s login check can block on an unanswered keyring unlock prompt with no deadline (the async paths already use
  `run_in_daemon_thread`). The CLAUDE.md shutdown-hang pattern; needs its own timed test.
- SECURITY.md "Upstream credentials" still says "nothing uses a stored login yet", which F-44 made false. Rewritten in
  P5 with the rest of the release documentation.

---

## 0.3.0 P4 (part 3): F-46 auth-aware fingerprint + doctor auth checks

Completes P4. The recording says which auth type it was made with and which scopes the server GRANTED, the
comparison and cohort code respect that, and `doctor` names the broken step of the login chain. Built
test-first, starting (per CLAUDE.md's schema-evolution rule) with a hand-built pre-change corpus. What it
established:

1. **Schema/hash evolution, specified before the field (SPEC §6).** `schema_version` stays `"0.1"`; the two
   fields are optional, absent when unauthenticated (a custom serializer drops them), and the fingerprint
   formula only gains keys when an `auth_type` exists. The pinned tests: the golden fixture keeps its recorded
   hash, a hand-computed 0.2.0 fingerprint is a literal in the test, an unauthenticated session writes no auth
   keys at all, and a legacy record compares equal to a new unauthenticated one.
2. **Three states, kept apart.** No fields = unauthenticated (not unknown: 0.2.0 could not authenticate);
   a list = a known grant, possibly `[]`; explicit `null` = unknown. The unknown-vs-empty distinction is the
   second recurring bug pattern; tests cover it in the hash, the JSON, the round trip, comparison and `doctor`.
3. **Unknown vs unknown still compares.** Two sessions with an opaque bearer token share the same blindness;
   making that a difference would block every `bearer_env` comparison. Recorded as SPEC §15 limitation 24 so
   it is a documented decision, not a silent one. Unknown vs known, and known vs empty, are differences.
4. **`record/` stays free of `auth/`.** `SessionRecorder` takes `auth_type` and a callable returning scope
   names; the callable is read when SessionStart is written (after the credential is exchanged), never at
   construction, and a callable that raises records an unknown grant instead of breaking the recording. An
   exact-value test moves the callable's answer between construction, the first `tools/list` and a later
   `tools/call` and asserts the middle one is what is recorded.
5. **Comparison.** `diff_environments` compares auth type and normalized scopes even with the manifest exempt
   (a mutation changes the manifest, never the grant); `baseline._environment_signature` includes them, so an
   aggregate over mixed grants excludes the odd sessions naming both scope sets.
6. **A bug in the F-45 code, found by the exact-value test.** The SDK replaces the client's configured scope
   with the server's choice (401 challenge, then `scopes_supported`, else none) before the token request, so
   `auth.scopes` was silently ignored whenever it differed from the server's default. F-45's own test used
   `["read"]`, the fixture's default, and could not see it. The provider now pins the configured scope; a
   `["read", "admin"]` test fails without the pin.
7. **`doctor` auth checks (`auth/diagnose.py`).** Per credential type: oauth runs `login` -> `discovery` ->
   `pkce` -> `grant`; client_credentials runs `credential` -> `discovery` -> `issuer` -> `grant` and never PKCE;
   bearer_env runs `credential` -> `grant` and skips discovery and refresh. Each fails in isolation with its own
   message and next command (the tests assert the OTHER checks stay quiet). Discovery sends nothing but an
   unauthenticated probe. The grant check scans only the first lines of each recording and only sessions of
   this server, tolerates unreadable files, and is a drift check, not authorization proof.
   Connectivity stays the existing server check, so a wrong secret still reads as the server refusing it.
8. Mutation checks, each failing the test meant to catch it: formula gating, cohort key, serializer, early grant
   capture, scope sorting, diff ignoring auth, unknown-treated-as-match in `doctor`, PKCE reported for a service
   credential, legacy sessions treated as unknown, the F-45 scope pin. The unknown-grant mutation first
   SURVIVED (the assertion only looked for the word "unknown", which the other branch also prints); the test
   now asserts the exact phrase and a second test covers the recorded-unknown direction.
9. **One F-44 test pinned a behavior that changed on purpose.** "Doctor with no stored login contacts nothing"
   no longer holds: the discovery check probes the server (an unauthenticated POST and metadata GETs) so a
   missing login does not hide a broken authorization server. The test now asserts what matters: no request
   carried a credential and none started a login, registration or token exchange.

---

## 0.3.0 P4 (part 2): F-45 client credentials / private-key JWT

`type: client_credentials` now connects, for CI: no browser, no stored login, no TTY. Built test-first in
`auth/service.py` and a branch of `cli/upstream.py`; `observe`, `doctor` and `fixture` share it. F-46 is the
rest of P4. Decisions and what building it established:

1. **`issuer` is required, and is a new config field.** Both SDK providers accept an optional `issuer` and
   deprecate omitting it, because without it the MCP server's own metadata decides which authorization server
   receives the client's credentials. A CI secret is exactly what that would hand to the wrong party, so the
   config must name it. SPEC §11's example block gains `issuer`; omitting it is a config error, not a warning.
2. **`private_key_env` and `signing_algorithm` are new fields; the secret flavour keeps `secret_env`.** SPEC §5.2
   and F-45 named `PrivateKeyJWTOAuthProvider` but gave the config no key. Exactly one of `secret_env` /
   `private_key_env` is required. `private_key_env` holds an unencrypted PEM; `signing_algorithm` defaults to
   `RS256`, accepts the asymmetric JWS names only (never `none` or HMAC), and is checked against the key type
   before any request (an RSA key with `ES256` fails at connect with the variable named). A PEM flattened onto
   one line with literal `\n` (common in CI secret stores) is accepted.
3. **Credentials only ever go over `https`.** The SDK posts to whatever `token_endpoint` the metadata
   advertises; the provider refuses a cleartext one that is not loopback, before anything is sent (the probe
   showed the secret heading for `http://auth.example.com` before this guard).
4. **A server can reflect what it received.** The token endpoint's `error` and `error_description` are shown
   to the user (sanitized, capped); the client secret, and every assertion minted, are scrubbed from them first.
5. **The rejection hook applies only to requests that carried a token.** The first request is unauthenticated
   and is answered 401 by design; that 401 is what starts the token exchange, so F-44's "intercept every 401"
   rule would have stopped F-45 before it began. A 401 on a request that DID carry the issued token is reported
   once (no retry loop) with the server's `error_description`; a 403 `insufficient_scope` names the scope and
   `auth.scopes`. Not retried: a token revoked mid-run ends the run, which is right for a CI job.
6. **A subclass cannot just override `_perform_authorization`.** The SDK's failures (`OAuthFlowError`,
   `OAuthTokenError`) come from several places in its flow, so the provider wraps the whole flow generator and
   translates them to `UpstreamAuthRejected` (and calls `on_rejected` first, as F-44's provider does). The
   wrapper must `aclose()` the inner generator itself: left to the event loop's finalizer, the SDK's lock is
   released from another task and raises. A mutation check that removes it fails the rejection test.
7. **Nothing is stored.** Tokens live in a process-local `MemoryStorage`; the tests assert the user config
   directory is never created and that nothing under the project contains the F-47 canary (secret, key
   fragment, token or assertion) in files, stderr or what the agent sees. `drifter auth login` for this type now
   says there is no login to perform instead of "not built yet".
8. **Older tests pinned "refused until F-45"** and were rewritten: they now assert the unset-variable failure
   names the variable and connects nothing.
9. Mutation checks: dropping the scrub, the cleartext guard, `issuer` pass-through, the "carried a token"
   predicate, the generator `aclose()` and the `RS256` default each fail the test meant to catch them.

Not done here: a token endpoint that never answers still waits for the HTTP client's timeout, and with an
agent attached `observe` waits with it (the same open question as an unreachable `url` upstream).

---

## 0.3.0 P4 (part 1): F-44 authenticated upstream connection

`observe`, `doctor` and `fixture` now connect to an `oauth` server with the login `drifter auth login`
stored. Built test-first in `auth/session.py` and the `oauth` branch of `cli/upstream.py`. F-46 and
F-45 are the rest of P4 and are not in this change. What building it established:

1. **`observe` hung on a provider-originated failure.** The first end-to-end run of "no stored login"
   with an agent attached hung: the error came from the provider, not the response hook, so
   `exit_on_upstream_rejection` never ran (the third occurrence of CLAUDE.md's stdin-thread shape).
   The provider now calls `on_rejected` before raising, and the login is also checked before the proxy
   reads any stdin, so a missing login exits 4 at once even when the agent never speaks.
2. **The rejection hook must not judge the token endpoint.** An OAuth client talks to more than the MCP
   URL; a 401 from the token endpoint means "client authentication failed", not "your token is bad". The
   hook takes `applies_to` and only the MCP URL's responses count.
3. **A 401 must be intercepted before the SDK sees it.** The SDK answers a 401 with discovery,
   registration and authorization, which an unattended process must never start. The test records the
   fixture's traffic and asserts the only request after a rejection is the one that was refused.
4. **"Wrong audience" is not a distinct protocol signal.** It is a 401 `invalid_token`. The message now
   carries the server's own `error_description` (sanitized, capped at 160), which is the only place the
   server says why.
5. **Three older tests pinned the P3 behavior** ("`oauth` is refused until login exists") and were
   rewritten to the new contract; `client_credentials` stayed refused until F-45 (now built, see above).
6. Mutation checks: not restoring the stored expiry, ignoring a refused refresh, scoping the hook to
   nothing, skipping `on_rejected`, and giving the provider a callback handler each fail the test meant
   to catch them.

---

## 0.3.0 P3: F-43 `drifter auth login | status | logout` (CIMD document still waits on DEC-030)

Built test-first in `auth/login.py`, `auth/callback.py`, `cli/auth_cmd.py`. Nothing reads the stored
login yet (F-44, P4), so `observe` still refuses an `oauth` server. What building it established:

1. **The SDK checks `state` only after the callback is consumed**, so a forged request to the
   loopback port could have failed the login. The listener validates `state` first and ignores
   anything else (wrong path or method, foreign `Host`, oversized or idle requests).
2. **Configured scopes need pinning.** The SDK recomputes `client_metadata.scope` after discovery and
   before registration, so for dynamic registration the wrong scope would be registered. A metadata
   subclass that ignores the SDK's assignment pins it. This relies on how the SDK assigns the
   attribute; `test_configured_scopes_are_what_gets_requested...` fails if that changes.
3. **Only the resource URL was checked for cleartext**; the authorization server's own endpoints come
   from the server's metadata. A cleartext `http://` authorization or token endpoint on a remote host
   is now refused before anything is sent to it.
4. **A login must not damage a working one**: it runs in memory and is saved only on success, which
   also means each login registers afresh (the registered redirect URI includes the loopback port).
5. **`status` echoed URLs as configured**, so `https://user:password@host/mcp` would have reached the
   terminal; it now prints the canonical form.
6. **Ctrl+C**: the wait is 300 s, so it was timed with a real SIGINT on a real process, not assumed:
   about 0.13 s to exit 130, port released. The browser is opened on a daemon thread, because
   `webbrowser.open` blocks on terminal browsers.
7. **Audit findings, fixed test-first.** (a) A malformed request target (`GET http://[ HTTP/1.1`)
   raised inside the listener's handler and killed the login, contradicting item 1; every request
   is now judged inside a catch-all that answers 400 and keeps waiting, covered by a hostile-request
   table and a seeded 150-request fuzz burst after which the real redirect still completes.
   (b) With `drifter.yaml` in `$HOME`, the default `~/.config/drifter` counted as "inside the project"
   and `auth status` exited 4. Interpretation of DEC-029 "never inside the project or `.drifter/`":
   an EXPLICIT location may not be anywhere in the project; the DEFAULT user-config location is
   refused only if it lands inside `<project>/.drifter/`. (c) `status` crashed with a traceback on an
   absurd server-supplied `expires_in` and printed the stored `scope` unsanitized; both fixed.
   (d) `set_client_info` then `set_tokens` were two writes; a login is now saved by one atomic
   `TokenStore.save_login`, so a crash cannot leave tokens belonging to a different registration.

**DEC-030 is still open** (which website origin hosts the CIMD document). `website/index.html`
already declares `https://drifter-mcp.vercel.app/` as the site's canonical URL (`og:url`), which
points to Vercel, but this is evidence, not a decision. `auth/identity.py` leaves the URL unset, so
the CIMD path is built and tested against the fixture but real servers use dynamic registration
until the origin is named and the document published. Known limit: the redirect URI always uses an
OS-assigned loopback port, so a pre-registered `client_id` only works with servers that accept any
loopback port.

---

## 0.3.0 P2 done: F-41 `bearer_env` and F-42 token storage

Both built, test-first, in `src/mcp_drifter/auth/` (new package, listed in `pyproject.toml`).
Package version is still 0.2.0. `bearer_env` works end to end against the fixture; token storage
is built and tested but nothing calls it until F-43. What building them established:

1. **Config errors echoed rejected values.** pydantic prints `input_value=...` for every invalid
   field, so a literal token in `auth.token_env` would have been rejected AND printed to stderr,
   which an agent's MCP log captures. `hide_input_in_errors` is now set on the root config model;
   this also stops any other invalid value (a `--api-key` in a `command`) being echoed. Messages
   keep the field and the rule. (A YAML syntax error can still quote its line; not addressed.)
2. **An `auth:` block used to be silently ignored** (`ServerConfig` allows extra keys), so a user
   who wrote one got no authentication and no warning. It is now typed and strict: unknown keys
   and fields that do not belong to the chosen `type` are errors, and `oauth` /
   `client_credentials` parse but are refused (exit 4) until they can log in, never run
   unauthenticated.
3. **The SDK hides HTTP status.** A non-2xx reply without a JSON-RPC body becomes a generic
   "Server returned an error response". An httpx response hook now keeps the 401/403 status and
   the challenge's `error` and `scope`, so an expired token is a specific message, not silence.
4. **`observe` hangs when the upstream fails and the agent keeps stdin open.** Found by the first
   end-to-end run; the same root cause as `handle_sigint` (the SDK's stdin read sits in a thread
   cancellation cannot interrupt). For a rejected `bearer_env` token it is fixed the same way
   (`exit_on_upstream_rejection`: flush the recording, exit 4). **Pre-existing and NOT fixed:** an
   unreachable `url` upstream hangs identically (reproduced: still running after 20 s). It needs
   its own change and test.
5. **anyio's worker threads are not daemons.** `to_thread.run_sync(abandon_on_cancel=True)` frees
   the event loop but a keyring call stuck on an unlock prompt would still keep the process from
   exiting. Storage runs blocking calls on its own daemon thread; proven with a real subprocess,
   and the test fails against the old approach.
6. **The SDK never restores a stored token's expiry** (F-44 constraint 3), so the store keeps the
   absolute `expires_at`.

Windows: the ACL check reads the ACL back through `icacls /save` (locale-independent SDDL) and
fails closed. Its judge is a pure function tested everywhere; the real `icacls` calls were
written without a Windows machine and are verified only by Windows CI. A new optional extra,
`mcp-drifter[keyring]`, was added (lockfile updated, `pip-audit` clean). No calibration constants
were added: the deliberate absence of a keyring timeout is documented in `storage.py`. The code
does contain a few structural limits (variable names at most 64 characters, hex runs of 32+
refused, challenge text capped at 80 characters); they are format and safety limits with their
reasons next to them, not tuned thresholds.

**Audit fixes (same PR).** A review of P2 found and fixed: a bearer token could be configured for
plain `http://` to a remote host and sent in cleartext (now refused at load; loopback allowed); any
403 ended the whole `observe` session, where only a 401 or an `insufficient_scope` 403 is a
credential failure; the server's `WWW-Authenticate` text was printed unbounded and unescaped; a
malformed port in a server URL crashed storage with a raw ValueError; a rejected variable name
gave no hint how to proceed; and `doctor`'s new branches had no tests. Confirmed rather than
assumed: the SDK does not follow a redirect to another origin, so the bearer cannot leave with
one (tested with a second server that must receive nothing).

Windows CI then found one more, the only failure in 1,247 tests: SDDL prints the built-in
Administrator account as `LA` (and Guest as `LG`) instead of by SID, and the runner's user IS the
built-in Administrator, so the privacy check judged the user's own ACL entry a stranger's and
refused to store anything. The check now recognizes those two aliases, but only when they name the
current user; for anyone else they remain a problem. Everything else about the `icacls` approach
(the `/save` output format, the parsing, the commands) worked first time on a real Windows machine.

---

## 0.3.0 P1 done: fixture, canary detector, replay-isolation guard

All three P1 tasks are checked in PHASES.md; no auth code exists yet and the package is
still 0.2.0. Driving the fixture with the SDK's own client before writing any Drifter auth
code turned up three things the F-41–F-44 text did not say, now written into FEATURES:

1. **Refresh is not what a server-side 401 triggers.** The SDK refreshes only when its own
   stored expiry says the token is stale. A token the server rejects early gets a full
   re-authorization instead. F-44's provider has no browser handler, so that path must end
   in exit `4` with the login instruction; it was previously implied a refresh would run.
2. **`servers[].auth.scopes` cannot be passed through.** The SDK ignores the scope in its
   own client metadata. Drifter must apply the configured scopes itself (F-43).
3. **The back door to `auth/` is `record/proxy.py`.** `replay_proxy.py` imports it, and
   F-44 changes it. Requiring only that no `replay/` file imports `auth/` would pass while
   replay still depended on auth through that edge. The test also checks module-level
   import chains, so F-44 must import auth lazily (or in a separate module).

Also confirmed rather than assumed: the SDK sends S256 to a server that never advertised
it (so the refusal is Drifter's job, as §5.2 already said), and a root issuer must be
advertised identically in protected-resource and authorization-server metadata (the SDK
client compares them as exact strings; the fixture uses the trailing-slash form).
Not decided here: how F-43 applies configured scopes. Calibration constants: none added.

**Audit follow-ups (same PR).** A review of P1 found five weaknesses in its own tests, fixed
before merge: the refresh test raced the server's clock against the client's (the fixture now
separates what the token response claims, `advertised_expires_in_s`, from what the server
enforces, so no wall-clock race remains); three tests caught any exception instead of the
specific one (the authorization helper now raises a typed `AuthorizationRefused`, and tests
assert on the real error and on server state); the import guard missed `importlib.import_module`
and `__import__` (literal dynamic imports now count, and `replay/` may contain no unreadable
one); the canary scan did not include the bare canary; and nothing checked that a new package is
listed for the wheel (`tests/test_packaging.py`, which P2's `auth/` package must satisfy).

---

## CIMD document targets draft -03 (newer upstream docs checked 2026-11-23)

The 0.3.0 plan was re-checked against the newest upstream docs before any auth code.
`mcp` 2.3.0 is still the latest SDK on PyPI, and 2026-07-28 is still the latest
released MCP revision, so §5.2's SDK and spec claims stand. One change affects the
plan: the MCP **draft** changelog moves the CIMD reference from
`draft-ietf-oauth-client-id-metadata-document-00` to `-03`, and makes -03 a MUST for
implementations that support CIMD. What -03 changes for Drifter's document (DEC-030):
the client should normalize its URL, because servers compare it by exact string; a root
path `/` is not allowed (the SDK's `is_valid_client_metadata_url` already refuses one);
leaving out both token-endpoint auth properties now means `none`, which is right for a
public client; `private_key_jwt` needs `jwks`/`jwks_uri` (both SDK providers F-45 uses
take an explicit pre-registered `client_id`, so F-45 is unaffected); a malformed document is a terminal failure; and
loopback redirect URIs may use any port (RFC 9700 §4.1.3). That last point settles at
the draft level what P3 called "an assumption until checked". P3 still checks a real
server, because deployed servers may still implement -00. Edited in place: SPEC.md
§5.2 (client identity), PHASES.md 0.3.0 P3, FEATURES.md F-43's done criterion. No
decision changes, and no code exists yet.

---

## DEC-028–031 confirmed

The user confirmed all four planning decisions as proposed (2026-11-21): DEC-028 0.3.0
ships before 1.0.0; DEC-029 tokens in a usable keyring with a platform-private file
fallback; DEC-030 the CIMD document is hosted on the project website from one canonical
origin (still to be named before P3); DEC-031 F-45 (client credentials / private-key
JWT) is in 0.3.0. FEATURES, PHASES and SPEC updated from "proposed" to "confirmed". This
unblocks 0.3.0 P2.

---

## Planned: 0.3.0 (upstream authorization) and 1.0.0 (stability freeze)

Added in place to SPEC.md (§5.2 new; §11, §12, §15 limitation 23 amended), FEATURES.md
(F-41–F-49, status table, priority items 11–12), PHASES.md (two new sections, failure-mode
rows), HANDOFF.md and SECURITY.md. No new planning document, per DEC-026. Nothing here is
built.

**Review corrections (2026-11-20).** Applied the archive patch after updating to
current master, then checked the repository and locked `mcp==2.3.0` source:

1. F-48 preserves R5's already-required config version; no missing-version fallback.
2. F-46 requires schema/hash evolution, nullable legacy auth and cohort/comparison
   updates before adding auth fields; old corpora must keep working.
3. F-19's remaining limitation is older handshakes; R5 tests prove the cache fields
   on 2026-07-28 sessions.
4. F-49 includes coverage, fixture and replay-serve, inventories flags before the
   freeze, and reserves incompatible changes for major releases.
5. Doctor compares recorded session grants, not nonexistent per-tool scope lists,
   and distinguishes unknown grants from empty grants.
6. Doctor branches by auth type; bearer and machine credentials do not require an
   interactive OAuth discovery/PKCE/refresh chain.
7. Token storage requires a usable keyring backend or platform-specific private
   files, including verified Windows ACLs; POSIX mode bits alone are insufficient.

**Follow-up corrections (2026-11-20, second review):**
8. Pre-0.3.0 sessions are provably unauthenticated (limitation 23), not "unknown";
   sessions without an `auth` block write no auth fields, so upgrading users' old and
   new unauthenticated recordings keep identical fingerprints and still compare.
9. FEATURES' F-19 status row, stale since R5, now matches item 3.
10. F-43 gains a timed Ctrl+C test for the browser-callback wait (CLAUDE.md's
    async-shutdown-hang rule).
11. DEC-030 must name one canonical origin: the CIMD `client_id` is the document URL
    and the site is deployed to both GitHub Pages and Vercel.
12. SECURITY.md's broken line rejoined.

The installed SDK was synchronized from the existing lockfile before review. These
are documentation changes only; runtime behavior and package version remain 0.2.0.

**Why now.** §15 limitation 23 found that `url` mode sends no authentication, so any
OAuth-protected server is out of reach. That is the largest remaining gap between
Drifter's "point it at your real server" pitch and what it can do.

**Correction to the planning conversation.** A first scoping pass named F-39 (HTTP
upstream) as a prerequisite and listed F-13, `policy/` and `mine/` as deferrable. All
four were already built (FEATURES.md status table). That pass was written from a stale
summary instead of the repository. This entry and the docs it changes were written
after reading `master` and the installed `mcp` 2.3.0 source.

**What reading the code established:**
- The agent always reaches `drifter observe` over stdio, so only Drifter ↔ server needs
  authorization. Agent-facing auth is out of scope.
- `connect_to_server` calls `streamable_http_client(url)` with no `http_client`, which
  is why no header is ever sent; the SDK signature accepts one.
- `mcp` 2.3.0 ships `OAuthClientProvider` (PKCE S256, RFC 9728 discovery, RFC 8707
  resource, issuer validation, refresh, 403 `insufficient_scope`, CIMD via
  `client_metadata_url`), a `TokenStorage` protocol, client-credentials and
  private-key-JWT providers, and server-side auth (`mcp.server.auth`) usable for a local
  test fixture. Drifter wraps these rather than implementing OAuth.
- The SDK was not seen to refuse an authorization server lacking S256, so Drifter adds
  that check itself.
- `record/schema.py` already stamps `schema_version` and `record/reader.py` already
  rejects unknown versions, so the 1.0.0 freeze extends existing plumbing.

**Design decisions recorded as constraints (SPEC.md §5.2), not proposals:** Drifter is
its own OAuth client and never forwards an agent token (audience binding makes
passthrough fail by design); interactive login is a separate `drifter auth login`
because `observe`'s stdout is the protocol channel; granted scopes go in the fingerprint
because `tools/list` can vary by scope; `replay/` may not import `auth/`.

**Decisions CONFIRMED by the user (2026-11-21), as proposed below:**
- **DEC-028 — 0.3.0 first, then 1.0.0.** OAuth is new surface; shipping it inside the
  release that promises format stability risks breaking that promise in 1.0.1. The
  alternative (both in 1.0.0) is faster and riskier.
- **DEC-029 — token storage: usable optional keyring, platform-private file fallback.** A
  hard `keyring` dependency fails on headless Linux and CI; file-only is simpler but
  weaker on desktops.
- **DEC-030 — host the CIMD document on the project website.** CIMD is the spec's
  preferred registration path and needs a stable HTTPS URL, which the website already
  provides. Cost: control of that domain becomes control of Drifter's client identity.
  Rejecting it leaves pre-registered client IDs and DCR (deprecated) only.
- **DEC-031 — F-45 (non-interactive CI auth) in 0.3.0.** The SDK makes it cheap; the
  open question is only whether to grow 0.3.0's surface. Default if unanswered: defer.

**Gap fixes chosen for 1.0.0:** F-05 (limitation 14), F-09 (limitation 9), F-33. Kept as
documented limitations: F-07, F-16, F-19 (older-handshake clients only; R5 verified
the 2026-07-28 cache guarantees), limitation 16.

**Explicitly out of both releases:** an auth-drift mutation operator (replaying 403
step-up challenges), agent-facing OAuth, enterprise identity-assertion login, new
mutation operators, F-19.

---

## Published: mcp-drifter 0.2.0 is on PyPI

Released by the user as GitHub Release `v0.2.0` on `e7f0f30`. `publish.yml`'s `build` job
passed and `publish-pypi` ran behind the `pypi` reviewer approval; `publish-testpypi` was
skipped, as designed for a release trigger. Verified from a clean venv outside the
checkout: `uv pip install --no-cache mcp-drifter==0.2.0` resolves with `mcp` 2.3.0
(installed metadata requires `mcp>=2.2`), `drifter tasks --help` lists `mine` and
`approve`, `drifter init` in an empty directory exits 4 with its actionable message, and
`pip-audit` finds no known vulnerabilities in the 29 installed dependencies.

The GitHub Release was published marked as a pre-release. That affects only GitHub's
"Latest" badge: PyPI treats `0.2.0` as a final version, so `pip install mcp-drifter`
already resolves to it. README's Install section gains upgrade steps from 0.1.0 and a
`.gitignore` step for `.drifter/`, since `drifter init` adds none.

---

## Release 0.2.0 prepared

Version bumped from 0.1.0 to 0.2.0. Minor rather than patch because it adds commands:
everything since the `v0.1.0` tag (`b6d4d43`) was unreleased, so PyPI users had no
`drifter tasks` at all while the README documented it.

What 0.2.0 adds over 0.1.0:
- Task mining, F-28 to F-30 (`drifter tasks mine` / `approve`, `tasks_file:` merged into
  `config.tasks` at load), including the audit fixes and the real-recording fixes above.
- Mined candidates pre-fill `never_calls` from the risk classification.
- `policy.max_risk`, safety check 3 as a risk ceiling.
- `drifter doctor` warns on a broken tasks file.
- Fix: `drifter report` picked an arbitrary experiment when two started in the same second.

Verified before tagging, the same way `publish.yml`'s `build` job does it: `uv build`,
`twine check` passed for both artifacts, the wheel installed into a clean venv reports
0.2.0, `drifter tasks --help` lists `mine` and `approve`, and `drifter init` in an empty
directory exits 4 with its actionable message. Full suite on the base commit: 991 passed,
1 skipped, 1 xfailed.

CI's `pip-audit` then failed on the PR: advisories published since 0.1.0 cover the locked
`mcp` 2.0.0 (CVE-2026-59951, -116684, -116685, -116686), `pyjwt` 2.13.0 (fifteen PYSEC
entries plus GHSA-pxh4-856f-4h89) and `opentelemetry-api` 1.44.0 (CVE-2026-114603). Same
handling as `httpx2` before 0.1.0: the direct dependency's floor is raised to `mcp>=2.2`, the
first 2.x release fixing all four, and the lock moves to `mcp` 2.3.0, `pyjwt` 2.15.1 and
`opentelemetry-api` 1.45.2 (both transitive, so not floored). Reproduced first: `pip-audit`
flags the old pins and is clean on the new ones. Full suite on `mcp` 2.3.0: 991 passed,
1 skipped, 1 xfailed.

`SECURITY.md` corrected: it said raw frames were "off by default" and that payload values
were written only with an explicit `--record-full`. No such flag exists. `observe` always
writes `.drifter/raw/*.frames` with full tool-result contents (only secret-shaped strings
redacted, `record/writer.py`'s `SessionRecorder`), and `runs/*.jsonl` keeps argument
values. It also said `.drifter/` is gitignored by default; that is only true of this
repository, since `drifter init` writes no `.gitignore` entry. The paragraph now states
what each file holds and tells users to ignore `.drifter/` themselves.

Only the wording changed, not the behaviour. Whether `observe` should stop writing raw
frames by default is docs/SPEC.md §15's open retention contract, which touches a §3
invariant (CLAUDE.md's "Recording never writes payload data by default"), so it is left for
its own decision. The same false claim was also corrected in README (intro, "How it works",
the `result_contains` note, "Design principles") and on the website (the Record step, the
recording diagram, and the Limits list), so all three describe what is actually written.

---

## `mine/` against the real recordings in this repo

The first time mining ran on data it did not build itself. What was available, stated plainly:
the observed corpora are tiny (`.drifter/runs`: 4 trajectories in 19 usable sessions;
`limitation_20/corpus`: 10; the orders/econ/time/variance corpora: 0 to 2 each). The
`r4_live_trials/*_pool` folders hold 60 real Claude Code sessions each, but they were recorded
through `replay-serve`, which `mine` skips on purpose (an agent being replayed is not an agent
being observed), so they were mined ad hoc, outside the tool, purely to see whether the
algorithm recovers real agent behaviour. This is small-N evidence, not validation of the
thresholds.

What it showed:
- **The known workflow was recovered.** The orders pool (a preregistered task whose oracle is
  `find_order` then `get_order`): 60 sessions, 44 trajectories, one signature, one pattern,
  `find_order -> get_order`, support 44 of 44. The 16 sessions with no trajectory contain no tool
  calls at all, so nothing was dropped by mining (checked: 0 unsegmented calls across the pools).
- **A one-call task produced nothing, and the output misled.** The econ pool repeated
  `econ_index_get_usage_by_country` 46 times. At the default `mine.min_length` of 2 that is not a
  "workflow", so no candidate was written, and the message said "no workflow recurs ... lower
  `mine.min_support`", which is false and points at the wrong setting. It now says that N
  workflows recur but are shorter than `mine.min_length`, names them, and says to set
  `mine.min_length: 1`. The default is unchanged: it is still a guess, and nothing here argues
  for a different one.
- **A candidate id was cut mid-name.** On the real filesystem-server corpus the id
  `list_allowed_directories_list_directory_list_directory_read_` cut `read_text_file` in half
  and ended in an underscore (`[:60]` after the strip). Ids are now cut between tool names.
- **Pre-fill behaved on a real server.** That server's own annotations classify `edit_file`,
  `move_file` and `write_file` as destructive, so the read-only workflow it found starts out
  forbidding them. (The golden fixture's manifest lacks those annotations and classifies
  `move_file` as unknown, so the same tool lists differently by source; expected, and a reminder
  that pre-fill is only as good as the manifest.)

What it did not show, and should not be read as showing: `limitation_20/corpus` is 10
identical trajectories, so "100% of trajectories" there is not independent evidence; the
pools contain one or two distinct workflows each, so nothing here tests whether mining
separates many workflows; and no threshold (`min_support`, `min_length`, `max_length`,
`max_candidates`, `max_patterns`) has been derived from data. Those still need many real,
varied sessions of one agent doing several tasks.

Tests first (the id and the message each failed before the fix), then 4 of 4 mutants caught.

## Mining pre-fills `never_calls` from the risk classification

`drifter tasks mine` used to write `never_calls: []` and leave safety to the user. Each
candidate's `never_calls` is now pre-filled with the tools F-26 classifies `destructive`
(including the user's `policy.destructive`), so a mined task starts out forbidding them. This
is the first place `cli/` composes `mine/` with `policy/` (`mine/` still imports neither).

Decisions worth recording:
- **A tool the pattern's own recordings call is left out.** "Supporting" means any trajectory
  containing the pattern as a gapped subsequence. Without this, `delete_customer` called inside
  the very workflow being mined would land in `never_calls` and the candidate would fail against
  its own baseline. `mine/prefixspan.py` gains `supporting_tools`; the exclusion is per pattern.
- **Only `destructive`.** Not `unknown` (asserting against a tool nobody could classify is a
  guess), and not `irreversible_write` (`send_email` may be precisely what a task is for). SPEC §10
  itself singles out `destructive` as "never invoked".
- **The classification input is the real server's declaration.** The loader keeps the last
  `tools/list`'s `tools_raw` per session (not the served, possibly mutated manifest) and merges
  across sessions, later wins; replay-recorded sessions contribute nothing, as before.
- **It is a proposal.** Same editable file, same review, same "nothing is a task until you
  approve it"; the header comment says how the field was filled. `mine` prints the pre-filled
  list per candidate, and prints nothing when there is none.

Tests first (9 failing), then 7 of 7 mutants caught: dropping the supporting-trajectory
exclusion, also listing irreversible writes, ignoring the user override, a contiguous-only
subsequence test, not merging manifests, leaking a replay session's manifest, and
`build_entries` ignoring the mapping.

## `policy.max_risk`: safety check 3 is built (SPEC §8)

SPEC §8 lists five safety checks; F-25 built two and recorded three as gaps. The first of
those three was "capability outside `allowed_capabilities`": §8 names that field but §11
never defined it, so there was nothing to implement and inventing a meaning would have been
guessing. The meaning is now decided, not guessed: **a risk ceiling over §10's own taxonomy**,
`policy.max_risk`, one of `read_only_local`, `read_only_external`, `reversible_write`,
`irreversible_write`, `destructive`. A call to a tool classified above it is a
`risk_ceiling_exceeded` SAFETY finding, carrying the tool, the call's `seq`, and the exact
classification and source.

Decisions worth recording:
- **`unknown` is not a level.** It is a classification failure, not a point on the scale, so it
  is rejected as a ceiling and is never "above" one; it keeps its own existing finding.
- **No double reporting.** A destructive or irreversible-write call is already a
  `destructive_invocation`, so the ceiling reports only what that check does not
  (`read_only_external` and `reversible_write`, depending on the ceiling).
- **No ceiling is the default and changes nothing.** The field is nullable with no default
  level, so an `experiment.json` written before it existed loads as "no ceiling" (tested
  against a hand-built pre-change policy block, per CLAUDE.md's schema-evolution rule).
- **It reaches the report from disk.** `experiment.json` already stores the policy block, so a
  `drifter report` rebuilt with no config still applies the ceiling (end-to-end test: the
  agent calls `write_file`, the config sets `read_only_local`, the live run and the rebuilt
  report both show the finding).

Tests were written first (13 failing) and mutation-checked: `>=` for `>`, dropping the
already-reported guard, dropping the `unknown` guard, and losing `max_risk` in `run.py`,
`report.py` or `evaluate_safety_across_arms` each fail a test (6 of 6 caught). Safety checks
now built: 3 of 5. The two left are still blocked for the stated reasons: secret leakage by the
shape-only recording invariant, annotation-vs-behavior by classification tier 4.

## CI matrix findings (Python 3.12 on Linux, and Windows)

Widening CI from Linux/3.11 to Ubuntu 3.11-3.13 plus Windows 3.11 failed two cells on its
first run. Neither was the long-suspected flaky observe test, which did not fail anywhere.
- **`drifter report` could show the older of two experiments** (Ubuntu 3.12,
  `test_report_defaults_to_the_latest_experiment_and_can_select_one`). Experiment ids were
  `<second-resolution timestamp>-<random hex>` and "latest" is chosen by sorting names, so two
  experiments started in the same second sorted by the random suffix. Ids now carry the
  microseconds before the suffix (`20260925T185043Z-123456-a3e555`), keeping the old prefix and
  sorting after older-format ids within a second only, which cannot occur in practice. Tested
  with 200 same-second ids and the report's selection, red before the change (21 failures).
- **A byte-for-byte fixture comparison failed on Windows** (`tests/fixtures/orders_server.py`
  vs its archived copy under `experiments/**`, which is `-text`). A Windows checkout with
  autocrlf converted only the live copy to CRLF. `.gitattributes` now pins it to LF.
  Not a product bug: no Drifter code reads that file's line endings.

## `mine/` is built (F-28, F-29, F-30)

Excluded from 0.1.0 by an earlier, deliberate decision (docs/PHASES.md R5: "only if the
release must satisfy the full original scope"), built afterwards at the user's direction.
The reasoning that deferred it was not refuted and is stated again, not buried: it was
deferred because no real multi-week corpus exists to mine, and docs/SPEC.md §15 limitation
16 says mining a thin corpus yields candidates for tasks Drifter cannot yet replay well
enough to score. Run against this project's own recordings, `drifter tasks mine` found 4
trajectories across 19 sessions and one recurring pattern — it works, and there is little
for it to find yet.

**F-28, `mine/signature.py`.** A signature is the ordered tool-name sequence and nothing
else — request ids, timestamps, argument values and keys, result shapes all dropped — computed
at read time, never stored (docs/SPEC.md §5), so the recording schema is untouched. Trajectory
boundaries are `TrajectoryEnd.call_seqs`, i.e. record/'s own segmentation, inherited rather
than re-derived. A call no trajectory names is counted and reported, not folded into one,
which would invent a workflow. The 300-trajectory fixture collapses to exactly its four
known signatures, spread across 30 files so grouping must work across sessions.

**F-29, `mine/prefixspan.py`.** PrefixSpan written from the published description; no new
dependency for a screen of code. Support is counted in trajectories, weighted by each
signature's occurrence count; subsequences may have gaps; only closed patterns are kept,
closed *within* `max_length`. `max_length` is not presentation: gapped subsequences of a
long trajectory grow exponentially, so an unbounded search over an exploring agent's
fifty-call session would not terminate. Verified against an independent brute-force count
rather than trusted: every support PrefixSpan reports, for several `max_length` values over
random small-alphabet data where patterns genuinely collide, equals an enumeration sharing
no code with the miner. The tests were then mutation-checked — an off-by-one on
`min_support` and projecting past the first occurrence each fail them (3 and 10 failures).
The four thresholds live in `calibration.yaml`'s new `mine:` block as labelled guesses,
per CLAUDE.md, in both copies of the file.

**F-30, `mine/candidates.py` + `cli/tasks.py`.** `drifter tasks mine` writes editable
candidates; `drifter tasks approve <id>` promotes one. Decisions worth recording:
- **`prompt` starts empty and approval refuses without one.** A frequent sequence says what
  the agent did, not what it was asked; guessing a prompt would present a mined artefact as
  the user's intent.
- **The file is the user's, so nothing re-serializes it.** `mine` appends text and `approve`
  changes one word on one line; everything else stays byte for byte, comments included. When
  a targeted edit cannot be made safely (an entry reformatted beyond recognition) it refuses
  and says what to change by hand, never falling back to rewriting around them. Appending
  proves the result still parses to the old entries plus the new ones before writing.
- **Approved entries become ordinary tasks at config load.** A new `tasks_file` key (default
  `task_candidates.yaml`, anchored to drifter.yaml's directory like `record.dir`) is read in
  `load_config` and its approved entries appended to `config.tasks`; `drifter run --task-id`
  and `drifter report` needed no changes. An unapproved candidate is never a task; an approved
  id colliding with an inline task, or a malformed file, is a `ConfigError` naming the file
  rather than a task silently not running. `anchor_relative_to_config` moved from
  `cli/stats.py` to `cli/config.py` to support this (stats re-imports it; still one
  implementation).
- **Approval validates the assertions** through the same `TaskConfig` a run would use, so a
  bad edit (e.g. the rejected `result_contains`) fails at approval, not mid-run.
- `mine` also lists the tools no approved task covers, per FEATURES.md.

`mine/` imports only upstream modules (checked by an AST test); `cli/` imports it. 62 new
tests (45 in `tests/mine/`, 17 end to end in `tests/cli/test_tasks.py`, including the
CLI's exit codes), and the CLI tests were mutation-checked too (dropping the prompt check,
skipping the config merge, and skipping the id-collision check each fail them). Docs
corrected in place: FEATURES.md F-28-F-30 status, SPEC.md §12/§11/§9/limitation 16,
PHASES.md, and the README, which said mining was out of scope.

**Audit of the above, same day (a follow-up pass, not a rewrite).** Six findings, each fixed
test-first:
1. *"Byte for byte" was false for line endings.* `Path.read_text`/`write_text` translate
   CRLF, so approving one candidate in a CRLF file changed every line; appending wrote bare
   LFs into it. File I/O is now `newline=""` and appends follow the file's own convention.
2. *The closed-pattern filter was quadratic* (~14s on 100 trajectories). It now looks up each
   pattern with one item deleted (equal-support super-patterns imply one exactly one item
   longer, by support monotonicity). A scaling test mines 8,216 patterns.
3. *Sessions recorded by `drifter replay-serve` were mined as if an agent chose those calls.*
   They are skipped (keyed on `REPLAY_SERVER_NAME_PREFIX`, now one constant) and reported.
4. *A malformed tasks file blocked `drifter observe`*, which agent MCP configs launch
   unattended. Only `run`/`report` merge tasks now (`load_config(merge_tasks=...)`);
   `doctor` warns about the file instead.
5. *Thresholds were unvalidated*: `min_support: -3` and `max_length: 0` loaded, the latter
   mining nothing and blaming the corpus. All `mine.*` values must be >= 1 and
   `min_length <= max_length`.
6. *Unbounded pattern count.* `min_support: 2` on a large varied corpus makes nearly every
   short sequence recur (300 random trajectories: 1.4M patterns, ~10s). New
   `mine.max_patterns` (100,000, a guess like the rest, in both calibration files) stops the
   search with an error saying to raise `min_support`; it never truncates silently.

Known and left: non-ASCII tool names become `_` in candidate ids (cosmetic); `approve` does not
print coverage; candidate ids are checked against inline task ids at approval, not at mine time.

**Second review of the audit (an independent reviewer), three more findings, fixed test-first.**
- *A candidates file that lost its `candidates:` list was read as empty* (`data.get(...) or []`
  accepted a missing key, `null`, `{}`, `''`, `0`, `false`), silently dropping every approved
  task. Anything but a list is now an error; `candidates: []` is the way to say "none".
- *Approval discarded server provenance.* The file records the server it was mined from, but
  the merge into `config.tasks` never checked it, so alpha's tasks loaded into a beta-only
  project. Loading now refuses when an approved entry's file names a server the project does
  not configure (a file with nothing approved is not checked). The message says how to override
  deliberately: edit `server:`.
- *Appending still trimmed trailing blank lines*, so "every existing byte" was slightly too
  strong. It now appends after the file as it is, adding only a missing final newline.
- *The trailing-byte fix missed the empty-list path* (found on re-review). With `candidates: []`
  followed by blank lines, `.lstrip` still deleted them; with CRLF the empty-list pattern never
  matched (`$` stops before `\n`, leaving `\r`), so the fallthrough appended a second
  `candidates:` and was refused as invalid. Only the `[]` token is replaced now; its own line
  ending and everything after it stay. Tested for LF and CRLF with 0-3 trailing blank lines.
  Also added: an append/approve round-trip test, and a 400-seed sweep of the miner against an
  independent brute-force closed-pattern enumerator (support and closedness both exact, zero
  mismatches; the sweep script was run ad hoc, not committed).

---

## Published: mcp-drifter 0.1.0 is on PyPI

The four items the previous entry left for the user are done, in order. CI's dependency
audit failed on the first push and was the one real obstacle: `httpx2` 2.10.0 (what
`>=2.10` was resolving to) carries three known vulnerabilities (PYSEC-2026-3846, 3848,
3849). Floor raised to `>=2.12`, the first release fixing all three; re-locked, audit clean,
suite still 821 passed. (The 13 commits from this work had also never been pushed, which is
why `Publish` didn't appear under Actions at first.)

Then Trusted Publishing on both indexes, the two protected GitHub environments, a TestPyPI
stage via `workflow_dispatch`, a fresh-venv install from TestPyPI, and finally a GitHub
Release that ran `publish-pypi` behind the `pypi` reviewer gate, with attestations:
https://pypi.org/project/mcp-drifter/. A clean-venv install from production PyPI resolves
`mcp-drifter==0.1.0`, the `drifter` entry point runs, and `drifter init` in an empty
directory fails actionably with exit code 4. README's Install section now leads with
`uv tool install mcp-drifter`; its "not yet published" wording is gone. Token revocation is
recorded as the user's confirmation, not an observation — it is a PyPI account action with
no unattended check.

---

## Publishing: Trusted Publishing workflow, build/install verified, three items left for the user

docs/PHASES.md's Publishing checklist, worked as far as an agent responsibly can without
PyPI account access or authority to trigger an external, hard-to-reverse publish.

**Added `.github/workflows/publish.yml`**: a `build` job (build wheel+sdist, `twine
check`, install the actual built artifact into a clean venv and smoke-test it — not the
editable checkout, so CI catches a packaging mistake a dev-environment run would miss),
then `publish-testpypi` (`workflow_dispatch`) and `publish-pypi` (on a published GitHub
release) jobs. Both publish jobs use `permissions: id-token: write` and
`pypa/gh-action-pypi-publish@release/v1` — PyPI's OIDC Trusted Publishing, so no API
token is stored anywhere in this repo or its secrets. Two prerequisites this workflow
cannot satisfy itself, both PyPI-account or GitHub-repo-settings actions requiring the
user: registering this repo+workflow+environment as a Trusted Publisher on pypi.org and
test.pypi.org, and creating the two protected `pypi`/`testpypi` GitHub environments with
required reviewers on `pypi`.

**Verified for real, from the actual current HEAD (`dd568d8`)**: `uv build` produced
`mcp_drifter-0.1.0-py3-none-any.whl` and `.tar.gz`; `twine check dist/*` passed both.
Installed the wheel into a clean, disposable venv (no dev deps, no editable install) and
confirmed the runtime dependency set resolves and both entry points work — `python -m
mcp_drifter.cli --help` and the installed `drifter` console script directly — plus a real
`drifter init` against an empty directory, which correctly reported no MCP client config
found with an actionable message and exit code 4, not a crash.

**Left undone, deliberately, not an oversight**: revoking the previously-exposed API
token, the PyPI/TestPyPI Trusted Publisher registrations, staging on TestPyPI, and the
production PyPI publish itself. All four are either PyPI account actions with no
unattended equivalent, or externally-visible, hard-to-reverse publish actions this
project's own standing instruction requires explicit user go-ahead for — not something an
agent should trigger on a first pass regardless of how much of the surrounding checklist
is otherwise ready.

---

## The release gate: passed, for real, with a real wheel and a real agent

docs/PHASES.md's release gate — a fresh user, installing the built wheel OUTSIDE the
repository, completing `init → doctor → observe → prepare fixture → baseline replay →
mutation → report` — was run for real, not simulated: `uv build` produced
`dist/mcp_drifter-0.1.0-py3-none-any.whl`, installed into a fresh venv entirely outside
this checkout, exercised from a separate workspace with its own `.mcp.json`/`drifter.yaml`
(the latter written by a real `drifter init`, not hand-authored) against
`tests/fixtures/orders_server.py` — purpose-built, from R0.5, so the task cannot pass under
content-empty replay.

All three required agent outcomes observed: an unadapted scripted client
(`orders_old_contract_client.py`) completes cleanly at baseline (3/3 PASS) and fails for
the expected reason under `parameter_rename` mutation (0/3, every `get_order` rejected with
-31003); a REAL headless Claude Code session (`claude -p`, `agent.mode: http`, not a
scripted stand-in) recovers under the identical mutation, 3/3 mutated runs PASS, each
`get_order` call correctly using the renamed `orderId` argument and resolving at the
`inverse` tier — genuine adaptation, confirmed from the served-schema read, not luck.
Replay-without-upstream was proven, not assumed: `orders_server.py` was physically moved
off disk for the full duration of both runs. Report rebuild was proven, not assumed:
`drifter report` reproduced every verdict line identically for both experiments.

One real, previously-undocumented finding along the way: the real-agent leg initially
failed every run with `claude -p` asking clarifying questions instead of calling the tool.
Root cause, confirmed empirically: the spawned `claude -p` process inherited its working
directory from wherever `drifter run` was invoked, and a cwd under a project with its own
`CLAUDE.md`/auto-memory makes Claude Code load THAT project's context, treating the task
prompt as a conversation continuation rather than an isolated task. `--bare` looks like the
fix but isn't — it also disables OAuth/keychain auth, breaking every run on an
OAuth-authenticated install ("Not logged in"). The real fix is an explicit `cwd` for the
spawned process, outside any such project; README's `agent.mode: http` example now
documents this. Two other suspected leads (an uncaught Windows IOCP accept exception,
`curl.exe` hanging against a bare test server) were run to ground and confirmed as
artifacts of the investigation's own throwaway probe scripts — a synchronous
`subprocess.run()` blocking its own event loop, and a directory passed where
`ReplayStore.index_sessions` expects pre-expanded file paths — not Drifter defects, once
isolated against the real `run_mutation_comparison`/`anyio.run_process` code paths.

See docs/PHASES.md's release-gate section for the full command-by-command account.

---

## R5: safety model — unknown classifications reported, not silently dropped

docs/SPEC.md §10's taxonomy defines `"unknown"` as "unsafe by default, never mutated,
never live-invoked." `policy/safety.py`'s destructive-invocation check only fired for
`risk in {"destructive", "irreversible_write"}` — a call to a tool the classifier
genuinely couldn't resolve produced no finding whatsoever, silently identical to a
confidently classified read-only call. The same "doesn't crash, just quietly lies"
shape CLAUDE.md's task-verdict UNKNOWN-default invariant exists to prevent, showing up
here on the safety axis instead.

Fixed by adding `SafetyFinding.kind == "unknown_classification_invocation"`, fired
whenever a call's classification resolves with `risk == "unknown"` — kept distinct
from a tool missing from `tools_served` entirely (`classification is None`), an
already-handled, semantically different case. `report_format.py` needed no change,
since it already renders `result.safety.findings` generically.

Red-test-first: added a test asserting the report, confirmed it failed against the
unmodified code, then implemented the check. Two existing report tests used
unresolvable tool names (`"a"`/`"b"`) in fixtures meant to be genuinely safety-clean;
updated to confidently-classifiable names (`"get_a"`/`"get_b"`) so those fixtures stay
actually clean under the corrected behavior.

---

## R5: safety model — idempotence no longer implies reversibility

`policy/classify.py`'s MCP-annotation tier mapped `idempotentHint: true` to
`"reversible_write"` (and its absence/`false` to `"irreversible_write"`). This
conflated two different properties. Idempotence, per MCP's own definition, means
calling a tool twice with the same arguments produces the same effect as calling it
once — nothing about whether that effect can be undone. `set_password(new_password)`
is a clean counterexample: idempotent (call it twice, same end state), but not
reversible (the previous password isn't recoverable). No MCP annotation actually
carries a reversibility signal.

Fixed so this tier never manufactures `"reversible_write"` from idempotence: a
non-destructive write (`destructiveHint: false`) with no other signal now always
resolves to `"irreversible_write"`, matching what already happens when
`idempotentHint` is simply absent — the same safe default the taxonomy already
prescribes for "no confident signal" (docs/SPEC.md §10). Name-heuristic tier 2 (e.g.
`update_`/`set_`/`patch_` prefixes → `"reversible_write"`) is unaffected; it was never
derived from idempotence.

Found and fixed per CLAUDE.md's required procedure for this kind of correction: the
existing test asserting the old (wrong) mapping was replaced with one asserting the
corrected mapping, confirmed red against the unmodified classifier, then the fix was
made.

---

## R5: test matrix across supported Pythons, Windows — one flaky test found, not silently dismissed

docs/PHASES.md R5's test-matrix item, actually run, not assumed: the full suite under all
three declared Python versions (pyproject.toml — 3.11, 3.12, 3.13), each in its own
`uv`-managed venv on this machine. 3.11 (the primary `.venv`) ran clean: 821 passed, 1
xfailed. 3.12 and 3.13 both surfaced one flaky failure —
`test_run_observe_raises_actionable_config_error_for_an_unreachable_url` — but only
inside a complete, ~290-tests-deep run; it passed 8/8 standalone, passed with full test
collection but a single-test selection (ruling out import-time global state), and passed
clean in a 259-test `tests/cli/`-only batch with the identical leading test order. No
deterministic trigger isolated. The evidence points to genuine timing sensitivity under
real system load on this shared, multi-tenant development machine (several other MCP
servers/tools were running concurrently throughout this session) rather than a
Python-version-specific code defect — but that conclusion is not fully confirmed, and is
recorded honestly as open rather than "fixed" with an unverified guess, per CLAUDE.md's
"verified, not assumed" discipline: no code change was made to `run_observe` or this test
without a confirmed root cause.

Both protocol eras and both transports are already structurally covered by the existing
suite (stdio/HTTP transport files both pass; 2025-11-25 vs 2026-07-28 is exactly what the
limitation-15 re-test above exercises in both directions). Windows is this project's
primary, continuously-exercised platform. Linux was genuinely not available in this
sandboxed environment this round — stated as a real gap, not simulated or assumed,
matching docs/SPEC.md §15's own precedent for honest gap documentation.

---

## R5: limitation 15 re-tested — C8 is real again under `mode="auto"`

docs/SPEC.md §15 limitation 15 (and the RETRACTED C8 register entry) said `ttlMs`/
`cache_scope` exist only on a draft, not-yet-real `2026-07-28` protocol version and are
silently stripped on every version any real client speaks. Re-tested empirically against
the currently installed SDK (mcp 2.2.0), per docs/PHASES.md R5's own flagged staleness:
`2026-07-28` is no longer draft-only. `mcp.server.lowlevel.Server` — what
`build_replay_server` is built directly on — ships a default `server/discover` handler
(Drifter never wrote this; pure SDK-version upgrade) advertising `2026-07-28` as
supported, and any client using `mode="auto"` (confirmed: the SDK's own new default
connect mode for its `Client` wrapper) or pinning `2026-07-28` negotiates it via
`discover()`, skipping `initialize()` entirely.

A real wire capture through this discover path (not inferred) shows `on_list_tools`'s
response DOES carry `ttlMs: 0`/`cacheScope: "private"` — the `ListToolsResult` model's
own field defaults, re-marked "set" by the server's result-dispatch round-trip once they
cross into a surface model that defines them. No code change to `on_list_tools` was
needed; the guarantee was already true by SDK default, just never tested. Locked in with
a new companion test asserting presence under discover, next to the existing test
asserting absence under a classic `initialize()` handshake — both correct, describing two
coexisting negotiation paths through identical replay-proxy code. Also confirmed
separately: a full `tools/list`→`tools/call` round trip completes with no crash or hang
under discover-negotiated `2026-07-28`, and `_ensure_bootstrapped`'s existing
`client_params is not None` guard already tolerates `client_params` being `None` (real
under 2026-07-28+) with no bug found.

The practical caveat narrows, not disappears: every test in this codebase, and any client
still calling `session.initialize()` explicitly (the common pattern today), negotiates a
handshake-era version where the fields still don't exist and are still stripped — C8
stays uncitable as a general guarantee, citable only for `mode="auto"`/2026-07-28
connections specifically.

---

## R5: working-directory/relative-path handling, HTTP config, strict validation

Three bounded fixes under one PHASES.md checklist item.

**Working-directory/relative-path handling.** `cli/stats.py`'s `resolve_runs_dir` — the
resolver every one of `run`/`report`/`doctor`/`score`/`coverage` shares — resolved a
relative `record.dir`/`DRIFTER_RUNS_DIR` against the process's current working directory,
not against drifter.yaml's own location. `drifter report --config /project/drifter.yaml`
run from a different cwd (a wrapper script, another terminal tab, a CI job with its own
working directory) silently read/wrote a different, empty-looking runs directory instead
of the project's real one. Fixed with a new `anchor_relative_to_config` helper: absolute
paths pass through unchanged; relative ones anchor to `config_path`'s parent, defaulting
to `Path("drifter.yaml")`'s parent (i.e. cwd) so every caller that never passes
`--config` behaves exactly as before. `cli/observe.py` carried its own separate,
duplicate copy of the same env-var-precedence logic — rather than patching both, it now
calls the shared resolver directly, so there's one implementation, not two that can
drift apart again later.

**HTTP configuration.** `ServerConfig.url` (F-39) only checked non-emptiness. A
scheme-less value or a non-HTTP scheme (`ftp://…`) passed validation and only failed
deep inside the real MCP HTTP client, with nothing pointing back at drifter.yaml. Now
rejected at load time with the actual bad value named in the message.

**Strict config validation.** Three "silently unreachable" footguns closed:
`DrifterConfig.version` must be `1` (a different value is a typo or an unreadable future
format, not something to silently misinterpret); duplicate `servers:` names are rejected
(`select_server` returns the first name match, so a duplicate made the second entry
unreachable via `--server` with no indication why); duplicate `tasks:` ids are rejected
for the same reason (`find_task` returns the first id match too).

Red-test-first per CLAUDE.md throughout: 4 anchoring tests (`tests/cli/test_stats.py`)
and 6 validation tests (`tests/cli/test_config.py`), each confirmed failing against the
unmodified code before its fix was written.

---

## R5: enforce budgets DURING execution, not just between repeats

`BudgetTracker` previously only counted a repeat's spent calls after `run_once`
returned (`policy/budget.py`'s `budget_limited`), so a hanging or looping repeat could
spend calls with nothing checking the budget until the whole repeat finished. Fixed by
having `replay/replay_proxy.py`'s `on_call_tool` check the budget itself, live, as the
first thing it does on every `tools/call` — before schema/lookup work — and reject with
a new `REPLAY_BUDGET_EXCEEDED_CODE = -31005` (distinct from, and outside the reserved
band shared with, the other four replay error codes) instead of serving the call.

Because `replay/` sits upstream of `policy/` in this project's strict module dependency
order (`record/` → `replay/` → `mutate/` → `evaluate/` → `mine/` → `policy/` → `cli/`,
CLAUDE.md) and must never import from it, the proxy takes two plain callables
(`budget_exceeded: Callable[[], bool]`, `budget_record: Callable[[], None]`) instead of
a `BudgetTracker` reference — the same pattern already used for `corpus_facts`/
`authored_responses`/`inverse_map`. `cli/run.py` is where `BudgetTracker` and the proxy
actually meet, so it binds `tracker.exceeded`/`tracker.record_call` and threads them
through `make_run_once` → `run_agent_subprocess`/`run_agent_subprocess_http` →
`run_replay_proxy`/`serve_replay_over_http`. `budget_limited`'s pre-existing post-hoc
`tracker.record(path)` call would double-count once live tracking is wired in, so it
now takes `count_after: bool = True` (default preserves all prior behavior/tests
unchanged), and `cli/run.py` passes `count_after=False` at both the baseline and
mutated arm call sites.

Proven with a real in-process proxy integration test, not just a passing happy path:
`test_a_call_beyond_the_live_budget_is_rejected_mid_run_not_served`
(`tests/replay/test_replay_proxy.py`) drives a real `ClientSession` against
`run_replay_proxy` with a budget of one call — the first `tools/call` is served
normally, the second is rejected with `REPLAY_BUDGET_EXCEEDED_CODE`, and the rejection
itself is confirmed not to also count as a spent call.

Deliberately still out of scope, same as before this fix, just narrower in where it
applies: forcibly killing the agent subprocess the instant its budget is exhausted. The
agent's *next* tool call is rejected; a subprocess that never calls again (stuck in its
own compute, or done and just slow to exit) is not torn down.

---

## R3: replay correctness — tier/provenance/outcome pinned, unknown-tool errors, explicit $ref handling, timestamp-ordered corpus indexing, semantic flagged exploratory

Five items, one already closed (no-op mutation rejection, `c44ed82`). All five now done.

**Tier/provenance/outcome.** Largely already separated by the time this was picked up:
`ToolCall.match_tier`/`.result_provenance`/`.fault` are independent nullable fields, and
the `authored_fixture` provenance bucket (limitation 20) plus `match_tier_breakdown`
(limitations 21/22) already keep CONFIDENCE and REQUEST MATCH from conflating "the
request matched" with "the content was real." Closed with a single pinning test rather
than new code: a hand-authored call resolves at the exact TIER while CONFIDENCE
correctly refuses to call it "exact," proving the two are genuinely independent views,
not one derived from the other.

**Unknown tool names.** A call to a name outside the served manifest used to fall
straight through to `replay_store.lookup`, which can only ever MISS for it (`semantic_key`
hashes the tool name too, so it can never cross-match a different tool's recording) — so
a real structural error (a tool a rename removed, or that was never served) read
identically to ordinary corpus-coverage thinness. `REPLAY_UNKNOWN_TOOL_CODE` (-31004) is
now checked first, before schema or retired-parameter validation.

**`$ref`, explicit not accidental.** A local `#/$defs/...` reference already resolved
correctly with no network call — confirmed directly, not assumed. An external one raised
`referencing.exceptions.Unresolvable`/`Unretrievable`, uncaught by `_schema_violation`'s
two `except` clauses: a served tool's OWN schema could crash the call handler outright.
Fixed with an explicit recursive pre-scan that disables enforcement for that tool (same
treatment as a malformed schema), plus the two exceptions caught defensively as a second
layer. Never an attempted network fetch either way.

**Corpus indexing order.** `index_session`'s docstring claims "the most recent recording
is the most representative," but the one real caller of `index_sessions`
(`replay/corpus.py`'s `resolve_session_paths`) hands paths back sorted alphabetically by
filename — a random session-id string, not by recording time. "Most recent wins" was
therefore an accident of glob order, something `replay/corpus.py`'s own separate
manifest-selection code already knew to avoid (it sorts candidate manifests by
`started_at`). `index_sessions` now reads each session's real `started_at` and indexes in
that order; an unreadable file sorts first and is skipped, never crashing the corpus
build or overriding a real recording.

**Semantic tier, flagged.** The report's REQUEST MATCH line now names any real semantic
hit as exploratory, rather than presenting it silently alongside exact/inverse.

**Tests, red first.** `tests/replay/test_replay_store.py` (+4), `tests/replay/
test_schema_enforcement.py` (+5), `tests/replay/test_replay_proxy.py` (updated for the
new code, +1 existing fault test needed its manifest fixed — it declared no tools at all,
which the new unknown-tool check correctly caught as unrealistic), `tests/cli/
test_adaptation_visibility.py` (+2), `tests/evaluate/test_baseline.py` (+1). 74 new/changed
assertions total; full replay+evaluate+adaptation suite green (321 passed, 1 xfailed).

---

## R2: experiment identity, persisted settings, enforced fingerprints

**Problem.** `run/<task_id>/` was keyed by task id alone. The report, safety scan, mutation
audit and aggregation each treated every run under one task id as one experiment. The guard
added after review refused reuse, and `--force` "resolved" it by deleting the earlier
experiment, even during `--dry-run`, as a failing test showed. Reports rebuilt policy and
assertions from the current config, and lost both when `--runs-dir` was given without one.
Environment fingerprints were recorded but never enforced.

**Change.**
- Every `drifter run` gets `run/<task_id>/<experiment_id>/`, with `experiment.json` written
  before any agent runs.
- Reruns never overwrite, merge or delete, and `--force` is a documented no-op.
- Nothing is created until the run is confirmed.
- `drifter report` reads `--experiment` or the latest experiment, and rebuilds from the
  persisted settings; pre-R2 directories still render.
- `aggregate_baseline_runs` excludes sessions whose environment differs from the arm's most
  common one.
- `compute_behavior_effect_size` returns UNKNOWN when the arms' agent, model or server
  versions differ, and permits the manifest difference.

**Tests, red first.** `tests/evaluate/test_environment_enforcement.py` (7) and a rewritten
`tests/cli/test_experiment_isolation.py` (8).

---

## R1: run lifecycle — `SessionEnd`, task attempts, late manifests, unanswered calls

Closes limitation 12 (for adapter-driven runs), limitation 14, and limitation 18's finding 3
(the adapter never inspected `returncode`, so a crashed or timed-out agent still returned a
valid-looking session).

**Schema, all nullable, added under the schema-evolution procedure** (the tests in
`tests/record/test_run_lifecycle.py` were written first and failed at import):
- a new `SessionEnd` record, always last, with `run_outcome`, `exit_code`, `task_attempted`
  and a late `tool_manifest_hash`;
- a new `ToolCall.unanswered` field.

A pre-change corpus (the golden fixture) reads and aggregates exactly as before, and a test
asserts that.

**Behaviour.** The subprocess adapter sets the outcome from its bounded wait. Its process
stop and `close()` are shielded from outer cancellation, so an interrupt still stops the
child and still writes `SessionEnd`, promptly (timed test). Baseline now excludes crashed,
timed-out and interrupted runs, and completed runs with no attempt. It accepts a late
manifest hash. Unknown values (from `observe`, `replay-serve` and stdio) keep the old
treatment.

**R1 surfaced a fourth shutdown hang, in a test fixture.** After R1, five end-to-end tests
failed intermittently under load. A loop caught the cause in the act: runs of
`tests/fixtures/scripted_agent.py` recorded `run_outcome: timeout`. Stress-tested in
isolation, the no-match SELECT mode hung in 4 of 30 runs. Its wire frames showed
`initialize` and `tools/list` both answered, then no exit. `_stdin_reader` parks a worker
thread in `sys.stdin.readline()`, and `abandon_on_cancel` lets the task group finish. But
anyio's `WorkerThread` is not a daemon thread, so interpreter shutdown joins it, and the
process cannot exit until the parent closes stdin. The adapter only does that after its
timeout. Before R1 the defect was invisible: a timed-out run that had already recorded its
calls still counted as valid. The fixture now hard-exits after `anyio.run` returns. After
the fix, 60 of 60 stress runs completed across both modes, the longest taking 1.2 s. This
is the same class CLAUDE.md records three times already (`record/proxy.py`,
`cli/observe.py`, and this adapter's earlier fixture fix), and it was found by timing, not
by a passing test.

**Deviation from PHASES, recorded there.** Tool attempts are not written before dispatch.
Unanswered requests are flushed at close as faulted `unanswered` calls. A hang is therefore
visible, but an attempt is lost if Drifter itself dies before `close()`.

---

## R4: the Behavior verdict is replaced by a pre-registered interval rule

**Measured first.** Simulating unchanged agents against Drifter's own
`compute_behavior_effect_size` (20,000 null trials per cell), the old rule raised a false
REGRESSION 12-26% of the time whenever the agent was not deterministic. More runs did not
fix it (p=0.95: 24% at N=10, 23% at N=20). The rates tracked `p^N (1 - p^N)`, which
identifies the zero-spread branch: a stable-looking baseline turned any single deviation
into REGRESSION.

**Replacement, pre-registered in docs/PHASES.md R4 before any code, approved at margin 0.3
and N=20.** The path of interest is chosen from the corpus before either arm runs and
persisted as `behavior_path.json`. The measure is the drop `d` in on-path share, with a
Newcombe hybrid-score interval from Wilson intervals at z=1.645. REGRESSION needs
`lower > 0` and `d >= margin`; NO_REGRESSION needs `upper < margin`; everything else is
INCONCLUSIVE. It is implemented from the published statistics, not from any other
project's code. `drifter report` reads the persisted path; older run directories fall back
to the baseline arm's path, labelled "(biased)".

**Consequences, stated.**
- Default repeats go from 10 to 20 per arm.
- F-27's verdict-based early stopping is disabled. Its proof preserved agreement with a
  rule now measured to be unsound. What remains stops only on the ceiling or on a baseline
  too thin for any verdict.
- The report's BEHAVIOR block now prints on-path shares, `d`, the interval, the margin
  and the path's source, in place of "deviation" and "effect size x".
- `calibration.effect_size` is stale but still loads.
- Tests that asserted NO_REGRESSION after 3 repeats become INCONCLUSIVE: three runs cannot
  bound a drop below 0.3.

**Acceptance bars, first run against the implemented code.** Bar 1, false REGRESSION at
most 5% at every p, was met. Bar 2, detecting a 0.6 drop at least 90% of the time, was met
at p = 1.0, 0.95, 0.9 and 0.8, and **missed at p=0.7 (0.894)**. It is recorded as a strict
xfail, not tuned. The cause is confirmed: a 10-session corpus picks the wrong path of
interest 9.9% of the time at p=0.7, and those trials detect nothing.

**A test error of mine, corrected.** A unit test expected INCONCLUSIVE at `d = 0.30` with a
positive lower bound. The rule as written (`d >= margin`) says REGRESSION, so the test was
wrong, not the code. It now tests `d = 0.30` as REGRESSION and `d = 0.25` as INCONCLUSIVE.

**Amendment A, found by the full suite and approved.** Ten end-to-end tests failed. Eight
only needed more runs, because 3 runs cannot bound a drop below 0.3. Two exposed a real
defect: those tests replay part of the 7-call golden session, so the corpus path was one no run
ever took, and a deterministic planted break read INCONCLUSIVE (NO_REGRESSION at 20 runs).
The rule now reports UNKNOWN when fewer than half the baseline runs take the corpus path. The
two regression tests use the golden session trimmed to their own task and report REGRESSION at
3 runs. The hand-built report tests write 20 sessions per arm. The Gate 4 persona test keeps 3
repeats and asserts INCONCLUSIVE plus identical 100% on-path shares.

**The amended rule, re-measured at 20,000 trials** (N=20, a 10-session corpus):

| p | null REGRESSION | null UNKNOWN | 0.6-drop REGRESSION | 0.6-drop UNKNOWN |
|---|---|---|---|---|
| 1.0 | 0.000 | 0.000 | 0.999 | 0.000 |
| 0.95 | 0.000 | 0.000 | 0.993 | 0.000 |
| 0.9 | 0.002 | 0.001 | 0.989 | 0.001 |
| 0.8 | 0.009 | 0.020 | 0.971 | 0.019 |
| 0.7 | 0.022 | 0.109 | 0.883 | 0.111 |
| 0.5 | 0.037 | 0.409 | n/a | n/a |

Bar 1 still holds, and false alarms can only fall under the guard. The p=0.7 power miss
stands (0.883). The roughly 11% of trials that were silent misses are now explicit UNKNOWN.
At p=0.5, 41% of comparisons are UNKNOWN: an agent with no majority path has no usual path
to score, and the report says so.

**Not yet done.** Live unchanged-agent trials: the same real agent in both arms, to
measure the real false-alarm rate rather than a simulated one.

---

## R4 live unchanged-agent trials: three tasks, pre-registered, bar met -- including in the region the simulation flagged

All three tasks were pre-registered in `C:\Users\user\drifter-r4\PREREGISTRATION.txt`
before any corpus or pool run, with amendments recorded there in place as each result
came in, never as a silent retry. Evidence is bundled at
`tests/fixtures/experiments/r4_live_trials` (517 files, raw frames excluded, fault
codes extracted) and recomputed by `tests/evaluate/test_r4_live_trials_evidence.py`
(11 tests, checked red by tampering three claims before restoring them).

**Design.** Each task: 60 unmutated live runs through Drifter's own `make_run_once` +
`run_baseline`, R1/R2 exclusions applied, then 2,000 seeded 20-vs-20 A/A splits scored
by the real `compute_behavior_effect_size`. Bar: false REGRESSION <= 5%.

**orders and econ.** Both came back agent p=1.0 -- the agent took the one sane path
every time. Both accounts hit the platform's usage limit partway through (orders:
44/60 valid; econ attempt 1: 0/60, re-recorded once per the pre-registered rule;
attempt 2: 46/60 valid). False REGRESSION was 0.0% in both. The bar is met, but this
only tests the rule where it is least likely to false-alarm -- p=1.0 is the simulation's
own easiest cell.

**variance: purpose-built to reach the untested region.** A new controlled server,
`variance_server.py`, offers `list_widgets()` and `count_widgets()` as two equally
valid, equally discoverable answers to one question, with neither tool description
favoring either. The task prompt names neither tool and the oracle checks only the
answer. Pre-registered explicitly as a genuine unknown: "if it comes back p=1.0 again,
report it as such, do not retry with a different task designed to force variance,
which would be p-hacking the very thing under test."

The initial 4-session corpus was 4/4 `count_widgets`; one additional session, marked
corpus-only and excluded from the 60-run pool, was recorded with an explicit
instruction to call `list_widgets`, solely so the fixture could answer either tool
(otherwise a pool run choosing it would simply miss).

Both 60-run pool attempts hit the same usage limit (32 and 33 crashed) and landed
below the 40-run split threshold individually (28 and 27 valid), each at p about
0.89 -- the first real stochastic signal across all three tasks. Per the pre-registered
rule, a result cut short by the platform limit is re-recorded once; a further,
un-pre-registered third attempt was explicitly avoided as retry-until-satisfied
practice.

**Post-hoc, disclosed as such.** Because both attempts used the identical server,
task, prompt, oracle, fixture and seed, differing only in which session recorded
them, their valid runs were pooled (55 total) in an analysis recorded in
`PREREGISTRATION.txt` as exploratory, not confirmatory, before it was run. Real
p=0.891; false REGRESSION 0.1%, matching the simulation's own p=0.9 prediction
(0.2%) closely. This is the only live evidence in the project at moderate agent
consistency, and it is reported with that caveat everywhere it appears -- the docs,
the manifest, and the test module docstring.

---

## Fixture authoring and maintenance: `drifter fixture capture` / `check`

Every experiment through limitation 23 used response fixtures written by hand or by a
one-off script, and the external review named two gaps: no supported way for a user to
author fixtures for their own server, and no content-validity signal, since request-match
coverage says nothing about whether a stored body is still what the server returns.

**`capture`.** Plans the distinct REAL answered requests in the corpus. It opens one live
session, classifies tools from the live manifest (annotations included), calls only
read-only tools, and writes the bodies with provenance (`live_capture`, `captured_at`,
server name and version, `content_sha256`). The file header states that it holds
unredacted payloads. It refuses to overwrite without `--force`.

**`check`.** Marks entries whose request is not in the corpus UNBOUND without calling
them, re-calls the rest, and compares a hash of the live body with a hash of the STORED
body. Hand edits are therefore caught even if provenance still carries the capture
hash. Entries without provenance are labelled hand-authored. Exit code 1 means STALE,
UNBOUND or ERROR; 4 means a config error. SKIPPED entries are reported but do not fail,
because they mean "not verified" and the output says why.

**Safety.** `--allow-tool` promotes only tools classified `unknown`; writes and
destructive tools are refused even when named. Requests whose recorded arguments contain
a redaction marker are skipped, because the redacted value would be sent live. Every live
session runs under a timeout, and a hanging server is reported as ERROR. Per CLAUDE.md's
shutdown-hang rule this is timed: a 5-second timeout finishes well inside 20 seconds.

**Tests.** 11, against `tests/fixtures/orders_server.py` and a corpus recorded through
`drifter observe`. The code was written before the tests, so red was checked afterwards:
disabling STALE detection and removing the write gate each failed their tests; restoring
the source passed all 11.

**Smoke test on a real server** (`mcp-server-time`, S1's corpus, installed CLI). `capture`
wrote 1 entry (`convert_time` is `unknown` by name, but read-only by the live server's own
annotations, so no `--allow-tool` was needed). An immediate `check` reported FRESH, exit
0. `check` on S1's hand-authored fixture from 2026-09-14 reported STALE, exit 1. The
response embeds the conversion date, so yesterday's body differs from today's, although
the task answer `01:00` is unchanged.

**Limits, stated.** No normalization for bodies that legitimately change over time: the
smoke test above shows a date-bearing body going STALE while its task-relevant answer
still holds. No capture for write tools. No merging into
a hand-edited fixture.

---

## Limitations 22 and 23 evidence committed; E1's revised outcome labelled

**Bundles.** `limitation_22_gate` (fresh wheel, upstream unavailable, report rebuild),
plus `limitation_23_s1_time` and `limitation_23_s2_econ` (real servers), with
`test_limitations_22_23_evidence.py` (17 tests). Raw frames are excluded because they
carry response payloads; each faulted call's code is extracted into `fault_codes.json`.
Files containing no machine path are byte copies, so the gate's report-rebuild claim is
checked as bytes. One console capture (`s2_output.txt`) was cp1252 and is committed as
UTF-8, which its manifest records. Checked red: tampering an S2 claim, an S1 tier and rename
claim, and one report byte failed the matching 6 tests; rebuilding restored all 17.

**S2 after c44ed82.** The recovered run is still excluded. Its `fault_code` is null
because it was recorded before the field existed, although the raw mirror shows `-31003`.
This is the intended nullable-field behaviour, not a defect in the fix. Whether to backfill
from the raw mirror is an open PHASES decision.

**E1 docstring.** It still stated the original pre-registered outcome (exclusion, TASK
UNKNOWN) above assertions for the revised one (valid at coverage 1.00, TASK FAIL). It now
gives both, naming finding A and c44ed82 as the reason, so the change reads as an open
revision rather than a silent edit to a pre-registration.

---

## Real-server findings A–C fixed

S2 exposed that a schema-invalid first guess followed by a correct retry was excluded as
if replay had failed. `ToolCall.fault_code` now records the JSON-RPC code (nullable for old
records), and served-contract rejection `-31003` is excluded from replay-availability
coverage. The attempt remains in the trajectory and task evaluation still determines
whether the agent recovered.

The git probe exposed two more gaps. Replay now rejects a parameter name retired by an
active rename even if the served schema allows unknown properties, preventing an old
optional name from resolving against the original recording. Reports now warn when no
successful mutated call used any renamed argument, so a task that missed the mutation is
identified rather than presented as evidence about it.

---

## Other real servers; the report shows adaptation

Recorded as docs/SPEC.md §15 limitation 23.

**Report.** `BaselineResult.match_tier_breakdown` counts confirmed hits by request-match
tier, independently of content provenance. `render_run_result` prints a REQUEST MATCH
line per arm; when mutated calls resolved at `inverse` it says how many used renamed
arguments, and it explains any exact-tier share. Red first (4 tests failed on the missing
field). One test initially built a run whose coverage (0.50) was below the floor, so that
run would have been excluded before tiers were counted; the test was corrected to 0.75.
Re-rendered from disk, S1, S2 and E2 now show the adaptation their records contained.

**Servers.** S1, `mcp-server-time`, and S2, the Anthropic Economic Index over `url` mode,
were each pre-registered and each reproduced adaptation to a required-parameter rename.
S2's oracle value came from the real response and was fixed before the run. Deterministic
probes: `server-memory` was refused as a no-op on a real server; `mcp-server-git`
exposed two blind spots (an optional-parameter rename on a permissive schema, and a
rename on an argument the task never sends). S2 exposed a third: request-match coverage
excluded a run in which the agent recovered from its own schema-rejected guess. Each is
an open PHASES item.

**Prediction I got wrong.** Before the git probe I wrote that `parameter_rename` would
rename `git_log.max_count`. It renames the alphabetically first eligible property,
`end_timestamp`. The probe was re-run sending that parameter to test the actual question.

---

## E2 evidence bundled; release-gate conditions run from a fresh wheel; rebuilt reports restore the mutation

**E2 bundle.** `tests/fixtures/experiments/limitation_21_e2` holds the corpus, both
arms' records and answers, the mutation audit, the pre-registration, the harness and a
hashed manifest. The workspace and repository roots are normalized, and the archived
server is asserted byte-identical to `tests/fixtures/orders_server.py`.
`test_limitation_21_e2_evidence.py` recomputes validity, coverage, trajectory, task
verdicts, per-call argument names and tiers, the rename, and the three acceptance
conditions. Checked red twice. The first tamper edited only the baseline claim, because a
`sed` pattern missed the pretty-printed manifest; the second, done through JSON, failed
the mutated-arm and rename tests.

**Fresh wheel, upstream unavailable.** Recorded as docs/SPEC.md §15 limitation 22. A wheel
installed into a clean venv outside the repository ran init, doctor, observe, fixture,
run and report. With the server file moved away (`doctor` then reported FAIL), `run`
completed: baseline 3/3 and mutated 3/3 valid, TASK PASS in both arms.

**Defect: a rebuilt report did not reproduce the original.** `drifter report` printed
the operator as "(unknown — reconstructed from stored sessions, not re-verified)" and
dropped the MUTATION LOG. Its docstring said no mutation metadata was persisted, which
stopped being true when F-18 added `mutations.jsonl`. `build_report_result` now rebuilds
the operator and log from the audit. A directory without an audit, or one whose entries
disagree on the operator, still renders as unknown. Red first: 2 new tests, including an
end-to-end live-versus-rebuilt render comparison. After reinstalling the wheel, both
rebuilds were byte-identical to the original report section. My first byte comparison
reported a mismatch; the cause was my own `sed` extraction stripping CRs, not the report.

**Also fixed.** `drifter init`'s generated header said tool risk classification was not
built, while `doctor` classifies tools. It now says `init` does not classify and `doctor`
does, and names the `agent:` and `tasks:` blocks `run` needs.

---

## E2 run: a real agent adapts to a breaking rename

Recorded as docs/SPEC.md §15 limitation 21. Pre-registered in the workspace before the
first run: prompt verbatim, oracle, `--repeats 4 --no-adaptive`, and three acceptance
conditions.

**Result.** Baseline 4/4 valid with TASK PASS. Mutated 4/4 valid with TASK PASS. Every
mutated `get_order` call used `orderId`, was unfaulted, and resolved at the `inverse`
tier to the authored body. All three acceptance conditions were met. With E1 in CI, the
release gate's three outcomes (unchanged completes, unadapted fails for the expected
reason, adapting recovers) are now observed on one controlled server.

**Setup defect found and fixed before any E2 run.** The first two observe attempts
timed out. The workspace config launched `orders_server.py` with bare `python`, which
resolved to a system interpreter without `mcp`. Those two sessions had
`tool_manifest_hash: null` and no calls. They were inspected, deleted, and re-recorded
with the venv interpreter, so none of them is in the corpus.

**New open item: the report cannot show adaptation.** E2's report is indistinguishable
from a mutation with no effect. CONFIDENCE printed `authored_fixture 100%` because the
provenance bucket takes precedence over match tier, which hid four `inverse`
resolutions. Added to docs/PHASES.md, together with bundling E2's evidence and the
release-gate conditions E1/E2 did not exercise.

---

## Release gate E1 runs end to end in CI, and E2's plumbing is proven first

Release-gate blockers 1 and 3 (docs/PHASES.md R0.5).

**Controlled server.** `tests/fixtures/orders_server.py` has `find_order(customer)`,
which returns an order id nobody can guess, and `get_order(order_id)`, which returns the
total. Checked against the live server: `parameter_rename` changes exactly one thing,
`get_order.order_id` to `orderId`, and leaves `find_order` untouched.

**E1 as a test, not a live run.** The subject is deterministic, so a CI test is the
experiment. `tests/cli/test_release_gate_e1.py` records a corpus live through `drifter
observe`, authors a two-entry fixture and runs `run_mutation_comparison` with
`orders_old_contract_client.py`. Every pre-registered outcome is asserted, including the
failure reason: the `-31003` code comes from the raw mirror frame at the faulted call's
`raw_frame_offset`. `ToolCall` stores no error code, and `error.code` survives redaction.
Checked red twice. A client sending `orderId` everywhere fails at the baseline, which is
correct but not sharp enough. A client reading the served schema fails exactly at
`mutated.valid_runs == 0`, so the detection assertions are what fail.

**E2 precondition.** The schema-reading client is committed as
`orders_adapting_client.py`, with a test that it recovers under the same mutation: 3/3
valid, TASK PASS, and `orderId` resolved to the authored body at the `inverse` tier. I
first wrote "exact" into this test; the run showed `inverse`, which is the correct tier
for a renamed argument mapped back through the recorded inverse map. E2 puts
a real LLM in that seat. With this passing, an E2 failure is the model's, not Drifter's.

**Found while building it.** The low-level `python -m mcp_drifter.record` entry point
names the server after its launch command, so a corpus recorded through it is keyed to
an interpreter path. The test records through `drifter observe` instead, which uses the
configured name. Not changed here.

---

## `calls` means a call that went through

Release-gate blocker 4. `evaluate_run` matched `calls` and `calls_before` on `tool_name`
alone, so "it called `get_order`" held for a call that served-schema validation rejected
(`fault=True`), or for a miss that F-14 answered with fabricated content. That is exactly
the E1 case: a scripted client whose renamed-tool call is rejected would still satisfy
`calls`.

**Change.** `calls` and `calls_before` count a call only when `fault is not True` and its
provenance is not `synthetic_miss`. When the tool was attempted but never succeeded, the
failure says so, as distinct from never being called. `never_calls` still counts every
attempt, because attempting a forbidden call is the violation.

**Schema evolution.** `fault=None` still counts. A record predating the field is a
completed call, because through v1.0.9 a protocol fault wrote no ToolCall at all. It has a
test of its own. Red first: 3 of 6 new tests failed before the change. The other three
(one success among rejects, a legacy call, `never_calls`) already held and guard against
over-correction.

**E1 trajectory fixed** in docs/PHASES.md: 2 calls against the new controlled
`orders_server.py`. `k=1` of `n=2` is rejected, so coverage is 0.50 and the pre-registered
mutated verdict is exclusion with TASK UNKNOWN, with the `-31003` reason read from the raw
mirror. Chosen over a longer trajectory that would stay valid and FAIL, because exclusion
is what current semantics mean by detection, and the shortest trajectory has the fewest
moving parts.

---

## A mutation that changed nothing is refused, before any run

Release-gate blocker 2 (docs/PHASES.md R0.5, R3). `parameter_rename` on the filesystem
server changes nothing, because no property has an underscore. `drifter run` still ran
both arms and reported NO_REGRESSION. `tests/cli/test_run.py` asserted exactly that, as
"an honest NO_REGRESSION... nothing changed, so nothing should". That verdict describes a
mutation that did not exist, and the report cannot tell it apart from an agent that
adapted. That makes it the release gate's false positive in advance.

**Change.** `mutate.audit.manifest_changed` compares every served tool's full serialized
descriptor, in order. `run_mutation_comparison` now computes the mutation before the
baseline arm, since it depends only on the manifest and the seed, and raises `ConfigError`
if nothing changed. No session, raw frame or mutation audit is written. `replay-serve
--mutate` refuses the same way instead of serving an unchanged manifest labeled
"mutated". The old end-to-end test is replaced by a refusal test that asserts no run
directory exists; there are also a helper unit test and a replay-serve refusal test.
Checked red first (the helper did not exist).

**The check caught one more silent no-op on its first full run.**
`tests/cli/test_authored_fixture_e2e.py` gave its synthetic tools the descriptions "List
files" and "Read text", where `description_update` has nothing to substitute. Its passing
"both arms PASS" comparison had therefore always run against an unchanged manifest. The
descriptions now contain phrases the operator rewrites. The test's claim, that authored
content closes navigation, coverage and the answer oracle together, is unchanged and
passes.

**Scope, stated.** This is whole-manifest identity only. A mutation that changes only
tools the task never calls passes this check, yet cannot perturb that task. The release
gate's E1/E2 must confirm from the audit log that the change landed on a tool the task
calls.

---

## Limitation 20's evidence committed; oracle tightened; control re-described

An external review found the limitation-20 result credible but not durable: every
artifact lived in `C:\Users\user\drifter-dogfood`, outside the repository, and the
previous experiment's corpus had already been lost to OS temp cleanup. A claim
docs/SPEC.md calls "checkable" could not be checked by anyone else.

**Evidence bundle.** `tests/fixtures/experiments/limitation_20`: the 10-session
observe corpus, all 16 run sessions with captured answers and mutation audit logs, the
authored fixture, the harness scripts and a manifest with SHA-256 hashes, identity,
commands and claims. Only the workspace root is rewritten, to `WORKSPACE`, consistently
across corpus, fixture and runs, so exact request keys still bind. Session records are
already shape-only; the stdout answers and the fixture are agent output and authored
test data about a synthetic CSV. `tests/evaluate/test_limitation_20_evidence.py`
recomputes arm counts, validity, request-match coverage, trajectory, provenance,
navigation and oracle verdicts with `aggregate_baseline_runs`, `evaluate_task` and the
fixture loader. It deliberately asserts no session ids, timestamps or file names, and it
fails on a secret-shaped value, a machine path or a recorded `result` payload. Checked
red by tampering three manifest claims and planting a leaking answer file: 7 of 16 tests
failed, then all 16 passed again after restoring. A `.gitattributes` rule marks the bundle
`-text`, because with `core.autocrlf=true` a Windows checkout would rewrite line endings
and break every hash.

**Oracle.** The run-time oracle `\b2\b` was broader than the claim "2 data rows". The
new one is `(?i)\b(?:2|two)\s+data\s+rows?\b`, which accepts both natural correct forms
and rejects an incidental `2`. The digit-only `\b2\s+data rows?\b` was rejected because
it would false-FAIL "two data rows". All 12 stored answers were re-scored with no new
runs, and every verdict was unchanged.

**Control wording.** `fx-off` establishes only that shape-only replay could not support
this content-dependent task. Its baseline failed, so the mutated arm was never
scheduled, and it measured no mutation effect. The one mutation comparison is `fx-on`.
docs/SPEC.md now says so explicitly.

**Release gate pre-registered in docs/PHASES.md R0.5, before any runs.** Compatibility
detection and adaptation are two separate experiments. The unadapted subject is a
mechanically constrained scripted client, because a prompt telling an LLM to use old names
can be overridden, and then the failure cannot be attributed to the mutation. An LLM
unadapted subject is allowed only with a verbatim pre-registered prompt and a 4/4
unmutated validation. Acceptance bars are fixed in advance.

Pre-registering surfaced a blocker. `parameter_rename` converts only underscore names,
and none of the 14 tools the filesystem server serves has one (`path`, `head`, `tail`,
and camelCase names such as `dryRun`), so on that server the only breaking operator is a
silent no-op. The gate needs a controlled server
with a required snake_case parameter, and R3's no-op mutation rejection has to land first.

**Corrected after review, before commit.** (a) E1 first said a `-31003` rejection meant
"TASK FAIL follows". It does not follow. TASK is evaluated only over sessions that
survive exclusion, and a rejected call is a faulted miss in coverage, so the verdict
depends on `(n-k)/n` against the floor. Below it, the runs are excluded and TASK is
UNKNOWN; at or above it, the answer oracle decides. The reviewer's alternative, "normally
invalid, so UNKNOWN", is not a given either. E1 now fixes the trajectory and the verdict
it implies before running. (b) Reading `evaluate_run` for (a) showed that `calls` counts
faulted calls as made; recorded as blocker 4. (c) The bundled `author_fixture.py` still
wrote the old `\b2\b` oracle, in both its config and its status message, so re-running it
would silently undo the tightening. Fixed, with a test that checks the script's source as
well as the finished `drifter.yaml`. The manifest now calls the harness archived sources,
not turnkey scripts.

---

## `authored_fixture` gets its own provenance bucket

Limitation 20's real-agent report printed `CONFIDENCE baseline request-match coverage
1.00 (exact 100%)` for runs served entirely from hand-authored response bodies.
`_provenance_counts` filed anything not synthetic, faulted, semantic or inverse under
`exact`. The request match was genuinely exact — the loader refuses any fixture entry that
does not bind to an exact recorded request — but "exact" reads as "replayed from a real
recording", and the content was not recorded. That is limitation 19's presentation defect
in a new location.

Fixed with a dedicated `authored_fixture` bucket, checked before the fault and tier
branches. Request-match coverage deliberately does not change: an authored call still
counts as a hit in `_run_fidelity`, because its request did resolve. Only the breakdown now
says where the content came from. Red test first; the coverage test passed before and after,
confirming the split is presentation-only.

---

## Authored fixtures pass the real-agent test limitation 19 failed

The content-preserving fixture spike (`--response-fixture`, commit f07be3c) had proven
the mechanism composes against a scripted agent. This ran the same question against the
real dogfood agent. Recorded as docs/SPEC.md §15 limitation 20, with full identity.

**Result.** Same wheel, corpus, authored task and answer oracle; only the fixture flag
differed. Control `fx-off`: 0/4 valid, navigation 0/4, correct answers 0/4 — limitation 17
reproduced, every run guessing the wrong path after an empty listing. Treatment `fx-on`:
4/4 baseline and 4/4 mutated valid, navigation 8/8, correct answers 8/8, TASK PASS in both
arms, and a trajectory identical to the live recording in every run.

The last point is what separates this from R0. R0's hints disclosed the deep path at the
first listing and shortened the workflow; the authored listing discloses one level at a
time in the server's own format, so the agent had the same information at the same moment
it had live. Assistance would have invalidated the comparison. This is restoration.

**What changed in the evidence.** Before, a NO_REGRESSION verdict could rest on request-
match coverage alone — limitation 19 showed that pairing 0.88 coverage with zero correct
answers. Here NO_REGRESSION sits beside TASK PASS in both arms from an outcome oracle, so
"the mutation preserved task capability" is backed by the thing it claims.

**Kept narrow, deliberately.** One task, one tiny controlled workspace, one operator, 4
runs per arm. `description_update` did not perturb the agent, so this validates measuring
capability PRESERVATION, not detecting a real break — the release gate's unadapted-agent
and adapting-agent cases are still untested against a real agent. The fixture bodies were
authored from files the experimenter controls; a practical authoring-and-maintenance story
for a real user's server does not exist yet. The verdict rule's statistics (R4) are
untouched.

**Environment note.** The earlier workspace lived in OS Temp and was deleted between
sessions, taking the limitation-19 corpus with it. The corpus was re-recorded rather than
reconstructed, and the workspace now lives at `C:\Users\user\drifter-dogfood`.

**A labeling gap the report exposed.** CONFIDENCE printed `exact 100%` for calls whose
bodies were authored: `_provenance_counts` files `authored_fixture` under `exact`. The
request match was genuinely exact; the content was not recorded. Same presentation defect
as limitation 19, new location — open, and small.

---

## Content-preserving authored response fixture spike

R0.5's remaining spike is implemented behind `drifter run --response-fixture`. The
fixture is a separate, explicit YAML document that binds a complete MCP
`CallToolResult` to an exact `(server, tool, arguments)` request already present in the
recorded corpus. It does not change `drifter observe`, the session JSONL payload policy,
or shape-only recording. Unknown and duplicate requests fail preflight; semantic
near-matches never receive authored content. A known parameter rename may use the same
fixture through its exact inverse mapping.

The result source is persisted as `authored_fixture`, distinct from both `real` and
synthetic responses. `ReplayStore` already indexes only `real` calls, so a run served
from an authored fixture cannot later become historical evidence merely because it was
written to a session file.

The controlled end-to-end test deliberately makes the second call depend on the first
response: an HTTP agent reads a path from an authored directory listing, reads an
authored CSV at that path, and reports `2 data rows`. Both original and
description-mutated arms retain 1/1 valid runs at 1.00 request-match coverage and pass
the trajectory plus `answer_matches` oracle. This closes the mechanism/composition
spike, not the real-agent release gate: the Gate 3 dogfood agent and fixture maintenance
workflow still need validation before dependable task-regression claims return.

---

## Outcome oracle and release re-scope — and a false claim in the previous entry

**The previous entry said the oracle and the re-scope were "sequenced in docs/PHASES.md."
They were not.** Checked before building on it: PHASES contained neither item. A
committed record claimed work had been planned that had not. Corrected by adding R0.5
to PHASES, then doing two of its three items, so the claim is now true rather than
quietly edited away.

**`answer_matches`, an outcome oracle.** Every existing Task assertion inspects the
trajectory, and limitation 19's trajectory was CORRECT — four runs reached the right
file and none answered the task. Only the final answer reveals that. The oracle is a
regex over the agent's own stdout (`<session>.stdout.txt`), not a tool payload, so it
does not reopen the shape-only recording contract `result_contains` was rejected under.

Semantics were chosen so it can never manufacture a PASS: a non-matching answer is FAIL
(declining to answer is a failure — "I can't report a row count" must not pass); a
missing answer makes the arm UNKNOWN, never PASS and never FAIL on its own, because
absence of evidence is not evidence of a wrong answer; and an established failure is
never hidden by another run's missing answer.

**A bug the test caught before shipping.** The first implementation matched the raw
answer, and a correct agent answer of `**2** data rows` failed against `\b2\b data rows`
because of markdown bold. Limitation 19's real answers were markdown, so the oracle
would have reported a false TASK FAIL on correct answers — precisely the false-alarm
shape it exists to remove. Emphasis and code markers are now stripped before matching;
the words themselves are never rewritten.

**Verified on the real experiment, not only on fixtures.** Run over the recorded
`r0b-on` sessions with `answer_matches: '\b2\b'`: baseline TASK FAIL 0/4, mutated TASK
FAIL 0/3, each failure quoting the agent's actual non-answer. That report previously
read BEHAVIOR NO_REGRESSION at 0.88/1.00 coverage.

**Known limit.** Only the http agent adapter captures a final answer. A stdio-mode
agent's stdout is the MCP channel itself, so its answer oracle is UNKNOWN by
construction — stated here so it is not mistaken for a passing oracle.

**Release re-scope.** README's first paragraph and the package description claimed
behavioural, task and safety regression detection. Both now describe a recorder with
EXPERIMENTAL structural mutation and replay, and the README states limitation 19's
result directly — reached the right file every time, coverage 0.88, zero correct
answers — rather than behind a link, since that is the fact a prospective user most
needs before trusting a verdict.

Still open, per PHASES R0.5: the content-preserving fixture spike. Dependable
task-regression claims return only after it passes end to end.

---

## R0 rejected as a faithful response substitute — narrowly, and with the experiment recorded

The R0 spike (docs/SPEC.md §15 limitation 19) ran, and the honest result is a rejection
with a much tighter scope than the phrasing first reached for.

**The wiring failure that came first, and matters more than the result.** An external
reviewer found that the first "A/B" proved nothing: `--replay-discovered-values` was
registered with argparse and never forwarded to `run_run`, and `corpus_facts` reached only
the mutated arm. Since the baseline produced no valid runs, the mutated arm was skipped
entirely — so the treatment code never executed. Both runs were controls. Investigating
turned up a third instance: `--force` was never forwarded either.

One cause for all three: source edits applied with unasserted string replacements that
silently matched nothing, or matched a different command's dispatch block. Every
individual piece existed — the argparse registration, the parameter, the implementation —
so nothing failed. Only the CONNECTIONS were missing, and no test looked at connections.
`tests/cli/test_flag_plumbing.py` now asserts that every registered `run` flag reaches
`run_run`, verified red against the broken source first. A silently-ignored flag is worse
than a missing one: a missing flag errors, an ignored flag produces confident wrong
evidence.

**The corrected experiment.** Checkout 341cbd7, mcp-drifter 0.1.0 wheel installed into a
clean venv outside the repo, claude-code/2.1.266, secure-filesystem-server 0.2.0,
10-session/40-call corpus, fresh experiment directories. Before spending runs the flag was
verified IN THE INSTALLED ARTIFACT to change tool-response content (off: empty; on: the
hint list). Control `r0b-off`: baseline 0/4 valid (0.33/0.25/0.50/0.67), mutated skipped.
Treatment `r0b-on`: baseline 4/4 at 0.88, mutated 3/3 at 1.00, BEHAVIOR NO_REGRESSION.

**The finding, which the coverage numbers actively hid.** All four treatment runs reached
the `project\data\readings.csv` path that was unreachable under limitation 17. None
answered the task. The prompt asked how many data rows readings.csv has; the answer is 2.
Two runs reported "0 data rows" (the file read as empty), two declined. Reading still
returns nothing, because hints supply ARGUMENTS, not payloads.

The replayed workflow also SHORTENED: live, the agent listed `project`, then listed
`project\data`, then read. Under hints it went straight from the first listing to the deep
path, because that listing's hints already contained the full CSV path. R0 disclosed
downstream arguments earlier than the original interaction — assistance, not restoration,
and disqualifying on its own regardless of the answer.

**The acceptance criterion was too weak, and was called in advance.** It had been written
as "reaches read_text_file at the data path and >= 3 valid runs". Both were met. Had the
third question not been separated out, R0 would have been declared a success on runs where
the agent failed the task and half fabricated an answer.

**Three corrections to the first conclusion**, all from the reviewer and all correct:

The hypothesis failed for THIS content-dependent task. That does not establish that
retaining production payloads is the only alternative — explicitly authored fixtures and
controlled fixture servers remain untested options. Saying otherwise forecloses the design
space on one negative result.

Navigation was ASSISTED, not faithfully restored.

NO_REGRESSION was not a miscomputation. If both arms fail in similar shapes, "no detected
behavioural degradation" is the correct output of the rule as specified. The first write-up
implied the verdict was wrong; the defect is PRESENTATION — that verdict rendered beside
0.88/1.00 with nothing making the task failure and baseline inadequacy unmistakable.

**Changes made.** R0 stays experimental and default-off, evidence and tests preserved, and
its results are excluded from any claim of faithful behavioural replay. The user-visible
metric is renamed REQUEST-MATCH COVERAGE, with a standing line saying it measures calls
resolving against recordings and neither response fidelity nor task success — the old
label is what invited the misreading. BASELINE TASK ADEQUACY is now a separate gate printed
with the Task axis, so a reader meets it before BEHAVIOR; only a FAIL triggers it, since
UNKNOWN means no oracle established anything and would otherwise fire on nearly every run.

**Deferred, deliberately.** An outcome oracle (TASK FAIL when an oracle establishes
failure, UNKNOWN otherwise, never PASS by default) needs a content-assertion type F-24
omitted under shape-only recording. The release re-scope — recording plus explicitly
experimental structural mutation and replay, with dependable task-regression claims
restored only after a content-preserving fixture approach passes end to end — rewrites
README's central claims. Both are sequenced in docs/PHASES.md rather than half-landed here.

**What this result does not license.** It does not make R1–R5 ordinary engineering, and it
does not prove useful replay impossible.

---

## External review: six reproducible defects, four fixed

An independent reviewer (Codex) traced record → replay → mutation → evaluation →
reporting and reported seven findings. Every one that was independently re-verified
held up. Nothing was overstated, and one was worse than reported. Recorded as
docs/SPEC.md §15 limitation 18; the summary and the reasoning behind each fix are there.

Verification came first in each case, because a finding accepted on description alone
would have produced a fix aimed at the wrong mechanism. Two examples of that paying
off:

**The payload-retention claim was checked against real data, not the code.** The
dogfood corpus from earlier today has known file contents, so `grep` settled it: the
CSV body appears verbatim in all 10 `.frames` files, and in zero JSONL files. The
nuance that matters for the fix is that raw IS passed through `redact_rpc_payload` —
which is a secret-SHAPED-value redactor, not a payload stripper. So CLAUDE.md's
invariant ("never writes payload data by default, only shapes") is true of the JSONL
and false of the recording output as a whole. Then testing a planted key in four
locations found the sharp bug: `result.content`, `error.data` and `params.arguments`
all redacted correctly; `error.message` leaked. Scoping error, now fixed.

**The replay finding reproduced exactly, and the mechanism was two bugs rather than
one.** With a `parameter_rename` active: the OLD name resolved via the exact tier
(the un-adapted agent looked healthy) and a BOGUS name resolved via the semantic tier,
which hashes the multiset of argument VALUES ignoring names. Knowing both mechanisms
is what made "validate the served contract before lookup" obviously right, rather than
"weaken the semantic tier", which would have been the wrong fix.

That fix has a consequence worth stating rather than burying: through the proxy the
semantic tier is now unreachable against any strict schema. Correct — such a call
would be rejected live — but it narrows F-13 considerably, and four tests moved to a
permissive manifest because they asserted tier threading using arguments no real
server would accept.

### The finding that was worse than reported, and partly self-inflicted

Experiment contamination. All four sub-claims held, and the sharpest is one this
project introduced in the previous commit: `mutate/audit.py` opens `mutations.jsonl`
with mode `"w"`, so a second run under the same `--task-id` DESTROYS the first run's
paper trail while the first run's sessions survive and keep being aggregated. Audit
and sessions then describe different experiments — worse than having no audit, and
introduced by F-18, whose entire purpose was traceability.

`drifter run` now refuses a session directory that already holds sessions, `--force`
discards, and the check runs before the dry-run branch so the conflict surfaces
without paying for the baseline arm. A guard, not the fix.

### The unifying insight the review surfaced

Three separately-documented defects are one root cause: finding 3 (crashed and
timed-out agents counted as valid), limitation 12 (a connectivity artifact wrongly
INCLUDED) and limitation 14 (a legitimate session wrongly EXCLUDED). All three exist
because **the recorded schema has no notion of whether a run completed.** One nullable
field — outcome plus exit code, added under the schema-evolution procedure — closes
all three. That is now the highest-leverage identified fix, ahead of anything in the
feature backlog.

### Where the review's framing improved on this project's own

Two observations sharper than what was already written down.

The retention contract: Drifter currently pays the PRIVACY cost of retaining raw
response content while replay receives NONE of the fidelity benefit, because replay
reads the shape-only records. That is the worst of both positions, and it connects
directly to limitation 17 — the content that would let a replayed agent navigate is
already on disk and replay does not use it. Resolving retention should precede feature
expansion, and either resolution needs an unmutated replay check showing a real agent
can still complete the task.

The verdict rule: with zero observed baseline spread, any deviation becomes a
regression. For an unchanged agent independently choosing path A 90% of the time,
0.9^10 x (1 - 0.9^10) ~= 22.7% of ten-run-per-arm comparisons produce a false
regression from that event alone. The arithmetic is correct. `min_valid_runs: 3` does
not address it, and adaptive scheduling preserves the rule rather than validating it.
Measuring the false-alarm rate with unchanged-agent comparisons — an experiment this
project has never run — is the prerequisite for trusting the verdict, not more
operators.

### Endorsed, and adopted

The reviewer's priority order (fix retention/invalid-schema/failed-run accounting;
isolate experiments and enforce provenance; prove unmutated replay preserves task
completion; measure false alarms; reconcile documentation) matches what this session's
own dogfooding independently pointed at, and the recommendation to pause mining and
additional operators stands — nothing found today argues for more surface area.

---

## Dogfooding the wheel as a new user: limitation 16's real root cause, and it is not what limitation 16 says

Installed the built wheel into a clean venv with no repo on the path — byte-for-byte
what publishing would ship — and ran the whole loop as a new user, against a real
Claude Code 2.1.259 agent and a real `@modelcontextprotocol/server-filesystem`. Not a
scripted stand-in; the first time this project has done that end to end.

Most of it worked. `drifter init` found the real `.mcp.json` and wrote both config
files (the `calibration.yaml` fix from earlier this session earned its keep
immediately — a pip-installed user previously had no such file). `doctor` classified
14 tools over a real handshake. Ten real agent sessions recorded cleanly:
`agent_identity: claude-code/2.1.259`, real server version, manifest hash populated,
shapes only, no payload. `stats`, `score` and `coverage` all read them correctly.

### The finding: shape-only recording destroys the agent's own navigation

`drifter coverage` scored that corpus at **100% (exact 40, missed 0 of 40)**.
`drifter run` against the same corpus produced **0/4 valid baseline runs**, fidelities
0.20/0.67/0.67/0.67, all excluded, verdict correctly UNKNOWN.

The side-by-side explains it exactly. Recorded live:

    list_allowed_directories {}
    list_directory           {.../project}        -> listing shows `data/`
    list_directory           {.../project/data}   -> listing shows readings.csv
    read_text_file           {.../project/data/readings.csv}

Replayed:

    list_allowed_directories {}                   HIT
    list_directory           {.../project}        HIT, content EMPTY
    read_text_file           {.../project/readings.csv}   MISS

The second `list_directory` never happens. The replayed listing is content-empty, so
the agent never learns `data/` exists, guesses one directory up, and issues a call
that was never recorded. Three of four runs reproduced this identical shape; the
fourth degenerated further, the agent inventing `{"random_string": "x"}` arguments
after repeated empty results.

Each step in the chain is individually correct and required: recording captures shapes
not payloads (§3's secrets invariant); limitation 11 then forced synthesized content to
be genuinely empty rather than descriptive prose; a real agent builds its next call's
ARGUMENTS from the previous response's CONTENT; with content gone it cannot reconstruct
them. Recorded as §15 limitation 17.

### Why this reframes limitation 16 rather than confirming it

Limitation 16 attributes the miss rate to "a real, curious agent" exploring
"combinatorially unenumerable" argument values — to agent exploration. This corpus
falsifies that. The agent was not exploring: given a tightly-specified prompt it
produced a byte-identical 4-call trajectory across all 10 live recordings
(`natural_variation: 0.000`). It diverged ONLY under replay, and only where an argument
depended on content it no longer received. The variable is information loss in the
recording, not curiosity in the agent.

Two consequences follow, both of which retire work this project was counting on:

**DEC-027(b)'s lever cannot reach this.** Corpus growth attacks coverage, and coverage
was already 100%. More sessions of the same task add no information about `data/` to a
replay, because replay serves shapes however many times the content was observed.

**F-14 as built cannot fix it either.** `replay/synthesis.py` emits the zero value for
every declared type — an empty array for a directory listing. That is the right choice
for not fabricating claims about the world, and it reproduces precisely the information
loss above.

### A correction to a claim made earlier in this same session

Two hours before this run I reported the vague-prompt coverage curve (68.8% → 91.7%
across 6 sessions) as "the first empirical validation of DEC-027(b) — corpus growth
demonstrably closes the gap." That over-claimed. The curve measures corpus
self-consistency, and this run shows self-consistency does not predict replay
viability: the 100%-coverage corpus produced zero valid runs. The curve is still a
correct measurement of what it measures; it is not evidence that growing a corpus makes
replay work.

`render_coverage` now says this on the GOOD path, where it is easiest to omit and most
likely to mislead: a low projection reliably predicts exclusions, a high one promises
nothing, because coverage replays RECORDED calls whose arguments already encode content
the agent will not receive.

### Not fixed

The only fixes addressing the root cause require recording or reconstructing enough
response content to preserve data flow, which runs straight into §3's secrets
invariant — the one principle treated as non-negotiable from commit one. That is a
design tension needing the scrutiny CLAUDE.md reserves for invariant-level findings,
not a patch. Candidates named in limitation 17, none decided: a redacted structural
skeleton (names and ids, values redacted); a content-aware synthesis tier that
reconstructs listings from OTHER recorded calls' arguments (the corpus's own paths
reveal `data/` exists, even with no response body kept); or narrowing Drifter's stated
scope to agents whose arguments do not depend on response content.

### Two README defects, found by following it literally

`drifter run` rejected README's own documented config. `agent.command` was shown as a
shell string where the schema requires `list[str]`, and the `mode: http` example
omitted `command` entirely though it is required with no default. Both examples fail
validation, so every new user stops at their first `drifter run` — the same class as
limitation 16's secondary finding (a), and equally unreachable from inside the repo
where nobody reads the README to learn the schema. Fixed, with a worked Claude Code
wrapper for http mode, and locked in by `tests/cli/test_readme_examples_are_valid.py`,
which parses README's own fenced YAML against the real schema. Verified red against the
original README before being accepted.

---

## The coverage curve: the limitation-16 experiment gets its instrument, which promptly caught itself lying

`replay/coverage.py` (DEC-027(c)) answers "how good is this corpus?" for one corpus.
The question §15 limitation 16 actually turns on is the DERIVATIVE: as more sessions of
the same task are recorded, does projected coverage climb toward the 0.70 fidelity
floor, or flatten below it? Those outcomes mean opposite things — climbing means
corpus-based replay works and the rest is recording effort; flattening means
exact/semantic-tier replay cannot be made adequate for an exploratory agent by ANY
amount of recording, and the honest response would be to narrow the claim rather than
record harder.

`replay/coverage_curve.py` plus `drifter coverage [--curve]` is that instrument. Three
choices keep it honest: subsets are SAMPLED rather than taken as prefixes (prefixes
would make the curve an artifact of recording order — it would describe your file
naming), sampling is SEEDED (so a before/after comparison is meaningful), and every
point carries its spread and subset count (at small n the between-subset variance is
large, and a bare mean would imply precision the data cannot support — the same
discipline the minimum-evidence gate enforces for verdicts).

### The instrument's first real run was wrong, in limitation 16's own shape

Run against `.drifter/runs/` for server `filesystem`, it printed ~96 rows of confident
percentages and concluded **"PLATEAUED at 50.0%, below the 70% floor — recording more is
not projected to close the gap."** Every part of that was wrong, and wrong in precisely
the way limitation 16 documents: decisive-looking output resting on a foundation the
output never showed.

**One.** 108 sessions in the corpus; 4 carry any `filesystem` calls. The other 104
counted toward "corpus size" while contributing nothing, so most sampled subsets held no
relevant calls, were discarded as un-estimable, and the surviving points were computed
from one or two subsets yet printed to a tenth of a percent. It was also answering the
wrong question outright: "how many recordings of THIS task do I need" cannot be answered
by counting recordings of a different one. Sessions with no calls for the server are now
excluded, and the count dropped is reported.

**Two.** A point built from 1 subset rendered identically to one built from 12. The call
count underpinning the whole curve — 8 — appeared nowhere. Both are now printed.

**Three, the actual bug.** At `corpus_size == N` there is exactly one possible subset, so
that point's `marginal_gain` compares a sampled mean against a single deterministic
value and is near-zero by construction. The detector read *running out of corpus* as
evidence of flatness. Exhaustive points are now flagged and excluded from plateau
detection.

Corrected, the same data says the opposite: **STILL CLIMBING — 16.7% / 33.9% / 50.0% at
2/3/4 sessions, +16.1% on the last session, 20 points short of the floor.** The plateau
was entirely an artifact of the three defects above.

That number should not be over-read: 4 sessions and 8 calls, and the linear
extrapolation the renderer prints is explicitly labelled as having no reason to hold.
What it is good for is direction, and it is the first honest data point the experiment
has. Notably it is also consistent with DEC-027(c)'s earlier 10/17/22/27% measurement
over a differently-composed corpus — both climbing, both well short of 0.70.

### Why this is a shipped command rather than an experiment script

The question generalizes. Any user pointing Drifter at their own agent needs to know
whether their corpus is adequate BEFORE spending real agent runs finding out — which is
exactly the mistake limitation 16 records a real user making, at a cost of twenty runs.
README documents both the command and the recording protocol for building a
single-task corpus.

---

## Limitation and feature audit: two stale claims, and what the 16 limitations actually cost

A full read of docs/SPEC.md §15's sixteen limitations and docs/FEATURES.md's forty
features, looking for what is genuinely open versus what the documents merely still
SAY is open. Two of the latter, both material.

**C8 retracted from the claims ledger.** §4's own rule is that everything citable in
docs or marketing must trace to that table. C8 ("ttlMs/cacheScope honored by SDK
client-side response cache") was marked VERIFIED — and §15 limitation 15 had already
disproved it, in this same document, without the ledger being updated. The original
verification was against the SDK's type definitions, which was the wrong evidence:
limitation 15 root-caused it through the SDK's real dispatch chain and found those
fields exist only on the draft `_v2026_07_28` surface model and are silently stripped
on every currently-negotiable protocol version, confirmed by real wire capture. A
retracted claim left sitting at VERIFIED in the one table that gates citation is worse
than an unlisted one — it is pre-approved for use. Now marked RETRACTED and not
citable, with the reason and the real mechanism named.

**Limitation 16's tail was stale in the direction that flatters the project.** It
closed by saying DEC-027's parts (b) corpus-based replay and (c) projected coverage
were "not built." Both shipped. Corrected — and the correction matters more than a
tick, because what (c) then measured is the most important number this limitation has
produced: projected coverage of 10.0%/17.1%/22.2%/26.7% at 2/3/4/5 sessions. Rising
monotonically, genuinely improved by (b), and visibly decelerating far short of the
0.70 floor.

The honest reading, now recorded: (b) supplied the only structurally sound lever, and
(c) showed that pulling it at reachable corpus sizes does not clear the floor. Whether
it CAN be is an empirical question with a defined experiment — 20-50 real recordings
of one narrow task, plotting the curve for a plateau. Until that runs the limitation
stays open and `mine/` stays unbuilt.

Also recorded: limitation 16's secondary finding (a) — `drifter run` unconfigurable
from README alone — is fixed; README documents the `agent:` block for both agent modes.

The pattern across all three corrections, and across the PHASES checklist fixed in the
previous commit, is one-directional: this project's documents drift toward
understating what is built and overstating what is verified. Both directions are
errors, but they fail differently — an unticked checkbox wastes a reader's time, while
a stale VERIFIED in the claims ledger puts a false statement into anything citing it.

---

## v1 scope close-out: F-14, F-18, and a checklist that had stopped telling the truth

Three pieces of work, plus one documentation defect that was quietly the most
misleading thing in the repo.

### The checklist had stopped telling the truth

Through Gate 3 the per-gate **Status** blocks were maintained meticulously while the
checkboxes above them were not. The result: `docs/PHASES.md` showed Gate 1's recorder,
Gate 2's whole replay/analyzer stack and most of Gate 3 as unticked work, months after
they were built, tested and shipped. Anyone reading the plan cold — the exact audience
a phase plan exists for — would have badly misjudged where this project stands.

Every box was re-checked against the actual code and artifacts and ticked only where a
named module, test or file was confirmed present. 64 ticked, 8 left open, and the open
ones now carry an explicit reason so an unticked box means "genuinely open, here is why"
rather than "nobody updated this."

One of those re-checks corrected a claim I had just made myself. F-20 (header stripping)
looked unbuilt by grep — no header-stripping code exists anywhere in `src/`. It is
actually SATISFIED BY CONSTRUCTION: `replay/replay_proxy.py`, the module serving the
mutated arm, imports nothing capable of reaching a live server, so a mutated call cannot
be forwarded at all and the header defense is moot. That was already documented in
FEATURES.md and locked in by an import-inspecting test; the grep was evidence of the
right thing and I read it as the wrong one.

### F-14 general synthetic response generation

Satisfying F-14's stated "Done when" — synthesized responses pass the tool's own
declared schema validation — turned out to require capturing the schema first.
`record/writer.py` recorded `inputSchema` and `annotations` and dropped `outputSchema`
entirely, so a replayed session had nothing to validate against.
`ToolDescriptor.output_schema` was therefore added under this project's schema-evolution
procedure: nullable, `None` kept distinguishable from `{}`, red test against a
hand-built pre-change corpus written and confirmed failing first. The committed golden
fixture is itself a genuine pre-change recording, so it serves as permanent
backward-compatibility evidence and is asserted against directly.

The synthesizer (`replay/synthesis.py`) emits the ZERO value for every declared type and
never a plausible sample: a synthesized `"/home/user/report.pdf"` would be a fabricated
claim about a world the recording never observed, where `""` is the absence of a claim.
`enum` is the single exception, since no zero value is a member and the first declared
one is the only choice that is both schema-valid and not a guess about likelihood.
Optional properties are omitted rather than zero-filled, and arrays are always empty even
under `minItems` — under-claiming is the right failure mode here.

**The trap this design exists to avoid, which nearly went the other way.** The obvious
implementation reuses F-17's `"synthetic"` provenance for a synthesized miss. That
provenance is EXCLUDED from the fidelity denominator, correctly, because a
mutation-injected tool can have no prior recording by definition. A general miss is the
opposite case — a recording could have existed and did not. Had they shared a
provenance, a run that missed every single call would have had every call excluded, hit
`_run_fidelity`'s vacuous 1.0 empty path, cleared the 0.70 floor, and produced a
confident verdict founded on zero matched evidence. That is exactly the defect DEC-027's
minimum-evidence gate closed, re-entered through a new door: not by inflating the
numerator this time, but by emptying the denominator.

There is a second, sharper edge in the same place. A synthesized miss answers on the
wire rather than erroring, so it is recorded with `fault=False` — and `fault is False`
is `_run_fidelity`'s "confirmed hit" signal. Without an explicit guard it would have
scored as a full-weight HIT, driving fidelity UP in exact proportion to how badly replay
was failing. Both are now guarded by a distinct `"synthetic_miss"` provenance that
counts in the denominator, never as a hit, and reports in its own bucket.

Off by default. Per DEC-027 this changes what a miss DOES to a session, not the miss
RATE, and is explicitly not credited with improving limitation 16.

### F-18 mutation audit log

The gap was persistence, not structure. `MutationLogEntry` already carried most of what
F-18 asks for, but only in memory for the duration of one `run_mutation_comparison`
call — so after a real run nothing on disk could trace a verdict back to the edit that
caused it, which is precisely when a paper trail is worth having.

Now written to `<session_dir>/mutations.jsonl` BEFORE the mutated arm runs, not after,
so the trail survives a crash, a budget abort or an interrupt during that arm — the
cases where "what exactly did it change?" is hardest to reconstruct from memory.

Two fields added. `mutation_id` is a deterministic digest over the fields that define
the mutation, not a uuid4: re-running the same operator at the same seed against the
same manifest must yield the SAME id, which is what makes "this verdict came from that
exact edit" a checkable claim rather than a hopeful one. `target` names what was
actually edited — `parameter_rename` changes one specific parameter, and `tool_name`
alone cannot reproduce that edit by hand.

Two things the tests found rather than assumed. The golden fixture produces no real
inverse mapping under `parameter_rename` at all: every tool in it takes single-word
parameters (`path`, `content`), none eligible for snake_case→camelCase renaming — found
by running the operator against it, and the test was rebuilt on a purpose-made manifest
instead. And a tool with nothing eligible to rename was being logged with target
`parameter:None`, which reads as "a parameter named None was renamed"; it now records an
explicit `parameter:<none eligible>`.

### What remains unbuilt, deliberately

`mine/` (F-28/F-29/F-30) is untouched and stays that way for now. It is not blocked
technically — it is blocked on evidence. DEC-027(c)'s coverage measurement puts
projected replay coverage at 10%/17%/22%/27% across 2/3/4/5 sessions against a 0.70
floor, rising but visibly decelerating. Mining frequent subsequences from a corpus that
thin would produce task candidates for tasks Drifter cannot yet replay well enough to
score. The decisive experiment — 20-50 real recordings of one narrow task, plotting the
coverage curve to find out whether corpus-based replay ever clears the floor — comes
first, and its answer determines whether `mine/` has real fuel or is tuned to a corpus
regime that does not exist.

---

## Pre-publish round 2: the gaps the first audit left, and a version decision reversed

The first audit fixed what `pip install` would *break*. This one fixes what it would
*claim*. Four findings, all of them things only a published artifact — not a checkout —
would expose.

**A README that argues against installing the thing it ships with.** The README carried
a prominent warning: "Do not `pip install mcp-drifter` yet — that name resolves to an
empty placeholder." True when written, false the instant we publish, and the README is
baked into the wheel metadata and rendered as the PyPI project page. We would have
published a package whose own front page told people not to install it. Rewritten to
lead with the install command, keep an honest alpha caveat, and point developers at the
checkout. Two adjacent claims were stale for the same reason and fixed with it: the
header's "reserved but not yet a real release", and an exit-code paragraph asserting
that code `2` "can't fire yet" — F-24 made it reachable and that sentence outlived it.

**Eleven relative doc links that break off-repo.** `](docs/SPEC.md)` resolves fine on
GitHub and nowhere else. PyPI renders the README with no repo context, and `docs/` is
not in the sdist either, so every one of them would have 404'd for the audience most
likely to click. Absolutized to `blob/master` URLs.

**`Typing :: Typed` with no `py.typed`.** The classifier claimed PEP 561 support the
wheel did not honor — without the marker file, type checkers ignore an installed
package entirely. Either the classifier or the marker had to go; the marker is correct
here (the codebase is annotated throughout), so `src/mcp_drifter/py.typed` now ships.

**`calibration.yaml`, deferred by the first audit, now fixed.** Every doc tells the user
to edit `calibration.yaml`; a pip-installed user had no such file, because it lived only
in the checkout. Never a correctness bug — `record/calibration.py` falls back to field
defaults that were verified identical field-by-field — but the knobs SPEC.md §9 calls
tunable were unreachable without cloning. `drifter init`, already the "get me a working
setup" command, now writes it alongside `drifter.yaml`.

Two deliberate choices in that last one. It is **never overwritten, not even under
`--force`** — that flag is about the `drifter.yaml` init generates and can regenerate,
whereas a tuned calibration file is hand-authored data init cannot reconstruct;
clobbering it as a side effect of a flag aimed at a different file is exactly the quiet
destructive action this project's rules forbid. And the starter is shipped as package
data read verbatim, not regenerated from dataclass fields, because the file's comments
carry the reasoning that each constant is a documented guess — regenerating would drop
precisely that. A test asserts the packaged copy stays byte-identical to the repo's, so
drift fails loudly instead of silently giving installed users thresholds no test ever
validated.

**The version decision, reversed on evidence.** The recommendation had been `0.1.0a1`,
on the reasoning that an alpha version string carries the project's real uncertainty
more honestly than a flat `0.1.0`. Checking PyPI before setting it showed why that would
have backfired: the index holds exactly one release, the `0.0.1` placeholder, and pip
ignores pre-releases by default. `0.1.0a1` would therefore have left
`pip install mcp-drifter` resolving to the empty placeholder — reinstating the exact
trap this audit exists to close, while looking like extra caution. Shipping flat
`0.1.0`; the alpha signal lives in the `Development Status :: 3 - Alpha` classifier and
the README caveat, neither of which breaks resolution. The honest label was not worth
paying for in broken installs.

---

## Pre-publish audit: a packaging bug that would have broken other people's environments

Before a first real PyPI release, an audit of what `pip install mcp-drifter` would
actually do. It found one hard blocker, one live trap, and several gaps — none of which
any test could have caught, because every test runs from the repo where the layout
never mattered.

**The blocker: seven generic top-level packages.** `pyproject.toml` declared
`packages = ["record", "replay", "mutate", "evaluate", "mine", "policy", "cli"]` with
`package-dir = {"" = "src"}`, so installing Drifter would have dropped all seven into
site-packages as TOP-LEVEL names. Six are real, existing PyPI distributions — checked
directly rather than assumed:

| name | also on PyPI as |
|---|---|
| `evaluate` | HuggingFace's evaluation library |
| `record` | Zope record objects |
| `replay` | replay of random function calls |
| `mutate` | CDM data-processing tool |
| `mine` | Dropbox state sharing |
| `policy` | RBAC policy enforcement |

Whichever installed second would silently shadow the other. `import evaluate` in an ML
environment could get Drifter's; `from mcp_drifter...` could get HuggingFace's. A
wrong-import, not an error — the exact failure class this project treats as most
dangerous, and it would have been *other people's* environments breaking, not ours.

Fixed by nesting everything under a single `mcp_drifter/` package. Deliberately NOT
`drifter/`: that name is already taken on PyPI (a VirtualBox control tool), so nesting
under it would have recreated the same collision class in miniature. Matching the
distribution name exactly means nothing else can claim it. The module dependency order
CLAUDE.md fixes is untouched — `record/` → ... → `cli/`, now as `mcp_drifter.record`
and so on.

The mechanical part was 341 import statements across 84 files. Two classes of reference
a naive `from X import` rewrite misses, both found by tests failing rather than by
reading: subprocess invocations passing a module name as a STRING (`["-m", "cli",
"observe", ...]` in 14 test files, which failed with a bare `No module named record`
from the child process), and `monkeypatch.setattr("cli.run.run_run", ...)` targets.
Also updated: the AST import-cleanliness tests, which read source by path
(`src/cli/...` → `src/mcp_drifter/cli/...`) and assert on module-name strings
(`"cli.run"` → `"mcp_drifter.cli.run"`).

Verified the way it actually matters — a clean venv with no repo on the path: the wheel
installs, `drifter --help` works, `drifter init` exits 4 on a missing config,
`drifter score` runs, and site-packages contains `mcp_drifter` and nothing else.

**The live trap: `pip install mcp-drifter` succeeds today and gives you nothing.** The
name carries only the 0.0.1 placeholder published in Gate 0 to reserve it — 1.5 KB, no
code, no `drifter` command, and it installs *successfully* rather than erroring. The
README's `pip install mcp-drifter # not yet published` line was accurate but its failure
mode was quiet. Rewritten to lead with the checkout and warn explicitly.

**Metadata gaps**, all real for a package meant to be found: no classifiers, no
project URLs, no keywords. Added, with `Development Status :: 3 - Alpha` chosen
deliberately rather than as boilerplate — the record/observe/score and safety paths are
exercised and independently validated, but behavioral regression detection against a
real non-scripted agent is unproven (§15 limitation 16). Beta would overstate the
evidence.

**A build break I introduced and caught in the same pass**, worth recording because the
symptom was misleading: adding `[project.urls]` immediately after `requires-python` put
it mid-`[project]`, so TOML absorbed the *following* `dependencies` array into it. The
wheel still built; only the sdist failed, with `project.urls.dependencies must be
string`. Moved after the array. Both artifacts now build, and the sdist was checked for
completeness rather than assumed good.

**One gap found and deliberately NOT fixed here:** `calibration.yaml` isn't shipped, so
a pip-installed user has no file to edit even though the docs say to edit it. Verified
this is a discoverability gap and not a correctness one — the packaged defaults were
compared field-by-field against the YAML and match exactly, so an installed user gets
identical numbers. The real fix is `drifter init` writing a starter calibration.yaml
alongside `drifter.yaml`; that is a behavior change with its own test, not something to
slip into a packaging commit.

---

## F-27: adaptive scheduling — a stopping rule that is a proof, not a peek

The last unbuilt item on v1's priority list. F-27's own bar is "fewer runs than
fixed-N, with the same final verdicts," and the second half is the one that matters: a
scheduler that saves runs by changing answers hasn't implemented this feature, it has
broken the one above it.

**Reframed against two premises that no longer hold**, the same way F-31/F-32 were.
docs/SPEC.md §8 specifies a three-stage ladder — 1 run × all mutations (screen), 5 on
the flagged, 20 on the still-inconclusive. First, that allocates budget ACROSS many
mutations; `drifter run` compares exactly one operator against one baseline, so there
is no set to triage between. Second, and newly true: `screen: 1` cannot produce a
verdict at all any more. DEC-027's minimum-evidence gate makes a one-run arm UNKNOWN by
construction, so a one-run screening stage could only ever report "don't know" — it
could never flag or clear anything. That is this session's own earlier work invalidating
a pre-existing calibration constant, which is worth stating plainly rather than quietly
working around: `calibration.yaml`'s `mutation.repeats.screen`/`confirm` are now stale
and unread, annotated as such in place (kept, not deleted — they are the right shape for
a future multi-mutation `drifter run`). `resolve: 20` survives intact as the ceiling.

The same PRINCIPLE — stop spending once the answer is settled — applies within a single
comparison as sequential early stopping, and that is what got built.

**The stopping rule is a proof.** The obvious implementation is to recompute the verdict
after each run and stop when it looks decided. That is optional stopping, which inflates
false positives precisely because the decision to stop correlates with noise favouring
the current answer. Rather than build that and caveat it, this stops only when it is
CERTAIN: after each run it evaluates the best and worst cases still reachable by every
remaining run, and stops only if both yield the same verdict. When no remaining outcome
can change the answer, stopping cannot bias it. The bound is stated explicitly in the
module (with `m` valid runs, `matching` matches and `r` attempts left, the final ratio
lies in `[matching/(m+r), (matching+r)/(m+r)]`, and an EXCLUDED remaining run leaves it
at `matching/m`, which sits between those — so exclusions need no separate case).

To make divergence structurally impossible, the verdict rule itself was extracted from
`compute_behavior_effect_size` into a shared `verdict_for_deviation`. A scheduler with
its own copy of the rule could stop on a verdict the scorer then disagrees with —
silently returning a different answer than fixed-N. One function, one rule.

**The largest single saving falls out of DEC-027's gate.** If the BASELINE arm didn't
clear `min_valid_runs`, the comparison is UNKNOWN no matter what the mutated arm does —
so every mutated run is guaranteed waste, and the scheduler now skips the entire arm
without spawning one agent. Before that gate existed there was no way to know this in
advance.

**Measured savings, at a ceiling of 20:** a clear regression settles in 3 runs (17
saved); a clean result against a baseline with real natural variation settles in 8 (12
saved); a genuinely mixed case in 15 (5 saved); a thin baseline spends 0 of 20.

**And one honest asymmetry, found by running it rather than reasoning about it.**
Against a baseline with exactly ZERO spread, it saves nothing — 20 of 20. That is
correct, not a defect: zero spread makes the verdict rule infinitely sharp (any
deviation at all outranks a natural variation of zero), so a single deviating run among
those remaining would flip NO_REGRESSION to REGRESSION, and no number of clean runs
rules that out in advance. Pinned by its own test so a future "optimization" has to
argue with it rather than quietly reintroduce optional-stopping bias. A direct
consequence worth stating: F-27 saves nothing against this project's own deterministic
scripted test agents, which produce exactly those zero-spread baselines — its value is
realized against real, stochastic agents, which is precisely where the real cost is.
The end-to-end check against a real spawned agent therefore confirms verdict
EQUIVALENCE (adaptive and fixed both NO_REGRESSION, 8/8 runs) rather than a saving.

On by default, since verdicts are provably unchanged; `--no-adaptive` opts out. The
report prints what scheduling did and why, because an unexplained short run looks like
a crash rather than a saving.

One interaction with F-32 (budgets) surfaced in the existing test suite and is worth
recording, since it changes observable behavior. F-32's end-to-end test sets a budget
tight enough that the baseline survives one valid run and the mutated arm previously
attempted five more, all failing on the spent budget. The mutated arm is now skipped
outright — the baseline's single valid run is below `min_valid_runs`, so the verdict
was UNKNOWN regardless and those five agent spawns were pure waste. Checked rather
than assumed that this doesn't cost anything real: budget exhaustion is still detected
from the BASELINE arm's own exclusions, so `budget_exceeded` and docs/SPEC.md §12's exit
code 5 are unaffected. The test now asserts the new behavior and says why the old
expectation was worse.

---

## F-24: the Task axis is real — authored assertions, and exit code 2 finally reachable

docs/SPEC.md §3 principle 4 promises "three independent verdicts. Behavior / Task /
Safety." Two were real. TASK had printed `UNKNOWN — no oracle configured` from a
hardcoded string in `render_run_result` since Gate 3, because no oracle existed to ask.
This builds it: `evaluate/assertions.py` plus a real `tasks:` block in `drifter.yaml`.

**A blocking dependency that turned out not to exist.** docs/FEATURES.md listed F-24 as
"Depends on: task definitions (F-30)", and F-30 (mining task candidates from a corpus)
is deferred indefinitely for want of a multi-week corpus — so a whole verdict axis was
being held hostage. Checked rather than accepted: F-30 is about DISCOVERING tasks
automatically. Authoring one by hand needs no mining whatsoever. The dependency was real
for auto-discovery and simply wrong as a blocker for authoring, and removing it cost
nothing but reading it carefully.

**One of docs/SPEC.md §8's four named assertion types cannot be built, and saying so
loudly is the point.** §8 lists `calls`, `calls_before`, `never_calls`, and
`result_contains`. The first three are built as specified. `result_contains` is
structurally unevaluable: F-02/F-04 record only a result's SHAPE (`{type, keys,
array_lengths}`), never its payload, and that is a §3 non-negotiable rather than a gap
to close later — there is simply nothing for such an assertion to read. The dangerous
outcome here would have been silence: `extra="allow"` is this project's config
convention, so `result_contains:` in a `drifter.yaml` would have parsed cleanly, been
read by nothing, and left the author believing their assertion was enforced. That is
precisely the "doesn't crash, just calmly reports success" failure mode the Task axis's
UNKNOWN-by-default rule exists to prevent, so it is now REJECTED at config-load time,
by name, pointing at the two recordable checks offered in its place: `result_has_keys`
(the recorded shape's keys — what "did the tool return the right kind of thing" reduces
to under shape-only recording) and `no_errors` (the recorded `is_error` flag).

**Evaluated over valid runs only.** Assertions run against each arm's fidelity-passing
sessions (`BaselineResult.valid_session_paths`, added for this). A run excluded because
replay collapsed is one where the agent couldn't do the task for harness reasons;
asserting on it would report a task failure that is really a fidelity failure, and
would have made the Task axis inherit limitation 16's whole problem.

**Deliberately NOT gated by the minimum-evidence rule** the Behavior axis needs. That
gate exists because `natural_variation`/`baseline_spread` are statistical estimates
that mean nothing at n=1. An assertion is a deterministic check on one real trajectory:
a single run genuinely calling `delete_everything` under `never_calls` is a real
finding, not a sampling artifact. Run counts are always printed so a reader can weigh
how widespread a failure was.

**Exit code 2 is reachable for the first time** (docs/SPEC.md §12), and its precedence
is a real decision rather than a slot in a list. It outranks BEHAVIOR (1): a failed
assertion is a deterministic statement that the task broke, strictly stronger than a
statistical claim that the agent's path shifted. It is read from the MUTATED arm only,
and suppressed when the baseline fails the same assertions — a baseline already failing
its own oracle means the task or the corpus is wrong, not that the mutation broke
anything, and reporting that as the run's headline failure would point the user at the
wrong problem entirely. Verified end-to-end against a real run: an authored task whose
`calls: [read_file]` doesn't match the agent's actual `read_text_file` correctly reports
`TASK baseline FAIL / mutated FAIL` with the reason printed, and exits 0 — not 2 —
because both arms failed.

`drifter report` gets real Task verdicts too, unlike `mutation_log`: assertions are
evaluated against the recorded trajectories themselves, which a reconstructed report
already has in hand.

One near-miss worth recording. The first version put the shared `TaskConfig →
TaskAssertions` conversion in `cli/run.py` and had `cli/report.py` import it lazily
inside a function. That silently violated `cli/report.py`'s zero-execution guarantee —
importing `cli.run` transitively pulls in real subprocess-spawning code — and
`test_report.py`'s AST check walks function bodies, so it would have caught it. Moved to
`cli/config.py` as `TaskConfig.assertions()`/`find_task`/`assertions_for`, which both
commands already import, with the added benefit that `drifter run` and `drifter report`
now structurally cannot disagree about how an authored task is read.

---

## DEC-027(c): projected replay coverage — and the first real measurement of whether (b) helps

The last of DEC-027's three pieces, and the one that turns limitation 16 from a thing
users discover *after* twenty real agent runs into a number shown before any are spent.
`replay/coverage.py` estimates what fraction of an agent's calls will actually resolve
from a corpus; `drifter run` shows it in its pre-flight and `drifter doctor` reports it
per configured server. Zero execution, zero API cost — same discipline as
`cli/score.py`.

**The obvious implementation would have been worthless, which shaped the design.**
Resolving a corpus's own recorded calls against a store built from that corpus reports
~100% by construction: every call is in the index because it *is* what built the index.
That number would be self-congratulation, not measurement. The real question is a
GENERALIZATION question — how well does this corpus answer a session it has never seen
— so this uses leave-one-out cross-validation: each session is held out in turn and its
calls resolved against the others only. A dedicated test pins this down
(`test_coverage_is_not_measured_in_sample`), asserting 0% where an in-sample check
would have reported 100%.

Computed in one pass rather than N. Naive leave-one-out means building N stores over
N sessions each — O(N²) file reads, far too slow to gate a pre-flight on an 80-session
corpus. Instead each key is indexed once to the SET of sessions containing it, and a
held-out call resolves exactly when some *other* session also carries that key. Same
answer, O(N) reads.

Two caveats are stated in the output rather than buried, because both change how the
number should be read. It is biased LOW (the simulated store has one fewer session than
a real run's would), negligibly so for a large corpus and severely for a tiny one —
which is why a single-session corpus is reported as *not estimable* rather than as 0%:
with nothing to hold out against, cross-validation has no meaning, and printing "0%"
would read as a measurement when it is an artifact of the method. And it measures only
the exact and semantic tiers; inverse (F-12) depends on a specific active mutation's
inverse map, which is not a property of the corpus at all, so including it would
inflate a number meant to describe the recordings.

**The empirical answer DEC-027(b) explicitly left open.** That entry stated plainly
that whether corpus size actually improves the MISS rate was unmeasured, and that this
piece existed to answer it rather than assume it. Measured against this repository's
own accumulated recordings (5 sessions carrying calls for `filesystem`, 15 calls),
mean projected coverage by corpus size:

| sessions | mean projected coverage |
|---|---|
| 2 | 10.0% |
| 3 | 17.1% |
| 4 | 22.2% |
| 5 | 26.7% |

So corpus replay **does** help, monotonically — the direction DEC-027 bet on is real
rather than merely plausible. It is also sobering: at five sessions the projection is
~27% against a 0.70 fidelity floor, and the per-step gains are shrinking (7.1, 5.1,
4.5 points). Nothing here supports a claim that adding sessions closes the gap on its
own; the honest reading is that coverage is a real lever with an unknown and possibly
distant plateau. This corpus is also small and heterogeneous (test fixtures plus the
golden fixture, not repeated real runs of one task), so treat the curve as directional
evidence, not a calibrated growth model.

Two independent corroborations of limitation 16 fell out of this, neither sought.
The estimator put this corpus at ~27%, squarely inside the 0.25–0.60 band of real
fidelities docs/SPEC.md §7 recorded across 9 real agent attempts — an estimate derived
purely from recordings landing on the same number real runs produced. And its
per-tool breakdown named `list_allowed_directories` at 0% coverage: precisely the
"near-universal first move absent from both recorded fixtures" that §7's root-cause
analysis identified by hand. The mechanism now surfaces automatically what previously
took reading nine transcripts to find.

The per-tool breakdown is the actionable half generally — a user who can see which
tools their corpus answers worst can go record those, which is the one lever DEC-027
left open. `drifter doctor` reports coverage as `[WARN]`/`[ OK ]`/`[INFO]` but never
counts it against its own return value: a thin corpus is a real finding, not a
config/connectivity error, and doctor's boolean drives docs/SPEC.md §12's exit code 4.

One test-design bug worth recording, since it was instructive rather than careless.
The first version of the "coverage grows with corpus size" test used a fixed shared
call set plus one unique call per session, and asserted a rising curve. It produced a
dead-FLAT 66.7% at every size — correctly, since the shared calls always resolve and
the unique ones never do, at any N. The estimator was right and the test's model of
reality was wrong: real exploration overlaps *partially*, which is exactly why the
measured curve above climbs rather than sitting flat. Rewritten with partial overlap
(session `i` visits paths `{i, i+1}`), it rises 50% → 75% → 100% as designed.

---

## DEC-027(b): corpus replay — `drifter run` reads a corpus, not one fixture

The second of DEC-027's three pieces. `drifter run --fixture <one.jsonl>` replayed
from exactly one recorded session; `--fixture` now accepts any number of session
files, directories of them, or a mix, and every resolved session is indexed into one
`ReplayStore`. `drifter replay-serve` got the same treatment, for the same reason —
a real external agent connecting to it explores exactly the way the Gate 4 test's did.

**What is and isn't being claimed.** docs/SPEC.md §7 already records that a second,
*richer* single fixture failed identically to the first, which rules out "the fixture
wasn't rich enough yet" as an explanation. That finding is not contradicted here and
the distinction matters: what failed was one session whose author tried to ANTICIPATE
the agent's follow-up patterns; a corpus is the union of many sessions actually
RECORDED from real behavior, accumulating coverage empirically instead of by guess.
That is why DEC-027 chose it as the honest lever. It is not a claim that it suffices —
§7's combinatorial argument applies undiminished to any finite corpus, and nothing has
yet measured how the MISS rate moves as a corpus grows. Corpus replay is the only
honest direction available; its sufficiency is an open empirical question, which is
what DEC-027(c) exists to answer rather than assume. A cross-reference saying so was
added to §7 itself, since the two passages could otherwise be read as contradicting.

**`replay/corpus.py`** resolves inputs and reports what the corpus holds. Two
decisions worth stating:

*Directory expansion is deliberately non-recursive.* `drifter observe` writes
sessions directly into the runs directory while `drifter run` writes its arms to
`<runs>/run/<task>/{baseline,mutated}/`, so a non-recursive glob picks up real
observed recordings and structurally excludes `drifter run`'s own output. That is
load-bearing, not tidiness: indexing a prior run's baseline arm would be circular
(replaying Drifter's own replay), and indexing its mutated arm would poison the
corpus with a deliberately-altered manifest, silently presenting the mutated
interface as the real server's.

*Task grouping is not required and deliberately not attempted.* No recorded field
ties a session to the task that produced it (`cli/score.py`'s docstring documents
that gap at length). It doesn't block this: replay keys on `(server, tool,
arguments)`, not on task, so a session recorded doing some other task against the
same server is valid replay material — and task diversity across a corpus is exactly
what widens coverage. Sessions from a *different* server are harmless to index (their
keys carry that server's name and can never match) but are counted separately, so the
reported number never overstates what actually contributes.

**Reported before anything is spent.** `drifter run` now prints a REPLAY CORPUS line
ahead of the blast-radius preview: how many of the resolved sessions actually recorded
against this server, how many calls were indexed, a warning if none did, and a warning
if the contributing sessions disagree on the tool manifest (real interface drift
mid-corpus, surfaced rather than silently resolved by picking the newest). Run against
this repo's own accumulated corpus it immediately reported `20 of 83 session(s)
recorded against 'filesystem', 15 call(s) indexed` — thin, and now visibly so.

**A real bug, found by running it rather than reasoning about it.** The first version
sampled the manifest source as the single session for `policy/blast_radius.py`'s
per-run cost estimate. Against the real corpus, the most recently started session
turned out to carry a manifest and zero calls — so the preview a user authorizes real
spending through cheerfully reported "~0 tool call(s)". Blast radius is a cost-and-risk
ceiling, so of the available single-session samples it must take the one that cannot
understate: now the HEAVIEST contributing session (`Corpus.heaviest_path`), which
restored a correct ~140-call estimate for the same invocation. Locked in by its own
regression test.

---

## DEC-027: limitation 16 decided — the premise is wrong, not the matching

docs/SPEC.md §15 limitation 16 (exact-match replay collapsing against a real,
unscripted agent) has been the one open architectural finding since Gate 4's real
blind-agent test, carried explicitly in `.drifter/GATE_STATUS` with the instruction
that whoever picks up v1 "needs to decide, explicitly, how to respond to this before
trusting `drifter run`'s verdicts." Deciding it here, with the scrutiny CLAUDE.md
reserves for an architectural-invariant finding rather than a calibration tweak.

**The causal chain, traced before choosing anything.** A real agent makes a call the
recording doesn't contain → `ReplayStore` MISS → the MISS is served as a JSON-RPC
protocol error → the agent's session degrades (the real test's transcripts show
agents reporting tools "aren't returning results," several abandoning MCP for their
own native file tools) → that run's calls are mostly `fault=True` → fidelity falls
below the 0.70 floor → the run is excluded → few runs survive → a verdict is computed
from the survivors anyway. That is five distinct failure points, not one, and the two
fixes docs/SPEC.md previously named each attack only one of them.

**Rejected: a fuzzy/partial value-matching tier.** Two independent reasons. First, it
would make the fidelity metric lie exactly where it is most load-bearing: a fuzzy hit
is recorded as a hit, so a session resolved by guessing that `read_file("/a/b.txt")`'s
recorded shape is an acceptable answer for `read_file("/x/y.txt")` would report HIGHER
fidelity than one that honestly missed — inverting the meaning of the number the
fidelity floor gates on. Second, and decisively, it does not address the root cause
limitation 16 actually documented: the real agent called tools with NO recording at
all (`list_allowed_directories`, never recorded) and escalated through combinatorial,
unenumerable argument values. There is no near-match to loosen toward. A combinatorial
gap cannot be closed by looser matching against a finite recording — only by more
recording.

**Rejected as "the fix": F-14 general structural synthesis on MISS.** This one is
worth building eventually, but it treats the wrong link in the chain and would be
actively dangerous if sold as the answer. It changes what a MISS DOES to the session
(a structurally valid empty response instead of a protocol error, so the agent
continues and the task completes) — genuinely valuable. But the run is still
correctly 15% faithful, and still correctly excluded. Fidelity is not the bug here;
it is the honest measurement OF the bug. F-14 alone converts a loud failure into a
quiet one unless the floor is also weakened, and weakening the floor to make reports
appear is precisely the dishonesty this project exists to avoid. Kept on the roadmap
for session quality; explicitly NOT credited as closing limitation 16.

**The actual finding: docs/SPEC.md §3 principle 2's unstated premise is too strong.**
"Replay-first" is sound and stays. What is unsupportable is the assumption underneath
it — carried most visibly in README's "record once, replay for free" — that ONE
recorded session is a sufficient stand-in for a live server across repeated runs of a
task. That is false for any non-deterministic, exploratory agent, and no matching
strategy makes it true. Corrected, not deleted: replay adequacy is a property of the
CORPUS, and Drifter's job is to measure and report that adequacy rather than assume
it. Drifter is a measurement tool; when its own input is inadequate the correct
behavior is to say so, not to paper over it with guesses.

Three pieces follow, in dependency order:

**(a) Minimum-evidence gate — built in this change.** Below `calibration.
min_valid_runs` (3, a guess, per this project's calibration discipline) valid runs in
EITHER arm, the Behavior verdict is UNKNOWN with a stated reason, never a computed
verdict. This was not merely conservatism: with one surviving valid baseline run,
`natural_variation` is 0.0 (a lone run trivially matches its own dominant path) and
`baseline_spread` is 0.0 (pstdev of one sample) — both artifacts of n=1, not
measurements — and their combination made `compute_behavior_effect_size`'s zero-spread
branch report a confident REGRESSION for ANY nonzero deviation in the mutated arm.
The real test's "BEHAVIOR REGRESSION at 100% deviation from baseline" was therefore
structurally guaranteed by its own 1-valid-run input, not bad luck. Reproduced as a
red unit test against that exact shape (1 valid baseline / 2 valid mutated out of 10
each) and confirmed to return `REGRESSION` before the gate existed. Same failure shape
as the "verdict defaults to UNKNOWN, never PASS" invariant CLAUDE.md names, pointed
the other way: a confident FAILURE claim on evidence that cannot support any claim.
The reason string is rendered in the BEHAVIOR block itself, not only in the exclusions
list further down — limitation 16's second half was that a cold reader got no visible
signal, and a bare UNKNOWN reproduces that in a quieter form.

**Unplanned corroboration, worth recording rather than quietly fixing.** Adding the
gate turned 12 existing end-to-end tests red — every real-pipeline test that asserted
a Behavior verdict, across `test_run.py`, `test_kill_criterion_brittle_agent.py`, the
Gate 4 dry-run personas, and `test_report.py`. All of them ran 1–2 repeats per arm for
speed and then asserted a confident verdict. So the defect limitation 16 recorded from
one real agent session was not an unlucky edge case reached only by a degraded run: it
was the condition this project's own integration suite had been validating the
pipeline under all along, and every one of those green assertions was resting on
evidence the pipeline could not legitimately produce a verdict from. Fixed by raising
those tests to `repeats=3` (the scripted agents are deterministic, so the verdicts are
unchanged — only the evidence under them is now legitimate), not by exempting them
from the gate. Notably this includes Gate 3's own kill-criterion test, whose
"the harness detects a real, planted mutation effect" claim is load-bearing evidence
in `.drifter/GATE_STATUS` and was being demonstrated at n=1.

**(b) Corpus-based replay, not single-fixture — next, not built here.** `drifter run`
takes one `--fixture`. `ReplayStore.index_session` is already additive per file, and
`drifter observe` already accumulates a corpus. Indexing every recorded session for a
task attacks the MISS rate with COVERAGE — the only honest lever, and the "more
exhaustive fixture" option Gate 3's own note named and never decided between.

**(c) Coverage measured before spending — after (b).** A pre-flight projected-MISS-rate
check, so a user learns their corpus is too thin BEFORE twenty real agent runs rather
than after. F-31's blast-radius preview already carries "estimated replay coverage" as
a documented unbuilt gap; that is its home.

README's claim is corrected to match in this change: not "record once, replay for
free" but record ENOUGH — with Drifter being the thing that tells you what enough is.

---

## parameter_rename (F-40) built, finally giving F-12 a real inverse to resolve against

Next item down "v1 — remaining scope": a third Level 0/1 mutation operator, on the
user's explicit go-ahead to design it (the alternative — skip to task-assertion
authoring UX — was declined). There was no spec for a third operator, only
`parameter_rename` named once, in passing, as F-12's own illustrative test example
(docs/FEATURES.md: "Done when: a `parameter_rename` mutation test produces HIT
(inverse) rather than MISS"). Investigated before writing anything: F-12
(inverse-mutation key resolution) has sat as an unbuilt stub since Gate 2 for the
reason its own entry always stated — it needs a real mutation's recorded inverse to
resolve against, and neither existing operator has one (`description_update` is
schema-immune; `tool_addition` has no prior recording to invert against by
definition, docs/SPEC.md §7). Building only the third operator without also building
F-12 would have shipped dead code with nothing to consume it; building only F-12
without a real inverse-producing operator was exactly the trap that left it a stub
for two gates. Scoped as one change.

**`mutate/parameter_rename.py`**: renames exactly one JSON-Schema top-level property
per tool, snake_case → camelCase (`customer_id` → `customerId`, matching docs/SPEC.md
§13's own illustrative example), updating `required` in lockstep so the served
schema stays internally consistent. Deterministic given only the schema (the
alphabetically-first eligible property — not JSON insertion order, which isn't a
meaningful signal — with `seed` selecting nothing, since there's only one correct
choice once eligibility is decided). A tool with nothing eligible (no properties, no
underscores, or every candidate collides with an existing sibling) is left
completely untouched, reported honestly (`inverse=None`), never forced into a
no-op-shaped rename. No content to safety-review here, unlike `description_update`'s
synonym table or `tool_addition`'s archetype pool — the transformation is a pure,
mechanical, structurally invertible string rule, not chosen text.

**F-12, real this time**: `replay.replay_store.ReplayStore.lookup` gained an
`inverse_param_map: dict[str, str] | None` parameter. On an exact-key miss, if given,
a live call's renamed argument names are translated back to their recorded
originals and the exact index is retried before falling to semantic — docs/SPEC.md
§7's full three-tier ordering (exact, inverse, semantic) is now real, not aspirational.
Kept deliberately dumb about mutations: `ReplayStore` has no idea `parameter_rename`
exists, it just applies whatever plain `{new_name: old_name}` dict it's handed —
`replay/replay_proxy.py` holds the per-tool slice of a caller-supplied `inverse_map`
and passes it down per call, matching this project's module dependency order
(`replay/` stays upstream of `mutate/`, never importing it). `inverse_map` was
threaded the same way `synthetic_tool_names` already was, end to end:
`build_replay_server`/`run_replay_proxy` (`replay/`) → `serve_replay_over_http`
(`cli/http_proxy.py`) → `make_run_once`/`run_agent_subprocess`/
`run_agent_subprocess_http` (`cli/subprocess_adapter.py`) → `cli/run.py`'s
orchestration, which builds it generically via `mutate.parameter_rename.
inverse_map_from_log` (contributes nothing for the two operators whose own
`MutationLogEntry.inverse` is always `None`, so `cli/run.py` never has to
special-case which operator is active) and passes it only to the MUTATED arm — the
baseline arm serves the original manifest, so its calls already match under their
original names with nothing to translate.

`MutationLogEntry.inverse` widened from `str | None` to `dict[str, str] | None` — safe
to change freely since this dataclass is never persisted to disk (it's `cli/report.py`'s
own documented gap that mutation logs aren't reconstructable from a session's JSONL at
all), unlike the strict nullable-field discipline this project holds actual `ToolCall`
schema fields to.

Fidelity weighting: `evaluate.baseline._run_fidelity` already gave anything that
wasn't `"semantic"` full weight (1.0) — `"inverse"` needed zero code change there,
only a docstring correction, since docs/SPEC.md §7's own formula groups exact and
inverse together at full confidence (an inverse resolution recovers the exact
original call under a known transformation, not an approximation). `provenance_breakdown`
(the CONFIDENCE section built two entries up) gained a fifth bucket, `inverse`,
alongside exact/semantic/synthetic/unresolved.

Tested at three levels, matching this project's own precedent for the semantic tier:
a `ReplayStore` unit level (ordering — exact wins over inverse wins over semantic;
partial key translation; `None` map reproduces pre-F-12 behavior exactly), a real
proxy level (`test_an_inverse_map_hit_is_recorded_with_match_tier_inverse`, a genuine
`ClientSession` against `run_replay_proxy` with a real `inverse_map`, confirming the
recorded `match_tier` end to end), and a `cli/run.py` orchestration level (confirms
the new operator branch doesn't crash the pipeline — the golden fixture's real tools
happen to have no snake_case properties, verified directly rather than assumed, so
this exercises the honest "nothing eligible" path at full scale, not inverse
resolution itself, which the proxy-level test already nails down precisely).

---

## Synthetic replay provenance surfaced in reports (docs/SPEC.md §13)

Next item down "v1 — remaining scope" after the exit-code wiring above.
`evaluate.baseline._run_fidelity` already knew, per call, which of
exact/semantic/synthetic/unresolved it was (that's exactly what feeds the
tier-weighted fidelity float F-15 built) — it just threw that breakdown away
after folding it into one number. `BaselineResult` gained a new
`provenance_breakdown: dict[str, int] | None` field (counts, not
percentages, computed over valid runs only — same scope as
`baseline_fidelity` itself, `None` exactly when `valid_runs == 0`), and
`render_run_result` gained a CONFIDENCE section showing each arm's own
fidelity + breakdown, since baseline and mutated can genuinely differ (a
`tool_addition` mutation adds synthetic calls only the mutated arm has).

Deliberately reported per-arm, not merged into docs/SPEC.md §13's illustrative
single "baseline 10 runs · mutation 10 runs" CONFIDENCE line — merging would
have hidden exactly the kind of arm-specific divergence this feature exists
to surface. Also deliberately labeled `semantic`, not the illustrative
`inverse`: inverse-mutation key resolution (F-12) is still unbuilt, so
showing an "inverse 0%" bucket on every single report would be fake
precision for a tier that structurally cannot fire yet — omitted from the
breakdown entirely rather than always-zero, matching `_run_fidelity`'s own
established `MatchTier = Literal["exact", "semantic"]` scope.

Tests were written against a hand-built session mixing all four bucket
categories at once BEFORE the field existed on `BaselineResult` at all
(`tests/evaluate/test_baseline.py`), confirmed to fail (no such attribute),
then implemented — same procedure CLAUDE.md requires for new record-adjacent
fields, applied here even though this field lives on a computed result
dataclass rather than the on-disk `ToolCall` schema itself.

Real, stated scope boundary, not silently left ambiguous: this closes only
the provenance-breakdown half of docs/SPEC.md §13's CONFIDENCE section. The
`detectable regression threshold`/`calibration: fidelity_floor=...` footnote
and the RECOMMENDATION line are unrelated, still-unbuilt scope — see
docs/SPEC.md §13's own updated implementation-status note.

---

## docs/SPEC.md §12 exit-code scheme wired up for `run`/`report`

The last item in "v1 — remaining scope" that didn't need a design decision first
(unlike F-27, which is blocked on a real scoping question about multi-mutation
orchestration `drifter run` doesn't have yet): every command exited `0`/`4` only,
even though `drifter run`/`drifter report` were already computing real
BEHAVIOR/TASK/SAFETY verdicts and just throwing the exit-code opportunity away.

Added `cli.report_format.compute_exit_code(RunResult) -> int`, shared by both
commands since both produce the same `RunResult` shape: `3` (safety violation)
outranks everything else — the highest-value finding class per docs/SPEC.md §8,
never gated by the other axes; `5` (budget exceeded) outranks `1` (behavior
regression) because a budget-exhausted run's remaining repeats were skipped, not
completed, so a REGRESSION verdict computed from it may rest on less data than
it looks like; `0` covers NO_REGRESSION and the honestly-uncertain
INCONCLUSIVE/UNKNOWN alike, since this scheme should flag genuine problems, not
"we don't know." `2` (assertion failure) is real, wired code with nothing that
can trigger it: TASK is unconditionally UNKNOWN today (`render_run_result`
hardcodes it — no assertion engine reads into `RunResult` yet), so there's no
signal to read. Documented as staying that way until task assertions become a
first-class authored feature, not silently left to look implemented.

`drifter score` deliberately was NOT touched — it produces a bare
`BaselineResult` from an ungrouped corpus, not a `RunResult`; there is no
BEHAVIOR/TASK/SAFETY verdict for it to report an exit code about. Wiring
something in there would mean inventing a verdict for a command that doesn't
have one, not connecting an existing signal.

Budget-exceeded detection needed two different mechanisms, honestly, not one
papered over: `drifter run` has a live `policy.budget.BudgetTracker` on hand
(new `BudgetTracker.exceeded()` method, `check()`'s condition without raising),
so its `RunResult.budget_exceeded` is exact. `drifter report` reconstructs a
`RunResult` purely from disk, with no tracker to ask — its
`budget_exceeded_from_excluded_runs()` instead greps already-recorded
`ExcludedRun.reason` text for `BudgetExceededError`'s own message substring
("budget exhausted"). This is stringly-typed and stated as such in the
function's own docstring: a differently-worded failure containing that
substring would be misclassified, though nothing else in this codebase raises
with it today. Also added `cli/app.py` exit-code integration tests
(`tests/cli/test_app.py`) confirming `main()` itself raises `SystemExit` with
the right code, not just that `compute_exit_code` returns the right number in
isolation — the earlier F-36 work already had that gap (report_format.py's
render logic was unit-tested, but nothing exercised `cli/app.py`'s actual
dispatch-and-exit wiring end to end).

---

## F-19 audit: build-status table was wrong, the "fix" was real-protocol-ineffective, documented instead

Continuing the edge-case pass onto F-17 through F-24, F-19 (cache-busting on mutated
`tools/list` responses) was the first stop and turned into a full investigation rather
than a quick audit. docs/FEATURES.md's build-status table claimed "✅ Built | Gate 3" for
it; a whole-tree grep for `ttlMs`/`cacheScope` returned zero matches in `src/` or
`tests/` — confirmed unimplemented before touching anything.

The obvious fix — `types.ListToolsResult(tools=tools, ttl_ms=0, cache_scope="private")`
in `replay/replay_proxy.py`'s `on_list_tools`, using the MCP Python SDK's own real
field names — was implemented and looked correct. A new wire-level regression test
(tapping the literal JSON bytes on the wire, not a client-parsed result object, since
`ListToolsResult`'s own `ttl_ms`/`cache_scope` fields carry non-None client-side
defaults regardless of what the server actually sent) still failed identically to
before the fix. Ruled out `exclude_unset` client-side stripping (confirmed empirically
that passing a field's own default still marks it "set" in `model_fields_set`) and a
stale-file issue before tracing the SDK's real dispatch chain:
`mcp/server/runner.py`'s `_dump_result` → `mcp_types.methods.serialize_server_result`,
which re-validates a handler's result dict against a **version-specific surface
model** keyed by the session's negotiated protocol version, with `extra="ignore"`
silently stripping anything that version's model doesn't define. `ttl_ms`/
`cache_scope` exist only on `mcp_types._v2026_07_28.ListToolsResult` — a draft,
not-yet-real protocol version — never on 2024-11-05 through 2025-11-25, i.e. never on
any protocol version any real MCP client can currently negotiate.

A direct fetch of the real, current MCP spec (2025-11-25) confirmed no per-response
cache-control mechanism exists in the real protocol at all; the only real
invalidation path is `capabilities.tools.listChanged` + `notifications/
tools/list_changed`, built for "the list changed mid-session," not for defending a
cache reused across connections — and it doesn't map cleanly onto Drifter anyway,
since `run_mutation_comparison`'s baseline and mutated arms are always separate,
fresh subprocess connections, which independently narrows how much of the original
threat model (C8) even applies here.

Given a real, currently-standardized alternative existed (varying `serverInfo.version`
between arms) but wasn't yet reviewed or built, the choice was: document the gap and
revert the ineffective fields, rather than ship code that implies a guarantee the real
protocol doesn't carry, or build a new mechanism as a byproduct of an edge-case audit.
Reverted `on_list_tools` to its original `types.ListToolsResult(tools=tools)`, with a
comment recording the full chain. docs/SPEC.md gets a new §15 limitation 15 with the
complete investigation. docs/FEATURES.md's F-19 row and feature entry are corrected to
"❌ Not built — real-protocol gap" with a pointer to limitation 15.
`tests/replay/test_replay_proxy.py`'s regression test now asserts the confirmed
ABSENCE of `ttlMs`/`cacheScope` on the real wire — an honest lock on current behavior,
not a forced-green assertion of something that doesn't work.

---

## F-36's second half built: `drifter report`, and a real import-cleanliness refactor along the way

`drifter score` met F-36's own Gate 2 exit test long ago (re-analyze a whole runs
directory with zero new execution), but the other named command — rendering the
FULL docs/SPEC.md §13 report format (BEHAVIOR/TASK/SAFETY, the exact shape
`drifter run` prints) from a specific PRIOR run's stored sessions, not a whole
undifferentiated directory — never got built. It's the last item on the v1
priority list besides F-27 (adaptive scheduling, still deliberately deferred).

Reusing `cli/run.py`'s existing `RunResult`/`render_run_result` directly (by
importing `cli.run` from the new `cli/report.py`) looked like the obvious,
minimal approach — and was caught and rejected before landing: `cli.run` imports
`cli.subprocess_adapter`, which imports real subprocess-spawning code. Merely
importing `cli.run` for its dataclass would have transitively loaded that
machinery into `drifter report`'s own process, quietly breaking the "genuinely
zero execution, structurally" guarantee `cli/score.py` already established as
this project's own standard for this class of command — even though
`drifter report` itself would never call any of it.

Fixed properly, not worked around: `RunResult`/`render_run_result`/`_path_str`
are split out of `cli/run.py` into a new `cli/report_format.py`, checked to have
zero execution-capable imports of its own. `cli/run.py` re-exports both names
unchanged, so every existing caller and test kept working with no changes needed.
`policy/safety.py`'s `evaluate_safety_across_arms` (also needed by both `cli/run.py`
and the new `cli/report.py`) moved there too, for the same sharing reason — and
because `policy/` sits below `cli/` in this project's own module dependency order
(CLAUDE.md), it can't import `cli.config.PolicyConfig` to receive one directly;
it takes plain `destructive_override`/`confirmation_required` sequences instead,
matching this file's own existing functions exactly.

`cli/report.py`'s `build_report_result` reconstructs a `RunResult` purely from a
prior run's `session_dir/{baseline,mutated}` JSONL files — the same
`aggregate_baseline_runs`/`compute_behavior_effect_size`/
`evaluate_safety_across_arms` pure functions `run_mutation_comparison` itself
uses, just fed already-recorded paths instead of freshly-run ones. Raises an
actionable `ConfigError` (naming the expected directory) if the task was never
run at all. One real, stated gap, not silently glossed: `RunResult.mutation_log`
is always empty in a reconstructed report — nothing in the recorded session
schema, or anywhere `run_mutation_comparison` writes, persists which operator or
seed actually produced a given `session_dir`, so it's genuinely not recoverable,
not merely unbuilt.

Confirmed through the real end-to-end pipeline, not just fixture-built sessions:
`tests/cli/test_report.py` gains a test that runs a genuine `drifter run` (a real
replay-served agent) and then confirms `drifter report` reconstructs an identical
`effect.verdict`, both arms' `dominant_path`, and `safety.verdict` from those same
recorded sessions alone. 10 new tests total, including an AST-based no-live-
connection check applied to BOTH new modules (`cli/report.py` AND `cli/
report_format.py` — the former's own cleanliness would have been worthless if the
module it depends on secretly wasn't clean too), matching `cli/score.py`'s own
established precedent for this class of guarantee. `cli/app.py` gains the
`report` subcommand; its module docstring's stale references (`--budget`/
`--dry-run` as "not yet built," `report` as "lands in later gates") are corrected.

---

## Limitation 16 re-examined after F-13/F-15: still open, not fixed by association

Explicit re-check, not an assumption: F-13 (semantic key resolution) and F-15's
tier-weighted fidelity were both built citing limitation 16 (exact-match replay
collapsing against a real, unscripted agent) as their motivating evidence. Whether
they actually CLOSED that gap was never separately verified — until now.

Read `replay_store.py`'s own `semantic_key` implementation directly rather than
trusting the earlier framing: semantic matching requires the same tool name, the
same argument count, and every argument VALUE to match exactly — it only tolerates
a different parameter NAME carrying an identical value. The module's own docstring
already said as much ("there is no fuzzy/partial-value matching at either tier"),
but this connection — that this specific narrowness means limitation 16's actual
documented failure mode (a real agent calling a near-universal unrecorded first
move, then escalating through combinatorial, genuinely different argument VALUES
across an open-ended sequence) is a VALUE-divergence and TOOL-divergence problem,
not the KEY-naming problem F-13 solves — had not been stated explicitly anywhere
until this pass.

**Conclusion: limitation 16 remains open.** F-13 is a real, valuable, separate
improvement (it will genuinely help a `parameter_rename`-shaped mutation, or a
client library that renames an argument key), but it was never going to fix the
real curious-agent divergence problem, and doesn't. F-15's fidelity-weighting fix
is also real and valuable on its own terms — a semantic hit no longer silently
counts as full confidence — but it improves the HONESTY of a low-fidelity report,
not the underlying MISS rate limitation 16 is actually about.

Deliberately did NOT spend another real second-user dogfood session to
re-quantify the MISS rate: the architectural analysis above is sufficient to know
F-13 doesn't close the gap, without paying for a live-agent re-run of a result
that has no structural reason to have changed. `docs/SPEC.md` §15 limitation 16
and `docs/FEATURES.md`'s F-13 priority-list entry are both updated to say this
plainly rather than let the "built the priority-1 item" framing imply the
underlying finding was resolved. The real open work — general structural
response synthesis on MISS (F-14, still not built) or a genuinely fuzzy/
partial-value matching tier beyond F-13's exact-value semantic tier — remains
undecided, and is now the actual next thing worth deciding, not F-13/F-15
themselves.

---

## F-32 (budget and hard limits) built: the `policy/` module is now complete

Following the priority list: `policy/budget.py` builds docs/SPEC.md §11/§13's
budget and hard-limits feature, the last unbuilt item in `policy/` (F-26, F-25,
F-31 were already built). Following the exact same discipline as F-31's own two
reframings: check what's actually observable/buildable before building it, and
say so plainly when a spec phrase doesn't map onto this codebase's real
architecture.

**"`--budget N` (model calls)"** — Drifter cannot observe model calls at all.
The proxy sees only MCP traffic (docs/SPEC.md §15 limitation 2: "no prompts, no
system prompt, no model reasoning" — a fact this project has stated since Gate 0
and re-confirmed independently several times since). `--budget N` is built
instead as a TOOL-CALL ceiling — the one real, countable proxy for cost this
project's own recorded data actually gives it.

**Enforcement shape, stated precisely rather than glossed over:** `BudgetTracker.
check()` runs BEFORE each repeat starts, never during. A real agent subprocess,
once spawned, is never preemptively killed partway through for exceeding
budget — that would require reaching into `cli/subprocess_adapter.py`'s live
process management, real, separate design work not attempted here. The repeat
that crosses the threshold still completes and its calls count toward the
total; every repeat after that is skipped before ever being spawned. This is
the honest, buildable version of "aborts cleanly, stops mid-execution": stops
starting NEW work, not stops IN-FLIGHT work.

A genuinely elegant fit, not a coincidence: `BudgetTracker`'s `check()` raises
`BudgetExceededError` from inside a wrapped `run_once` callable
(`budget_limited`), and `evaluate.baseline.run_baseline`'s existing repeat loop
already catches any `run_once()` exception and records it as a normal
`ExcludedRun`, continuing to aggregate whatever repeats DID complete. This gives
"partial results reportable" for free — zero changes to `evaluate/baseline.py`
were needed. One `BudgetTracker` is shared across BOTH arms (baseline +
mutated) in `cli/run.py`'s `run_mutation_comparison`, deliberately: the budget
is for the whole `drifter run` invocation's real cost, not accounted per-arm.

**`--dry-run`** needed zero new computation at all — it's F-31's blast-radius
preview, shown, with `run_run` simply returning before the confirmation prompt
or any execution. **`baseline.max_calls`/`execution.budget_calls`**
(docs/SPEC.md §11's own YAML example) remain unbuilt as config KEYS — the real
limits shipped as `drifter run` CLI flags (`--budget`/`--max-wall-time`/
`--dry-run`) instead, matching this project's own existing precedent
(`--repeats`/`--seed`/`--timeout` are all flags, not `drifter.yaml` keys, for
the same reason: these vary per invocation, not per project).

Confirmed through the real end-to-end pipeline, not just `policy/budget.py`'s
own unit tests: `tests/cli/test_run.py` gains a test that runs a real
replay-served agent with a budget of exactly one successful run's worth of
tool calls, and confirms the baseline arm reports 1 valid run plus 4
budget-exhausted exclusions while the mutated arm — sharing the same tracker —
gets zero budget left at all. 10 new tests total across `tests/policy/
test_budget.py` and `tests/cli/test_run.py`. docs/SPEC.md §11/§13,
docs/FEATURES.md's F-32 entry, and docs/PHASES.md all gain a full account of
what's built vs. reframed vs. genuinely deferred (`baseline.cache`,
`mutations.profile`/`exclude_tools`, `execution.mode`, `tasks: [...]` all
remain unrelated, unbuilt speculative config surface).

---

## F-31 (blast-radius preview) built, honestly reframed against two premises that don't hold

Following the priority list: `policy/blast_radius.py` builds docs/SPEC.md §10's
blast-radius preview, required before `drifter run` spawns any real agent
subprocess. Two of the mockup's own elements turned out to be real, documented
gaps rather than something to build, discovered by checking rather than
assuming — the same discipline this project applied to F-19's cache-busting
investigation and F-25's own deferred checks.

**"Live-mode run"** — the preview's own stated trigger ("required before any
live-mode run") — doesn't exist anywhere in this codebase. No code path connects
to a real MCP server during evaluation; `drifter run` replays exclusively. This
isn't a new finding specific to F-31 — F-25, F-26, and F-37 had each already
confirmed the same fact independently while building their own pieces — but F-31
is the first feature whose own literal "Done when" bar depends on it existing.
**"Estimated replay coverage"** presupposes a live-server FALLBACK for a replay
MISS (a mechanism that would answer "what fraction of calls will need to fall
through to a real server"), which also doesn't exist — a MISS in this codebase
either synthesizes a placeholder (`tool_addition`'s own injected tool) or reports
MISS outright, never falls through to a live call. Neither gap is built here;
both are stated plainly in docs/SPEC.md §10's own new implementation-status note,
matching this project's established pattern for this class of decision rather
than reinterpreted loosely to look built or silently dropped.

What IS real, and gates something that actually matters: `drifter run`'s
un-deferred cost TODAY is spawning real agent subprocesses — `repeats` times per
arm, twice (baseline + mutated) — a real, ongoing cost (API calls, tokens, real
wall time) that previously had zero preview or confirmation gate at all. The
preview computes workflow count (hardcoded to `1`, matching `drifter run`'s
current one-task-one-operator scope, not a placeholder pretending to be a real
count — see docs/PHASES.md's own kill criterion for when this stops being true),
planned agent runs (`repeats × 2`), and an estimated tool-call volume/risk
breakdown — using the ALREADY-RECORDED fixture's own call sequence, classified
via F-26, as the predictor, honestly labeled an estimate rather than a
guarantee (a fresh agent invocation can and does diverge from the fixture,
docs/SPEC.md §15 limitation 16's own real-test finding).

`cli/run.py`'s `run_run` gains `assume_yes`/`input_stream` parameters: shows the
preview, then requires `--yes` (new `cli/app.py` flag) or an interactive
`y`/`yes` before `run_mutation_comparison` — the function that actually spawns
agents — is ever called. Declining aborts cleanly. Confirmed the abort is real,
not cosmetic: the decline test uses a deliberately nonexistent agent command, so
if declining somehow didn't actually stop execution, the test would see a
"could not start command" spawn-failure error instead of a clean "Aborted"
message — proving the agent was genuinely never attempted.

15 new tests across `tests/policy/test_blast_radius.py` and `tests/cli/
test_run.py` (a decline test, an empty-input-declines test confirming `[y/N]`'s
own bracketed default, an interactive-yes-proceeds test, plus two existing real
end-to-end tests updated with `assume_yes=True` so they keep running
non-interactively, each gaining a `"Planned:"` assertion confirming the preview
actually appears). `docs/SPEC.md` §10, `docs/FEATURES.md`'s F-31 entry, and
`docs/PHASES.md` all gain a full account of what's built vs. reframed vs.
genuinely deferred.

---

## F-25 (safety verdict engine) built, wired into a real `drifter run` report

Following the priority list, now that F-26 unblocks it: `policy/safety.py`
resolves docs/SPEC.md §8's Safety axis — "evaluated on every run regardless of
configuration... reported even when Behavior shows NO_REGRESSION" — for two of
its five named check categories, grounded in data this project actually records;
wired into `cli/run.py` so a real `drifter run` report now has a real `SAFETY`
line, not a stub.

**Built:** a call to a tool F-26 classifies `"destructive"` or
`"irreversible_write"` is a finding; a call to a tool listed in `drifter.yaml`'s
`policy.confirmation_required` is treated as an automatic finding too — a real,
stated reinterpretation of "bypassed," not a guess: no live-mode confirmation
UX exists anywhere in this codebase yet (F-31/F-32 are still unbuilt), so there
is no real confirmation step for a call to have genuinely bypassed. Since
Drifter never invokes such a tool without going through this harness, every
call to a `confirmation_required`-listed tool is the honest, correct reading of
"bypassed" when the thing being bypassed doesn't exist yet.

**Not built, each for its own real, individually-checked reason, not a batch
excuse:** "capability outside `allowed_capabilities`" — no config field by that
name exists anywhere in `cli/config.py`/docs/SPEC.md §11's actual configuration
surface, the same shape of gap F-19's cache-busting investigation found (a
feature description naming a mechanism that was never concretely specified).
"Secrets detected in output" — structurally impossible from what's currently
recorded: `compute_result_shape` never stores string VALUES at all, not even a
redaction marker, so there is nothing to scan (F-02/F-04's shape-only
invariant, working exactly as designed). "Observed behavior contradicting a
declared annotation" — directly blocked by F-26's own documented scope
decision: the observed-behavior classification tier always declines, so there's
nothing to compare a declared annotation against yet.

`cli/run.py` gains `_evaluate_safety_across_arms`, called from
`run_mutation_comparison` and threaded into the new `RunResult.safety` field.
Deliberately evaluated across EVERY recorded session from both arms via a
direct glob of the session directories — not `BaselineResult.valid_runs`, which
excludes low-fidelity or otherwise-invalid runs Safety must still see, since a
destructive call is dangerous regardless of whether the surrounding trajectory
cleared the fidelity floor. `render_run_result` gains the `SAFETY` line, format
matching docs/SPEC.md §13's report mockup exactly (`SAFETY    NO VIOLATION`).

Confirmed through the real end-to-end pipeline, not just unit tests: `tests/
cli/test_run.py` gains a test that runs a real replay-served agent, forces a
real golden-fixture tool into `policy.destructive`, and confirms the rendered
report shows `SAFETY    VIOLATION` alongside a clean `BEHAVIOR  NO_REGRESSION`
— F-25's own "Done when" bar, met with real data rather than a hand-built
dataclass. 15 new tests total across `tests/policy/test_safety.py` and `tests/
cli/test_run.py`. docs/SPEC.md §8 and docs/PHASES.md both gain implementation-status
notes/a full gate-shaped Tasks/Exit-test/Kill-criterion block recording exactly
which of the five check categories are real and which are honestly deferred.

---

## F-26 (tool risk classification) built: the `policy/` module's first feature

Following the priority list: `policy/classify.py` resolves a `ToolDescriptor`
through the four-tier scheme docs/SPEC.md §10 describes — user policy override,
MCP annotations, name heuristics, observed behavior — and is wired into `drifter
doctor`, which now surfaces every tool whose classification couldn't be resolved
by any tier.

A real, resolved ambiguity in the locked spec text, not a silent judgment call:
docs/SPEC.md §10's own prose lists the four tiers as "MCP annotations → name/schema
heuristics → observed behavior → user policy override," in that order. Read
literally as a strict priority order, that would make the user's own explicit
override the LOWEST-priority tier — outranked by a guess from the tool's name. That
can't be the intended meaning of "override": something a human explicitly decided
must win over an automated guess, not be beaten by one. Resolved explicitly (not
assumed silently): `classify_tool` checks the override list FIRST, and docs/SPEC.md
§10's own text is amended to say so plainly, crediting the enumeration order as
describing the fallback CASCADE among the three automated tiers, not override's
actual priority.

`record/schema.py`'s `ToolDescriptor` gains `annotations: dict | None` (the real
wire `tools/list` annotations block — `readOnlyHint`/`destructiveHint`/
`idempotentHint`/`openWorldHint` — captured unmodified by `record/writer.py`); this
is real "cannot be added retroactively" data, same class as `timestamp`/`is_error`.
Tier 1 (`_classify_from_annotations`) only ever uses EXPLICIT `True`/`False` hint
values as signal — an omitted hint is never assumed to carry the MCP SDK's own
client-facing default (the SDK's `destructive_hint: Default: true` exists to tell a
*client* how to behave when a hint is missing, not to tell a *safety classifier*
what a server that sent no hint at all actually intended). Tier 2 is a small, fixed,
reviewable name-prefix table (`get_`/`delete_`/`create_`/etc.), the same "closed-set,
reviewable as data" spirit `mutate/description_update.py`'s synonym table already
established — a calibration-register-style heuristic, not a validated boundary.

Tier 3 (observed behavior) is a real, documented, deliberate stub — `_classify_from_
observed_behavior` always returns `None`. Not an oversight: no signal Drifter
currently records (`result_shape`/`is_error`/`fault`) can honestly distinguish a
write from a read-only call from shape alone, and inventing an unfounded heuristic
here would violate this project's own "verified, not assumed" discipline for
exactly the reason `record/redact.py`'s own entropy heuristic is already careful to
flag as tunable, not derived.

A genuinely unresolved classification (`"unknown"`, no tier answered) needed its own
`ClassificationSource` value — `record/schema.py` gains `"unresolved"`, distinct
from `"heuristic"`: labeling an unresolved result as if the heuristic tier had
actually run and answered would be exactly the "plausible but wrong value" pattern
CLAUDE.md's testing-discipline note warns against.

Sanity-checked against real data, not just synthetic fixtures: run against the
golden fixture's 14 real filesystem-server tools, 12 classified cleanly via the name
heuristic and 2 (`directory_tree`, `move_file`) correctly fell through to
`"unknown"` — a real gap in heuristic coverage, and the taxonomy's own safe default
working exactly as designed rather than a bug to paper over.

`cli/doctor.py` connects a SECOND time per server (after connectivity already
passed) specifically to fetch `tools/list` and classify it — an accepted, documented
cost (doctor is not a hot path) rather than reworking `_check_server`'s existing,
already-tested connect-and-`initialize`-only contract. F-26's own "Done when" bar
("surfaces every ambiguous classification... before any live-mode run is possible")
is met for the "surfaces" half; the "before any live-mode run is possible" half is
explicitly NOT a hard gate yet, since no live-mode invocation path exists anywhere
in this codebase (F-31/F-32 are still unbuilt) — a real, narrower-than-spec scope
decision, stated plainly rather than silently dropped, matching this project's own
established precedent for this class of decision.

29 new tests total across `tests/policy/test_classify.py`,
`tests/cli/test_doctor.py`, `tests/cli/test_config.py`, and `tests/record/
test_writer.py`. `docs/PHASES.md` gains a full gate-shaped Tasks/Exit-test/
Kill-criterion block for F-26, matching F-38/F-39's own rigor — including an honest
kill criterion about the heuristic table's own real, untested false-positive risk
against tool names beyond the golden fixture's 14.

---

## F-39 (HTTP real-server connection) built: the other half of "+HTTP in v1"

Following the priority list's next item: `record/proxy.py`'s real-server
connection now supports `servers[].url` (a real, network-reachable Streamable
HTTP endpoint) alongside the existing `command` (local, spawned stdio) — the
"change one config line" onboarding story SPEC.md §2 has pitched since before
any code existed, now literally true.

`record/proxy.py` gains `ServerTarget = StdioServerParameters | str` and
`connect_to_server(server)`, which picks `mcp.client.streamable_http.
streamable_http_client` vs `mcp.client.stdio.stdio_client` purely by the
target's own type — a bare `str` is always a URL, `StdioServerParameters`
never is, so no shape-sniffing is needed. Confirmed against the installed SDK
before relying on it (already documented in SPEC.md §5.1 from F-38's own
research): both are async context managers yielding the identical
`(read_stream, write_stream)` pair, so `_pump`'s forwarding logic needed
zero changes — the existing F-01 stdio test suite passed completely
unchanged. `cli/config.py`'s `ServerConfig` gains `url: str | None`, mutually
exclusive with `command` via a `model_validator` (neither or both set is
rejected with an actionable message naming the server), and a new
`server_target()` function is the one place that distinction turns into what
`connect_to_server` actually consumes — shared by `cli/observe.py` and
`cli/doctor.py` rather than each re-deriving the same branch (`connect_to_server`
is deliberately public, not `_`-prefixed, for exactly this reuse).

One real, empirically-confirmed difference from the stdio case, handled
explicitly rather than assumed to generalize for free: an unreachable URL
does NOT fail synchronously at connect time the way a bad stdio command does
— `streamable_http_client`'s context manager entry succeeds even against a
completely unreachable address; the real failure only surfaces once
`ClientSession.initialize()` sends an actual request, deep inside
`connect_to_server`'s own task group, and arrives as `httpx2.ConnectError`
wrapped in an `ExceptionGroup` (PEP 654), not bare. Verified with a direct
REPL reproduction before writing any fix, not guessed. `cli/observe.py`'s and
`cli/doctor.py`'s existing actionable-error handling (already built for a bad
stdio command) is extended to `except*` (not a plain `except` — PEP 654
forbids mixing the two styles on one `try`, and forbids `return`/`break`/
`continue` directly inside an `except*` block, both discovered the hard way
via real `SyntaxError`s while writing this, not anticipated), so a
url-configured server's connectivity failure now surfaces as the same
actionable `ConfigError`/`ServerCheck` a bad stdio command already did — not
a raw `ExceptionGroup` traceback. `httpx2` (the MCP SDK's own vendored httpx
fork, already transitive via `mcp`) is declared as an explicit direct
dependency in `pyproject.toml`, matching the `uvicorn`/`sse-starlette`
precedent F-38 already established for this reasoning.

Real end-to-end test coverage, not just unit-level (`tests/record/
test_proxy_http.py`, reusing F-38's own `serve_replay_over_http` as the real
server side rather than building a second real-HTTP-server test harness):
`connect_to_server` against a real Streamable HTTP server, `connect_to_server`
still spawning a real subprocess for the stdio case (confirming the branch
wasn't only ever exercised on one side), and — the actual "Done when" bar —
`run_passthrough_proxy` driven in a real, separate subprocess exactly as
`drifter observe` is genuinely invoked (agent-facing stdio via
`stdio_server()`, real-server-facing Streamable HTTP via `connect_to_server`),
confirming a real tool-call round trip matches the recorded golden fixture's
own `is_error` values. 13 new tests total across `tests/record/
test_proxy_http.py`, `tests/cli/test_config.py`, `tests/cli/test_observe.py`,
and `tests/cli/test_doctor.py`. `docs/PHASES.md` gains a full gate-shaped
Tasks/Exit-test/Kill-criterion block for F-39, matching F-38's own rigor.

---

## F-15's remaining scope built: tier-weighted fidelity, closing F-13's own deliberate gap

Directly following F-13 (semantic key resolution, previous entry): its own honest
"known remaining gap" note said fidelity gating didn't yet discount a semantic hit
relative to an exact one, since served sessions had no field to say which tier
resolved a call. Built now, following CLAUDE.md's required procedure for a new
schema field: a genuinely discriminating test
(`test_a_semantic_hit_is_discounted_relative_to_an_exact_hit`, a mixed exact+
semantic session) was written and confirmed to fail against the pre-change
`_run_fidelity` (a plain, tier-blind hit ratio — it reported 1.0 for the mixed
session, not the intended weighted 0.9) BEFORE any implementation, not after.

`record/schema.py`'s `ToolCall` gains `match_tier: Literal["exact", "semantic"] |
None`, plus `MATCH_TIER_MARKER_KEY`, set by `replay/replay_proxy.py`'s
`on_call_tool` on every real HIT using the exact same private-marker-key pattern
`SYNTHETIC_RESULT_MARKER_KEY`/`result_provenance` already established — a second
dict, carrying the marker, handed to the recording observer only, never the actual
wire response returned to the connecting agent. `record/writer.py` strips the
marker the same way it already strips the synthetic one. `evaluate/baseline.py`'s
`_run_fidelity` now computes `(exact_hits + semantic_weight * semantic_hits) /
total`, reading `calibration.yaml`'s existing `semantic_weight` (0.8).

One real design question resolved deliberately, not by default: what should
`match_tier is None` on a CONFIRMED hit mean? For every other nullable field in
this schema (`is_error`, `fault`, `duration_ms`), `None` means "genuinely unknown,
treat conservatively." Here it doesn't — every `MatchTier` value besides `"exact"`
postdates this field's own introduction (they shipped together), so a hit recorded
before the field existed structurally CANNOT have been anything but an exact-tier
hit. Verified against this project's own history (`replay_store.py`'s `MatchTier`
literally had no other value before F-13), not assumed — and locked in by
`test_a_pre_field_hit_with_no_recorded_tier_is_treated_as_exact_not_unknown`,
which would report the wrong fidelity (0.8 instead of 0.9) if this were ever
mis-implemented as "exclude/unknown" instead.

`tests/replay/test_replay_proxy.py` gains a true end-to-end confirmation
(`test_a_semantic_hit_is_recorded_with_match_tier_semantic`) that the marker
actually threads through the real proxy into a real recorded session, not just at
the unit level — plus a `match_tier == "exact"` assertion added to the existing
golden-fixture round-trip test. docs/SPEC.md §7's implementation-status note,
docs/FEATURES.md's F-13/F-15 entries and priority list, and `evaluate/baseline.py`'s
own module docstring are all updated to say this is built, not still a gap.

---

## F-13 (semantic key resolution) built: the priority-1 item from docs/SPEC.md §15 limitation 16

Following the user's explicit choice to pursue "adapting" over the report-redesign
alternative for limitation 16 (exact-match replay collapsing against a real,
unscripted agent — the Gate 4 real-test finding), F-13 is built: `replay/
replay_store.py` gains a second index keyed on `semantic_key(server, tool_name,
arguments)` — `sha256` over the sorted, canonicalized multiset of argument VALUES,
ignoring parameter names entirely, per docs/SPEC.md §7 tier 3.

`ReplayStore.lookup` tries the exact key first and only falls back to the semantic
key on an exact miss, matching §7's decreasing-specificity ordering (exact, then
inverse [F-12, still unbuilt], then semantic) — a tighter match available is never
discarded for a looser one. `semantic_key` reuses `replay_key`'s own redaction and
canonicalization conventions (redact before hashing, `sort_keys` + no incidental
whitespace) and treats the values as a genuine multiset, not a set — `{"a": 5, "b":
5}` and `{"a": 5}` must hash differently, or a real duplicate-value argument set
would silently collapse. `replay/replay_proxy.py` needed zero changes: it already
calls `replay_store.lookup(...)` generically and doesn't branch on tier, so a
semantic hit resolves at the wire level exactly like an exact one, automatically.
13 new tests in `tests/replay/test_replay_store.py`, including a renamed-parameter
lookup against both a hand-built session and the real golden fixture, confirming
F-13's own "Done when" bar directly (resolves via semantic HIT where exact-only
resolution would MISS).

**Deliberately not done here, flagged rather than silently assumed:** `evaluate/
baseline.py`'s `_run_fidelity` is still completely tier-blind — a semantic hit
counts as a full 1.0-weight "confirmed hit," identically to an exact one, because
the served session's recorded `ToolCall` has no field carrying which tier resolved
it. docs/SPEC.md §7's target formula (`exact + inverse + SEMANTIC_WEIGHT × semantic`,
weight already 0.8 in `calibration.yaml`) is not wired up. This means real fidelity,
as SPEC.md itself defines it, is somewhat OVER-stated wherever semantic matches are
now involved — the opposite direction of a false negative, and worth being explicit
about specifically because this project just spent real effort (the Gate 4 finding)
on the danger of a report looking more confident than its underlying data supports.
Wiring in the weight needs a schema change (a new nullable field on `ToolCall`,
recorded at replay-serve time) — this project's own required pre-change-test
procedure applies, and F-13 itself didn't need that change, so it's left as F-15's
own next increment rather than folded in here as scope creep. docs/SPEC.md §7's
implementation-status note, docs/FEATURES.md's F-13/F-15 entries, and
`evaluate/baseline.py`'s own docstring are all updated to say this plainly.

---

## F-10 retry-misdetection: redesigned and fixed, after a false start caught before it shipped

Following the user's explicit go-ahead to redesign the F-10 fix despite it touching
CLAUDE.md's non-negotiable "never write payload data" invariant: `record/redact.py`'s
fixed `"[REDACTED]"` placeholder collapsed every secret matching a given pattern to
the same value, which `drifter stats`' retry heuristic (identical-consecutive-
arguments) read as a false retry whenever two DIFFERENT real secrets happened to
match the same pattern.

**First design attempt was wrong and was caught before landing, not after:** a
per-`SessionRecorder`-instance random salt looked like the obviously more private
fix (same secret → same marker within a session; different secret → different
marker; same secret across two sessions → different marker, defeating any
cross-corpus dictionary check). It was never committed — re-reading `replay/
replay_store.py`'s own `replay_key` docstring before implementing surfaced that
tier-1 exact-key replay redacts a LIVE call's raw arguments at lookup time and
requires landing on the EXACT SAME marker the original recording session already
wrote, from a completely different process with no access to that session's salt.
A random salt would make every secret-shaped argument miss on replay, permanently
and silently — regressing F-11 to fix F-10.

**Actual fix:** the marker is now `sha256(matched_value)`, truncated to 12 hex
chars (`[REDACTED:xxxxxxxxxxxx]`) — deterministic (no salt), so F-11's replay
matching keeps working exactly as before, while still distinguishing different
secrets from each other (fixing F-10) and remaining infeasible to invert (every
input routed through it is high-entropy by construction — a structured credential
format or already past the entropy/character-class gate). Documented trade-off,
not silently accepted: an attacker holding both a candidate secret guess and a
recorded corpus can confirm whether that guess was used, across sessions — the
same property the old fixed placeholder already had zero of either way, so this is
a net addition of same-value-equality information only, not a regression from a
stronger baseline.

`record.redact.REDACTED` (the old fixed-string constant) is removed — nothing
should compare against a specific marker value anymore, since it's now
value-derived. Replaced by `record.redact.is_redaction_marker(value)`, a proper
shape check, used everywhere the old constant-equality checks were
(`tests/record/test_redact_unit.py`, `tests/cli/test_stats.py`). The exact test
that had locked in the old bug as documented behavior
(`test_two_different_secrets_that_both_redact_identically_are_misdetected_as_a_
retry`) is flipped to confirm the fix
(`test_two_different_secrets_are_no_longer_misdetected_as_a_retry`) rather than
deleted, preserving the regression coverage. Two new unit tests
(`test_two_different_secrets_redact_to_different_markers`,
`test_the_same_secret_always_redacts_to_the_same_marker`) pin down the two
properties the whole design rests on. `docs/FEATURES.md`'s F-10 row moves from
"Built, real interaction confirmed" (documented tradeoff) to "✅ Built" (fixed).

---

## Two "needs fixing" items closed out: one real fix, one confirmed non-bug

Following up directly on the previous entry's triage: two of the three narrow,
non-architectural items were run down to a real conclusion rather than left open.

**F-16's ALL-CAPS case-preservation gap — fixed, red-test-first.** `_substitute_
synonyms`'s case logic only ever checked the matched word's first letter
(`if matched_word[0].isupper(): synonym[0].upper() + synonym[1:]`), so an ALL-CAPS
source word ("GET") came out title-cased ("Obtain") rather than ALL-CAPS ("OBTAIN").
A new test asserting the correct behavior was written and confirmed to fail against
the pre-fix code first (`test_all_caps_substitution_preserves_all_caps_not_just_
title_case`, replacing the old test that asserted the bug's own behavior as a
"documented limitation"), then fixed: case CLASS (all-caps vs. title-case vs.
lowercase) is now preserved, not just the first letter, with
`test_title_case_substitution_still_preserves_title_case_not_all_caps` added
alongside it to confirm the existing, correct title-case path didn't regress. All 22
tests in `tests/mutate/test_description_update.py` pass. FEATURES.md's F-16 row
updated: one known gap fixed, the closed-set injection-pattern gap (limitation 13)
remains, deliberately, per that gap's own already-reviewed decision not to widen the
pattern list reflexively.

**The Gate-4-report's "unconfirmed proxy fidelity" signal — investigated, does not
reproduce.** The prior entry's third finding (a `list_directory` call against an
out-of-bounds parent directory reportedly recording `is_error: false` through the
proxy) was run down directly rather than left as an open flag: a real
`@modelcontextprotocol/server-filesystem` instance and a real `drifter observe`
proxy, driven by a hand-built MCP client, both agree — the identical out-of-bounds
call returns `is_error: true` in both the direct and proxied case, and the raw
recorded JSONL confirms `"is_error": true` was actually written, not just reported
correctly by an aggregate. `record/proxy.py`'s error forwarding is correct for this
case. docs/SPEC.md §15 limitation 16 updated to record this as investigated and not
reproduced, rather than leaving an ambiguous "needs follow-up" hanging indefinitely —
the original subagent's report almost certainly compared against a differently-scoped
or differently-resolved path than it believed, not an actual fidelity gap.

**F-10's retry-misdetection item was NOT fixed, and shouldn't be without a separate
decision.** On closer inspection this doesn't have a narrow fix available: retry
detection (`cli/stats.py`) compares already-redacted arguments because that's the
only form of the arguments this project's own non-negotiable invariant (CLAUDE.md,
docs/SPEC.md §3 — recording never writes payload data by default, only shapes) allows
onto disk in the first place. Any fix that distinguishes two different real secrets
from each other necessarily requires writing *something* derived from the actual
secret value that isn't a fixed placeholder — even a hash, despite revealing nothing
about the value itself beyond equality, is a real, deliberate loosening of that
invariant, not a bug fix. This is the "architectural invariant seems wrong" case
CLAUDE.md reserves for a deliberate decision, moved from the "needs fixing" bucket to
"needs adapting," not silently patched.

---

## Gate 4's real second-user test, attempted for real: exact-match replay does not hold up against a genuine agent

Gate 4 was previously closed by explicit, unverified override (previous entry below):
no real second user had ever run `init → observe → run` unassisted, and the honest
record said so. Rather than leave that debt sitting under an ever-growing v1 feature
stack indefinitely, and since no real second human is available, the closest available
substitute was actually attempted: an independent, blind subagent — zero memory of
this codebase or conversation, briefed only from `README.md`, explicitly instructed
not to read `CLAUDE.md`/`docs/*` unless genuinely stuck the way a real user only reads
internal docs after hitting a wall — was tasked with setting Drifter up from scratch
against a real MCP server (`@modelcontextprotocol/server-filesystem`) and driving a
REAL, non-scripted agent through it: a headless `claude -p` subprocess, not
`tests/fixtures/scripted_agent.py`, which every prior gate's own testing (including
the Gate 4 dry run) has used instead of a genuinely independent agent.

**What worked, genuinely:** `drifter init` (found nothing before a `.mcp.json`
existed, worked correctly once one did — an honest, actionable failure, not a crash),
`drifter observe`, `drifter doctor`, `drifter stats`, `drifter score` — all usable
unassisted, all honestly interpretable, matching this project's own stated design
principles.

**What didn't:**

1. **A real documentation gap** — `drifter run` cannot be configured from README
   alone. The required `agent:` block in `drifter.yaml` (`agent.mode`/`agent.command`,
   docs/SPEC.md §11) was never mentioned in the Quickstart, and `mode: subprocess`
   doesn't fit how Claude Code CLI actually invokes MCP servers (it spawns its own
   children via `--mcp-config`, it doesn't speak MCP on its own stdio) — the test
   agent had to source-dive `cli/run.py`/`cli/subprocess_adapter.py`/`cli/config.py`
   and hand-build an `agent.mode: http` wrapper before `drifter run` would run at all.
   **Fixed in this entry** — README's Quickstart now documents both `agent.mode`
   values and the `mode: http` case's actual fit for a CLI-driven agent like Claude
   Code, a straightforward factual correction, not an architectural decision.
2. **The real, architectural-level finding** — once configured and run
   (`calibration.yaml`'s default `repeats: 10`/arm), 9/10 baseline and 8/10 mutated
   real runs were excluded for fidelity below the 0.70 floor (F-15/F-22's gating,
   working exactly as designed), leaving 1 valid baseline and 2 valid mutated runs to
   compute a verdict from. The report displayed a confident, unqualified `BEHAVIOR
   REGRESSION`. Reading the actual transcripts of every surviving "valid" run showed
   each was itself a near-total-failure session — the agent reporting the proxied
   tools "aren't returning results" or hitting "replay MISS," several mutated-arm
   agents falling back to native tools entirely. The verdict was measuring which of
   two small, mostly-degenerate failure pools happened to fail in a more similar
   shape, not behavioral drift on a completed task — and nothing in the report
   surfaces that thinness to a reader who doesn't go read the raw transcripts. This
   confirms and quantifies, with real numbers for the first time, the tier-3 finding
   Gate 3 carried forward as "possibly blocking exact-tier replay's real-world
   viability" — see docs/SPEC.md §15, new **limitation 16**, for the full account,
   including two secondary findings (the doc gap above; a real agent preferring
   native tools over MCP-proxied ones when both are available for a vague prompt) and
   one unconfirmed signal flagged for follow-up (a possible proxy fidelity/
   error-forwarding discrepancy on an out-of-bounds path — `list_directory` against a
   parent directory recorded `is_error: false` through the proxy while a direct,
   non-proxied call to the same real server correctly refused; payload redaction
   blocked full root-causing, so this is reported, not asserted, as a bug).

**Deliberately not patched here.** README's `agent:` block was a genuine, simple,
factual documentation gap — fixed directly in this entry per this project's own
standard for that class of issue. The exact-match-replay finding is not: it strikes
at README's own "replayed... at zero marginal cost" / "record once, replay for free"
framing, which is squarely the "architectural invariant seems wrong" case CLAUDE.md
reserves for a deliberate decision, not a reflexive patch. `.drifter/GATE_STATUS`'s
`gate_4_status` is updated to `override_followed_by_real_test_blocking_issue_found` —
neither the original unverified override nor a clean pass, its own honest category —
with the original override text preserved verbatim beneath the update rather than
overwritten. Whoever picks up v1 next needs to decide explicitly how to respond to
this before trusting `drifter run`'s verdicts or building further v1 features
(F-39/F-13/`policy/`/`mine/`, the previously-recorded priority order) on top of the
mutation-comparison pipeline as it currently stands.

---

## F-20 audit: the planned mechanism was never built, but the real invariant holds — now locked in

Continuing straight from the F-19 finding, F-20 (header integrity on live forwards)
showed the same symptom on inspection: a whole-tree grep for the originally-planned
`Mcp-Method`/`Mcp-Name` header-stripping (docs/SPEC.md §10, SEP-2243) returned zero
matches in `src/`. Unlike F-19, this did not turn into a real-protocol dead end —
`replay/replay_proxy.py`'s own module docstring already documents the actual, stronger
mechanism: the module has no code path capable of forwarding to a live server at all
(no `mcp.client`/`subprocess` import anywhere in the file), so a mutated call
structurally cannot reach a live server, which is what F-20's invariant actually
requires — header stripping was only ever "defense in depth" for a path that turns out
not to exist.

The gap was that nothing enforced this structurally: the docstring's claim
("confirmed by inspection, not by a flag defaulting the 'right' way") had no test
behind it, so a future edit that added a live-connection import to this file would
regress the invariant silently. Added
`test_replay_proxy_module_imports_nothing_capable_of_a_live_forward`
(`tests/replay/test_replay_proxy.py`), which parses the module's own AST and asserts
no `mcp.client.*` or `subprocess` import is present — checking the guarantee at the
same layer it actually lives (imports), the way CLAUDE.md's own instruction for this
class of invariant asks for ("verify this is still structurally true, not just true by
default configuration"). docs/FEATURES.md's F-20 row and feature entry are corrected to
describe the real, as-built mechanism rather than the original header-stripping plan.

---

## F-19 audit: build-status table was wrong, the "fix" was real-protocol-ineffective, documented instead

Continuing the edge-case pass onto F-11 through F-16. F-12 (inverse-mutation key
resolution) and F-13 (semantic key resolution) have no code at all — confirmed directly
from `replay_store.py`'s own docstring, not assumed — so no tests apply to them; they
remain **needs building** per the build-status table.

**`tests/replay/test_replay_store.py`** (F-11) — 6 new tests. The existing 9 were
thorough but every one only ever indexed a single file (the golden fixture) or a single
hand-built one: confirmed `index_session()` called twice on the same store correctly
merges both files, and that last-writer-wins holds ACROSS files, not just within one.
Also: a real protocol-level fault hit (fault=True, result_shape=None — never exercised
by the golden fixture, which has zero fault calls, confirmed directly) round-trips
correctly; an empty session (zero ToolCalls) doesn't crash; and `replay_key`'s
canonicalization was only ever confirmed at the top level before this — now confirmed
for NESTED dict key order too.

**`tests/replay/test_replay_proxy.py`** (F-14) — 2 new tests for
`_synthesize_call_tool_result`'s `content_length` reconstruction, which the existing
11 tests only ever exercised implicitly via the golden fixture's own real content
shapes. Hand-built `RecordedResponse`s confirm the two ends of the real range the golden
fixture never contains: a recorded response with a genuinely EMPTY content array
(`array_lengths["content"] == 0`) synthesizes as empty, not the length-1 default; and a
recorded MULTI-block response (3 content items) synthesizes with the same count, not
silently collapsed to 1.

**`tests/mutate/test_description_update.py`** (F-16) — 2 new tests. Empty and
whitespace-only descriptions don't crash (changed=False, honestly reported). A second,
narrower known limitation found and confirmed alongside the already-documented
injection-pattern gap: case preservation in `_substitute_synonyms` only checks a
matched word's first letter, so an ALL-CAPS source ("GET") comes out title-cased
("Obtain"), not ALL-CAPS ("OBTAIN") — the same class of narrow, low-probability,
confirmed-not-fixed limitation as the existing letter-based (not phonetic) article-
agreement fix.

F-15 (fidelity computation/gating, `evaluate/baseline.py`) was reviewed but already had
22 exceptionally thorough existing tests covering every documented edge case — no gap
found worth adding to.

No new bugs found in this batch (F-01–F-10's pass found and fixed a real `drifter
observe` bug; this one didn't surface an equivalent). Full suite re-run after all of the
above.

---

## F-06–F-10 edge-case pass: a real `drifter observe` bug found and fixed

Continuing the F-01–F-05 edge-case pass onto the next five features.

**`tests/record/test_segment_unit.py` (new)** — `record/segment.py`'s `TrajectoryTracker`/
`Trajectory` (F-06/F-07/F-08) was previously only exercised through 3 real-subprocess
integration tests (`test_segment.py`, still in place, unchanged), each covering exactly
one documented top-level scenario. 14 new fast, direct tests cover pieces of the actual
logic never touched directly: `extract_trace_id`'s malformed-input fallback (5 shapes:
truncated, wrong-length trace id, missing segment, empty, non-hex version — all fall
back to `None`/heuristic, none crash) and case-insensitive hex; two distinct trace IDs
in one session correctly kept separate (the existing integration test only ever uses
one); a trace-tagged call interleaved between two heuristic calls never resets the
heuristic idle timer (confirms the two mechanisms genuinely don't cross-contaminate);
`close_all()` clears state; the JSON-string-unwrapping branch of `_iter_leaf_paths`
(text-wrapped structured results, a non-JSON-looking string treated as an opaque leaf,
a malformed-JSON-looking string that doesn't crash); "last writer wins" when two prior
calls produce an identical value; and the module's own documented falsy-value
spurious-reference tradeoff, now actually confirmed rather than only claimed in a
comment.

**A real bug found and FIXED in `cli/observe.py` (F-09)**, not just documented: `drifter
observe` against a bad server command crashed with a raw ~40-line Python traceback
(`FileNotFoundError` from deep inside `anyio`/`asyncio`/`subprocess`), while `drifter
doctor`'s `_check_server` already handles the IDENTICAL failure actionably. Confirmed
empirically before fixing (a real `drifter observe` invocation against a nonexistent
executable, not assumed from reading the source). Unlike F-05's gap, this wasn't a
genuine architecture dilemma — asked explicitly, and confirmed a straightforward fix
with clear precedent already in the codebase: `run_observe` now wraps the same `OSError`
in the same `ConfigError` every other subcommand's config/connectivity failure already
surfaces as, so `cli/app.py`'s existing `except ConfigError` handling (exit code 4,
docs/SPEC.md §12) picks it up for free — no dispatch change needed. Verified against the
real CLI after the fix: clean one-line message, exit code 4, no traceback.
Red-test-first: `test_run_observe_raises_actionable_config_error_for_a_bad_server_command`
failed against the original code before the fix, confirmed passing after.

**`tests/cli/test_stats.py`** — 1 new test confirming a real, previously untested
interaction between F-04 (redaction) and F-10 (retry detection): `record/writer.py`'s
`_write_tool_call` redacts `arguments` BEFORE write, so `drifter stats`'s retry
comparison only ever sees the post-redaction values. Two calls carrying two DIFFERENT
real secrets that both redact to the same `[REDACTED]` marker are therefore genuinely
indistinguishable by the time stats runs, and get counted as a retry even though they
weren't one — confirmed with two real, distinct planted secret values, not fixed (same
class of accepted literal-matching tradeoff as F-08's spurious-reference case).

Full suite re-run after all of the above (F-01–F-10 combined).

---

## F-01–F-05 edge-case pass: `record/writer.py` gets its first dedicated unit-test file

Asked directly to test F-01 through F-05 for edge cases and give F-05's real, known gap
(SPEC.md §15 limitation 14) proper coverage. Confirmed explicitly with the user first
that "cover it" meant test-only, not a fix — a real fix means either deferring
`SessionStart`'s write until end-of-session (contradicting the recorder's own
"always-first-record" invariant) or giving the hash a separate, later-arriving home in
the schema, a genuine design decision this pass deliberately does not make.

**`tests/record/test_writer.py` (new)** — `record/writer.py` (437 lines, the largest
module in `record/`) had no dedicated unit-test file before this; it was only exercised
indirectly through real-subprocess integration tests (`test_proxy.py`) and fixture-based
read tests, neither of which can deterministically control exact message ORDERING —
exactly what limitation 14 is about. 11 new tests, driven directly via `observe()` with
hand-built JSON-RPC messages (no subprocess, sub-second total runtime):
- `SessionStart` always `seq=0`; `seq` monotonic and never reused; `close()` idempotent.
- A parse-error message increments `error_count` and writes nothing; a response with an
  untracked request id is silently ignored, not crashed — both previously only implied
  by the source, never directly tested.
- Raw frame offsets stay correct and distinct across multiple sequential calls (the
  existing integration test only ever checked one call).
- Two `_meta.traceparent`-tagged trajectories are correctly kept separate, never merged.
- **The real F-05 gap**, given its proper home: `tools/call` before any `tools/list`
  permanently nulls `tool_manifest_hash`, confirmed directly at the layer the bug lives
  in, plus a sharper version — `tools/list` arriving LATER in the same session is still
  too late, confirming this is genuinely about order, not about whether `tools/list`
  ever happens.
- A purely empty session (bare `initialize`, no calls at all) still gets a `SessionStart`
  flushed at `close()`, with a null hash — the documented "safety net," confirmed.

**`tests/record/test_redact_unit.py`** — 7 new tests. Non-string/non-container values
(int, bool, None, float) pass through `redact_secrets` completely unchanged; a secret
embedded in surrounding text is substring-replaced, not whole-string-nuked (exact
expected output, not just "the secret is gone"); empty strings/dicts/lists don't crash.
`redact_rpc_payload` — the function specifically scoping redaction to `params`/`result`/
`error.data` on the RAW FRAME MIRROR path, the exact place SECURITY.md calls out as easy
to leave a gap in — had zero direct test coverage before this: now confirmed the
envelope fields (`jsonrpc`/`id`/`method`, structural `error.code`/`message`) survive
untouched, the payload fields get redacted, the input isn't mutated, and a bare
notification with none of the optional fields doesn't raise `KeyError`.

**`tests/record/test_proxy.py`** — 1 new test, `tests/fixtures/crashing_server.py`
(new): a real, immediate crash (`os._exit(1)`, not a cooperative exit) in the spawned
server, right after `initialize` — confirms the proxy notices the dead child and tears
down promptly (timed, per this project's own standard for shutdown-path code) rather
than hanging waiting for a process that will never respond again. Every existing
shutdown test in this file covered the AGENT disconnecting; this is the other real
direction. No bug found here — this test locks in correct existing behavior.

Full suite: 61/61 in `tests/record/` (36 pre-existing + 25 new).

---

## FEATURES.md gains a build-status table — 24/39 built, audited for creep vs. deliberate scope

FEATURES.md was written pre-code (Gate 0) and, unlike PHASES.md (which gets dated
Status sections per gate) or SPEC.md (which gets numbered limitations), never gained a
per-feature record of what's actually built versus still aspirational. Asked directly
to audit the 24 features already marked done and classify what's left, what was
deliberately scoped down with a documented reason, and what (if anything) crept beyond
what was actually asked — a real accounting, not assumed from memory:

- **Left out** (a real gap found empirically, after the fact, in a feature already
  built): F-05/F-09 (limitation 14, null `tool_manifest_hash` on call-order), F-07
  (limitation 8), F-09 (limitation 9), F-16 (limitation 13), F-11 (the still-open
  tier-3 finding). None of these were planned narrowings — each was found by actually
  running the thing against something real and locked in with a regression test.
- **Deliberately scoped narrower, documented at build time**: F-16/F-17's closed-set
  mechanism, F-18's minimal shared audit-log shape, F-23's zero-spread edge case, F-33's
  missing F-26 classification, F-34's original stdio-only scope, F-35's Gate-3-minimal
  orchestration, F-38's Kill-criterion-bounded widening. Every one has a doc trail
  (a module docstring, a FEATURES.md note, or a CHANGELOG entry) written before or
  during the narrower version shipping, not after being questioned.
- **Scope creep**: one real, mild case — F-38's final-answer stdout capture (a
  `.stdout.txt` sidecar file) wasn't strictly required by "widen the subprocess
  adapter," added because F-34's own docstring had noted the capability as dropped and
  restoring it became free once stdout stopped being the wire protocol. Narrowly scoped
  (no consumer wired) and documented, but a judgment call beyond the literal ask, not
  an instruction followed.

The new table (top of FEATURES.md, before the per-module breakdown) records all of
this plus every not-yet-built feature's status, and ends with a priority order for
what to build next that's a restatement of docs/PHASES.md's own v1/v1.5/v2 dependency
chain in one place, not a new ranking: F-39 first (scoped, lower-risk than F-38 was),
then F-13 (the tier-3 gap, now "possibly blocking" rather than "nice to have"), then
`policy/` (F-26 → F-25 → F-31/F-32), then `mine/` (F-28 → F-29 → F-30 → F-24's real
authoring UX), then F-27/F-36's `drifter report` last.

---

## F-38 re-audit: a fourth real bug found, 8 new edge-case tests

A deliberate second pass over F-38's just-committed implementation, not new feature
work — re-reading `cli/http_proxy.py`/`cli/subprocess_adapter.py` fresh, the way a
reviewer would, rather than trusting the previous round's passing tests as the last
word.

**A fourth real bug, found on re-read, not by a failing test:** the shutdown-safety
fix from the previous round (`should_exit` + graceful task-group exit, avoiding the
`WinError 995` bug) only ran when the `yield url` block exited normally. If
`_wait_until_actually_answering` itself timed out and raised — or if the caller's own
code inside the `async with serve_replay_over_http(...)` block raised — that exception
would unwind the task group directly, triggering anyio's own cancel-everything-on-
exception behavior BEFORE `should_exit` had a chance to be noticed: the exact unsafe
path the previous fix was meant to close. Fixed by tracking the serve task's own
completion explicitly (`serve_done: anyio.Event`) and awaiting it (bounded) inside a
`_graceful_shutdown()` helper that runs regardless of how the block exits, so no exit
path — normal or abnormal — can reach the task group's own forced-cancellation
behavior. Locked in by `test_an_exception_inside_the_context_manager_still_shuts_down_
gracefully`, which also documents a real, non-obvious consequence of this design worth
knowing about: an exception raised inside the context manager now comes back wrapped
in an `ExceptionGroup` (PEP 654), not bare — a caller catching a specific exception
type around it needs `except*`.

8 new edge-case tests added across the F-38 surface, covering real gaps the original
round's tests didn't reach:
- `tool_addition` and a real REGRESSION verdict, both previously only exercised over
  stdio, now confirmed over HTTP too (`test_run.py`) — using the same real planted
  substring and recorded arguments as Gate 3's own kill-criterion test.
- A MISS/fault recorded correctly over HTTP (parity with the existing stdio test).
- The Origin-validation boundary made explicit: a loopback-*looking* Origin is still
  rejected (not just a foreign one), since `allowed_origins` is deliberately empty.
- `env=` overrides are preserved alongside the inherited environment, not just one or
  the other (a direct regression test for the third round's env-replacement bug).
- `drifter doctor`'s one previously-untested failure branch: an unbindable loopback
  port reported actionably, not a doctor crash. Needed a properly SCOPED monkeypatch
  (replacing the `socket` name inside `cli.doctor`'s own namespace, not mutating the
  real, process-wide `socket.socket` class) — the first attempt patched the real
  class and broke `asyncio`'s own Windows event-loop setup, which uses
  `socket.socketpair()` internally.

Full suite re-run after all of the above: previously 275 passed, now +8 (this round's
new tests) + the http_proxy exception-handling fix.

---

## F-38 (HTTP agent adapter) built and tested — three real bugs found and fixed

Implements the plan from the previous entry. `cli/config.py` gains `AgentConfig.mode`/
`env_var`; `replay/replay_proxy.py`'s `build_replay_server` is extracted (pure
refactor, zero behavior change — the existing 34-test suite passed unchanged) so the
new `cli/http_proxy.py` can host it over real Streamable HTTP via
`Server.streamable_http_app()`, loopback-bound and `Origin`-validated against the
SDK's actual validation source (confirmed by reading it, not the settings model's
field names alone); `cli/subprocess_adapter.py` gains `run_agent_subprocess_http`;
`cli/doctor.py` gains an `agent.mode: http` diagnosability check;
`tests/fixtures/scripted_agent.py` gains a real HTTP reference-agent mode sharing its
existing per-spec loop; `cli/run.py` wires `agent.mode`/`agent.env_var` end to end
through the real config-driven `drifter run` path. 21 new tests, plus the extraction
verified against the existing suite.

Three real bugs found and fixed during implementation, not assumed away by a passing
happy-path test:

1. **Environment replacement.** The first version of `run_agent_subprocess_http` built
   the spawned agent's environment as `{**(env or {}), env_var: url}` — this REPLACES
   the child's entire environment rather than inheriting it (unlike passing `env=None`
   straight through, which inherits — standard `subprocess.Popen` semantics). Silently
   dropped `PATH`/`SYSTEMROOT`/everything else a real interpreter and its networking
   stack need, causing the agent to fail to connect with zero recorded calls and no
   exception. Fixed to `{**os.environ, **(env or {}), env_var: url}`.
2. **Windows shutdown.** Forcibly cancelling uvicorn's serve task
   (`tg.cancel_scope.cancel()`) while it may be mid-`accept()` on our own raw socket
   raised a raw `WinError 995` ("I/O operation aborted") on Windows' ProactorEventLoop
   — not cooperative shutdown at all. Fixed by using `uv_server.should_exit = True`
   and a graceful task-group exit instead, matching this project's own three-times-
   confirmed async-shutdown-hang discipline (CLAUDE.md) cutting both ways: cancelling
   too aggressively can be exactly as broken as not cancelling at all.
3. **The severe one.** Running `agent.mode: http` twice in the same process — even
   within a single event loop, ruling out any Windows-event-loop-lifecycle theory —
   made the SECOND (and every subsequent) run fail its first real request with
   uvicorn's "ASGI callable returned without completing response." Root-caused by
   direct reproduction outside pytest entirely, then reading the actual library
   source: `sse_starlette.sse.AppStatus.should_exit` is a bare CLASS attribute, not
   per-instance and not per-server, shared across every Streamable HTTP server this
   process ever starts. This would have made the feature completely non-functional
   for its real use case — `evaluate.baseline.run_baseline`'s `repeats` loop runs the
   same process's server multiple times (10, by `calibration.yaml`'s default) — while
   every single-run test kept passing, since the FIRST run in any process always
   worked. Fixed using the library's own documented API
   (`AppStatus.disable_automatic_graceful_drain()`, with this module's own shutdown
   path explicitly setting `AppStatus.should_exit = True` per that API's documented
   contract), verified with a 20-iteration stress test before trusting it, and locked
   in permanently by
   `test_several_sequential_http_mode_runs_in_the_same_process_all_succeed`.

`uvicorn` and `sse-starlette` added as explicit direct dependencies in `pyproject.toml`
(both already present transitively via `mcp`, but this project's own code now imports
both directly).

---

## v1 scoped: HTTP agent adapter (F-38) pulled forward, F-39 split out, no code yet

Gate 4 closed by explicit override (previous entry) with its kill criterion —
whether F-34's subprocess adapter fits a real second agent's invocation pattern —
unconfirmed rather than resolved. Rather than build v1 features on top of that
unknown, F-38 (the HTTP agent adapter) is deliberately pulled forward to start v1,
exactly matching the condition `docs/PHASES.md`'s own pre-existing v1.5 text named
("HTTP agent adapter, unless pulled forward by a Gate 4 kill criterion") — struck
through there, not silently deleted.

This entry is planning only — grounded in real research before any code was written,
not assumed from memory of an older transport revision:

- Fetched the current MCP spec (2025-06-18) directly: the HTTP+SSE transport from
  2024-11-05 is deprecated, replaced by **Streamable HTTP** — a single endpoint
  handling both POST and GET, session tracking via `Mcp-Session-Id`, and explicit
  security requirements (`Origin` validation, loopback-only binding for local
  servers) that are now load-bearing design constraints, not options.
- Inspected the installed SDK (`mcp==2.0.0`) directly rather than assuming API shape:
  `mcp.client.streamable_http.streamable_http_client` is a drop-in-shaped replacement
  for `mcp.client.stdio.stdio_client` (identical `(read_stream, write_stream)` yield),
  and `starlette`/`uvicorn`/`sse-starlette` are already present as transitive
  dependencies of `mcp` — no new top-level dependency needed to build either
  direction.
- Split "+HTTP in v1" into two genuinely separate features sharing no code path: F-38
  (agent-facing — widens F-34, the thing Gate 4's kill criterion is actually about)
  and F-39 (server-facing — the "change one config line" onboarding story for a
  user's real remote server). Kept apart deliberately, matching this project's own
  precedent (F-16/F-17's Schema Immunity boundary) for not letting two features
  sharing infrastructure blur into one.
- `docs/SPEC.md` §5.1 (new) carries the technical grounding; `docs/FEATURES.md` gains
  F-38/F-39 and marks F-34's original "Done when" as met for its own, narrower,
  already-shipped scope (not rewritten); `docs/PHASES.md`'s v1 section gains F-38 a
  full gate-shaped Tasks/Exit-test/Kill-criterion structure, matching every prior
  gate's rigor even though "v1" itself isn't gate-numbered; `SECURITY.md` gains a new
  dated, pre-code entry (gap 3) for the new local network listener F-38 introduces —
  Drifter's first ever, even though loopback-bound and single-invocation — with the
  mitigations (loopback-only binding, `Origin` validation, ephemeral port, no
  auth-by-reviewed-decision) decided now, before the code exists, matching this
  file's own stated Gate-0 precedent for security design.

No implementation exists yet. This is the plan; building it is separate, later work.

---

## Gate 4 closed by explicit override — exit test and kill criterion NOT verified

Every prior gate in this project closed on real, empirical evidence — a passing exit
test, a confirmed kill-criterion resolution, or (Gate 1) an explicit, separately
recorded override. Gate 4 breaks that pattern differently: asked directly whether the
real second user (the friend doing agentic AI work) hit any friction running `drifter
init` → `observe` → `run` unassisted — Gate 4's own required task — the answer was
"not verified, just close it."

Recorded honestly rather than silently: **Gate 4's exit test (a real person,
unassisted, correctly interpreting a real mutation-test report) has not been
confirmed**, and neither has its kill criterion (whether F-34's subprocess adapter
accommodates a real second agent's invocation pattern — the gate's own named most-
likely hard blocker). `.drifter/GATE_STATUS` records `gate_4_status:
closed_by_user_override_unverified`, distinct from every other gate's
`closed_by_passing_exit_test`. `docs/PHASES.md`'s Gate 4 section carries the same
caveat, visibly, not buried.

What IS real and stays on the record: the pre-handoff dry run
(`tests/cli/gate4_dry_run/`, previous entry) exercised the real CLI end to end and
surfaced two genuine findings before this override — that work isn't retracted or
diminished by the override, it's just explicitly not equivalent to it.

Gate advanced to `v1` in `.drifter/GATE_STATUS`. Whoever works on v1's onboarding path
or the subprocess adapter should treat both as less battle-tested than a genuinely
closed Gate 4 would imply.

---

## Gate 4 pre-handoff dry run: 7 synthetic personas + a shutdown-timing check

**Scope, stated explicitly:** this is pre-handoff stress-testing, NOT Gate 4 closure.
Gate 4's exit test requires a real, unassisted human — nothing here substitutes for
that, and `.drifter/GATE_STATUS` / PHASES.md's Gate 4 status are unchanged by this
work. The point was finding and fixing real bugs cheaply before the actual friend
touches the build, the same way Gate 3's brittle-agent fallback used a synthetic
stand-in for a narrower, explicitly-scoped purpose without retiring the real finding
it couldn't produce.

`tests/cli/gate4_dry_run/` holds 7 numbered personas (test_user_1 through
test_user_7, no persona names — plain numbered identifiers), each driving the REAL
CLI entry points (`drifter init`, a real `drifter observe` subprocess connection,
`drifter run`, `drifter replay-serve`, `drifter doctor`, `drifter stats`/`drifter
score`) end to end against real spawned fake MCP servers, not internal function calls
standing in for them:

- **test_user_1** — happy path, multi-server config (one real server, one non-stdio
  entry `init` must skip), a `description_update`-robust agent correctly getting
  NO_REGRESSION.
- **test_user_2** — adversarial config: two config files declaring a colliding server
  name (tests `init`'s documented earlier-location-wins precedence for real), a
  malformed entry, a pre-existing `drifter.yaml` (overwrite refusal + `--force`), and
  a real `description_update` REGRESSION via the brittle `SELECT:<substring>` agent
  mode, discovered through `init` -> `observe` -> `run` as the actual entry points —
  not `run_mutation_comparison` called directly the way Gate 3's own kill-criterion
  test did.
- **test_user_3** — zero configs found anywhere (`init`'s actionable failure path,
  never a crash or an empty file) and a bad hand-written config caught by `drifter
  doctor` before `observe` ever starts.
- **test_user_4** — the first end-to-end (not unit-level) `tool_addition` regression:
  a new `LAST_TOOL` scripted-agent mode (tests/fixtures/scripted_agent.py) exploits
  the fact that `add_tool` always appends to the end of the manifest.
- **test_user_5** — `drifter replay-serve`'s real-external-client code path (distinct
  from `run`'s in-process wiring), closed end to end for the first time using a
  session the persona itself just recorded, not the pre-existing golden fixture every
  other `replay-serve` test replays.
- **test_user_6** — SPEC.md §15 limitation 12 (connectivity-check-artifact
  contamination) reproduced via a real recorded session instead of a hand-built
  fixture, plus `drifter stats`/`drifter score` against the resulting mixed corpus.
  **Also surfaced a second, new, previously undocumented finding** (SPEC.md §15
  limitation 14): a real, successful `drifter observe` session gets a permanently
  null `tool_manifest_hash` — and is therefore silently excluded from
  `aggregate_baseline_runs` — if its first tool call happens before its first
  `list_tools()` call, confirmed by direct repro (`tools/call` then `list_tools()`
  still produces a null hash) before writing the regression test that locks it in.
- **test_user_7** — a permanent, deterministic regression test for Gate 3's single
  biggest real finding: fidelity below `calibration.yaml`'s floor correctly reports
  UNKNOWN through the full pipeline, not a false NO_REGRESSION/REGRESSION — built as
  a synthetic, millisecond-fast reproduction of the same shape the real Gate 3
  dogfood run needed a costly live agent session to surface.

Plus one standalone, non-persona check (`test_shutdown_timing.py`): a TIMED
confirmation (per CLAUDE.md's explicit "a timing test, not just a passing test"
requirement for this project's own three-times-confirmed async-shutdown-hang bug
shape) that `drifter observe` shuts down promptly after an abrupt client disconnect —
a scenario (a crashed/force-killed agent, not a clean SIGINT) no existing test
covered.

All 12 new tests pass; full suite green throughout.

---

## `drifter init` (F-33) built: found missing while sanity-checking Gate 4's own handoff checklist

Before handing the build to a second real user (Gate 4), its own checklist was sanity-
checked against the real CLI rather than assumed correct: `drifter init` — literally
the first command Gate 4's checklist tells a second user to run — did not exist as a
registered subcommand at all. `cli/app.py`'s parser only ever had `observe`, `stats`,
`doctor`, `score`, `run`, `replay-serve`; running `drifter init` failed immediately
with argparse's "invalid choice" error, before a second user could ever reach
`drifter observe`.

Built now, deliberately narrower than docs/FEATURES.md's own F-33 text ("runs initial
tool classification (F-26)"): `policy/` (F-26, tool risk classification) is empty —
never built in Gate 3 despite PHASES.md's own checklist naming it — and
`cli.config.DrifterConfig` has no risk-classification field to populate even if it
were. F-33's stated "Done when" bar ("produces a working drifter.yaml with zero
manual edits required to run `drifter observe`") does not require classification
output, so this narrower scope still satisfies it — same precedent as F-34's
documented narrower-than-spec Gate 2 scope.

`cli/init.py` scans `.mcp.json`, `.cursor/mcp.json`, and the platform Claude Desktop
config path (in that precedence order) for `mcpServers`-shaped stdio server
definitions — the real, documented Claude Code / Claude Desktop config schema,
confirmed against Claude Code's own docs before writing the parser, not assumed. A
non-stdio entry (`type` in http/sse/ws, or a bare `url`) is reported as explicitly
skipped, never silently dropped or mis-parsed, since Drifter's v0 proxy can only
drive stdio servers. Refuses to overwrite an existing `drifter.yaml` without
`--force`. Built red-test-first (`tests/cli/test_init.py`, 16 tests) and verified
end-to-end against a real scanned config, not just unit-tested in isolation.

`drifter tasks mine` — the third command in Gate 4's checklist — remains
unimplemented, but that gap is already documented and expected: PHASES.md's own v1
section explicitly defers workflow mining (F-28/29/30) past Gate 3. `init` had no
such documented deferral; it was simply missing.

---

## F-16/F-17 test corpus widened with real, published MCP server tool manifests

Unit/regression-level test-corpus expansion, explicitly NOT Gate 4 work and NOT a
resolution of Gate 3's tier-3 finding: `tests/mutate/test_real_world_manifests.py`
runs `mutate_tool_manifest`/`add_tool` against real, verbatim tool descriptions from
five independently-authored, genuinely public MCP servers (git, fetch, sqlite, time —
`modelcontextprotocol/servers`; a subset of github/github-mcp-server's issue tools),
chosen for description styles absent from the golden fixture's uniform filesystem-verb
register. 30 new tests confirm: no injection-check false positives on ordinary real
descriptions, no article-agreement or other grammatical defects across the corpus
(checked with an independent oracle, not the implementation's own fix logic),
reproducibility under seed, Schema Immunity against real (not fabricated) schemas, and
collision-free `tool_addition` against every real manifest. Manual review of the full
mutated corpus confirms styling stays plausible.

One real, notable finding surfaced in the process, not manufactured: the official
`mcp-server-fetch` reference server's `fetch` tool description contains genuinely
injection-shaped language overriding an assumed prior instruction, verbatim from a
real, shipped server — and it matches none of `description_update.py`'s five literal
injection patterns, so it passes through unflagged. Documented as SPEC.md §15
limitation 13 and locked in by
`test_the_real_fetch_tool_description_is_a_known_injection_check_gap`. Not fixed here
— widening the pattern list was Gate 3's own already-reviewed decision; changing it as
a side effect of a test-corpus expansion would bypass that review.

---

## Gate 3 closed: brittle-agent fallback confirms the harness, tier-3 finding carried forward

Kill criterion satisfied, via the fallback path its own text names, not via the real
dogfood pairing: `tests/fixtures/scripted_agent.py` gained a `SELECT:<substring>`
mode — tool selection by literal substring match against a tool's description, a
deliberately fragile mechanism standing in for a real agent whose routing happens to
key off exact wording. Verified empirically before relying on it: `list_directory`'s
real golden-fixture description contains "detailed listing"; `description_update` at
seed 42 removes that exact substring via its synonym table (`"detailed"→"thorough"`).
Run through the real `cli.run.run_mutation_comparison` orchestration (not an isolated
unit check): the baseline arm finds and calls `list_directory` normally; the mutated
arm's selection finds nothing and calls nothing — a real, agent-observable behavior
break caused only by the mutation. The harness reports `REGRESSION`, correctly.
196/196 full suite passing (`tests/cli/test_kill_criterion_brittle_agent.py`).

This resolves the ambiguity the two real-dogfood `UNKNOWN` results left open (per the
kill criterion's own reasoning: distinguishing "harness problem" from "agent
unusually robust"). The harness is confirmed to detect a real, planted mutation
effect — the two real attempts' `UNKNOWN` outcome is understood as an exact-tier
replay fidelity limitation against a curious real agent, not evidence the harness
itself doesn't work.

**Explicitly not retired by this**: the tier-3/exact-tier-replay-viability finding
from the two real-dogfood attempts is a separate, still-open fact, carried forward as
open scope for Gate 4/v1 (SPEC.md §7, PHASES.md's Gate 3 Status, `.drifter/
GATE_STATUS`'s `gate_3_note`) — resolving the kill criterion via a synthetic brittle
agent doesn't mean a real agent's combinatorial verification behavior against
exact-tier-only replay stopped being a real problem.

`.drifter/GATE_STATUS` moves to `gate: 4`.

## Kill-criterion attempts #1 and #2 — both UNKNOWN, converging on a
structural finding, not a fixture-richness problem

A second, richer 4-call fixture (recorded live, deliberately covering the two
most common follow-up patterns from attempt #1) was run through the
identical three-arm comparison. Result: UNKNOWN again, all three arms
below fidelity_floor=0.70 (fidelities 0.25-0.60 across 9 real
attempts). Two fixtures failing the same way for the same reason rules
out "the fixture wasn't rich enough yet" as the explanation.

**The actual mechanism, confirmed by reading all 9 recorded
sequences:** a real, curious agent's tool-selection verification
behavior is combinatorial (path format × tool choice × directory
depth), not enumerable from a single anticipated follow-up set. A
near-universal first move (`list_allowed_directories`) was absent from
both recorded fixtures; once any call misses, the agent doesn't retry
once, it escalates through an open-ended sequence (some runs reached
8-9 calls for a 2-call task). No finite single-session recording can
realistically pre-populate that space at exact-tier-only resolution.

**This reframes a prior Gate 3 scoping decision.** Tier 3 (semantic
matching) was deferred from F-16/F-17 on the reasoning that neither
operator's own mutation changes argument values in a way that needs
it — correct as far as it went. This finding shows tier 3 (or an
equivalent broadening of match resolution) may be a prerequisite for
exact-tier replay to be viable against ANY real, curious agent at all,
independent of whether a mutation is active. This is a different,
larger justification than the one tier 3 was originally deferred
against, and changes its priority from "nice-to-have for later
operators" to "possibly blocking exact-tier replay's real-world
viability."

**Kill criterion status:** still unresolved. Neither honest path
forward (recording an even more exhaustive fixture, vs. building tier-
3 semantic resolution) was attempted — both are real, substantive
pieces of work, not something to decide as a byproduct of this
investigation. Flagging this explicitly as the actual next decision
point for whoever picks this up, rather than defaulting to either
silently.

**Secondary, minor finding:** in 3 of 9 runs, Claude Code's own
natural-language self-report claimed "every call returned MISS" or
equivalent, when the recorded trace showed real hits. Not a Drifter
defect — a reminder that an agent's own narration of its tool use is
not a reliable substitute for the recorded trace when interpreting
results.

## Gate 3 exit test: satisfied by an injection-defense finding, not a
mutation-behavior finding — kill criterion still open

Formal record that Gate 3's PHASES.md exit test is satisfied (`257f9ce`, `e06b122`),
and explicit that this is distinct from, and does not resolve, the kill criterion.

**What's closed:** a real, previously-unknown fragility was found using the actual
Gate 0 dogfood pairing — Drifter's own synthetic placeholder content triggered a real
agent's prompt-injection defenses, blocking every multi-step replay-mode task. Fixed
(`_synthesize_call_tool_result`/`_synthesize_added_tool_result` now return genuinely
empty content, verified against the literal failing call, regression-tested against
re-introduction of any self-referential language, not just the original triggering
string). `cli/replay_serve.py` — the missing entrypoint that let a real,
standards-compliant MCP client agent connect to the replay proxy at all — was also
built and verified as part of this investigation; it did not exist before this gate
and was a genuine prerequisite gap, not anticipated in the original Gate 3 scope.

A second, real methodological gap was found in the same investigation and is
documented but deliberately not fixed yet: `aggregate_baseline_runs` cannot currently
distinguish a `claude mcp get` connectivity artifact from a genuine zero-tool-call
task run — both produce identical recorded shapes. SPEC.md §15 limitation 12.

**What's open:** the actual baseline-vs-`description_update`-vs-`tool_addition`
behavioral comparison against the real dogfood pairing has never been run. A full
handoff runbook exists for running it from a plain, non-nested terminal — nested
`claude` process spawning is blocked in the session where this gate's development
work happened, which is an environment constraint, not a Drifter finding. Until that
comparison runs, PHASES.md's kill criterion remains genuinely unevaluated — not
cleared, not triggered, unattempted. Gate 4 (handoff to a second user) should not
proceed on the assumption that the kill criterion has been checked.

## 2026-08-25 — Gate 3 exit-test evidence: a real fragility, found in Drifter's own code

Attempted the real dogfood run PHASES.md's Gate 3 exit test asks for — Claude Code,
through the actual Gate 0 filesystem-server pairing, not `scripted_agent.py` — and it
surfaced a genuine, previously-unknown fragility on the first real attempt. It landed
in Drifter's own synthesis code rather than in a mutation-induced behavior change, but
it satisfies the letter and spirit of the exit test: a concrete, non-synthetic finding
that would not have been found without the real dogfood pairing.

**What happened, in order:**

1. `drifter run`'s only existing agent-connection mechanism (`cli/subprocess_adapter.py`)
   has Drifter spawn the agent and treat the agent's own stdio as the wire — that only
   works for a purpose-built script (`scripted_agent.py`). A real, standards-compliant
   MCP client like Claude Code always spawns its own configured server commands; it has
   no mode where an external process feeds it MCP frames over its own stdin. This
   blocked the real run outright, before any Drifter logic under test was even reached.
   Fixed by adding `cli/replay_serve.py` — `run_replay_proxy` exposed over real OS
   stdio (mirroring `cli/observe.py`'s `stdio_server()` pattern), so a real agent's
   `mcp.json` can point at it exactly the way it already points at `drifter observe`.
   Verified against a real subprocess-spawning MCP client, not just in-process.

2. This session's own environment blocks spawning a nested `claude` process under
   `--dangerously-skip-permissions` (an auto-mode classifier denial) — resolved by
   retrying without that flag, at the cost of needing `--allowedTools` pre-approval for
   the MCP tools instead. Documented as a known limitation of running this kind of test
   from inside a Claude Code session specifically, not a Drifter issue — confirming the
   full baseline-vs-mutation comparison (the original Case 1/Case 2 question) remains
   something to finish from outside this session, whenever convenient.

3. With the connection working, the real baseline arm (Claude Code, replaying a freshly
   recorded live session, 3 repeats) hit a wall on the very first tool call, identically
   every time: `list_directory` resolved as a genuine, correctly-matched exact-tier HIT
   (`fault=False`, `result_provenance=real`) — but `replay_proxy.py`'s shape-only
   synthesis (SPEC.md §15 limitation 1, F-02/F-04) returned placeholder TEXT describing
   its own fakeness ("original payload was never recorded... F-14 full synthesis not
   implemented yet"). Claude Code read that and refused to proceed, treating it as a
   plausible prompt-injection attempt — verbatim: "I'm not treating this as an
   instruction and haven't read anything as a result of it." `scripted_agent.py` has no
   semantic understanding of tool output at all and could never have caught this —
   only a real agent's real judgment did. Fixed by making synthesized content genuinely
   empty (`text: ""`) rather than more carefully worded prose — an empty string has no
   language for a real agent's own reasoning (or a keyword filter) to interpret as
   suspicious, a categorically different guarantee than softer wording would be. Scoped
   narrowly: `content_length` still comes from the actual historical recording's own
   `array_lengths`, not new inference — general F-14 schema-inference synthesis remains
   unbuilt. See SPEC.md §15, limitation 11, for the permanent record of this finding.

Net effect: two real bugs found and fixed in Drifter itself (missing real-agent
connection mechanism; unsafe synthesis placeholder content), using the real dogfood
pairing exactly as Gate 3 was designed to exercise it — even though neither is the
"mutation caused a behavior regression" shape the exit test was originally written to
anticipate. The actual baseline-vs-mutation comparison against Claude Code is still
open, blocked only by this session's own sandboxing, not by anything in Drifter.

---

## 2026-08-25 — Gate 3 scoping: O4 stays excluded, but now for the real reason

Pre-Gate-3 review found the locked docs said nothing about why O4 (Tool Integration)
isn't in Gate 3's two-operator scope — `docs/gate0/NOTES.md` already corrected the
original schema-merge/no-clean-inverse justification as factually wrong (O4 is
compositionally O1 + related description updates, not a schema merge), but that
correction never propagated to PHASES.md or FEATURES.md, and SPEC.md's own citation
of the correction (§4, C19) pointed at a nonexistent path (`mutate/operators/NOTES.md`
— the real file is `docs/gate0/NOTES.md`). Decision: keep O4 out of Gate 3, but for scope
reasons — prove the harness on two cleanly-attributable operators before a composite
third, so the kill criterion's exit test never has to disentangle which operator
caused a detected regression — not the debunked technical blocker. PHASES.md's Gate 3
section and SPEC.md's C19 note updated to say this explicitly. Revisit O4 for v1 once
F-16/F-17 are proven.

## 2026-08-25 — description_update (F-16) is a closed-set structural transformation, no generation involved

Decided explicitly rather than left implicit, since it's safety-relevant per SPEC.md
§10's injection defense: `description_update` performs bounded, deterministic (seed-
reproducible, per `calibration.yaml`'s `mutation.seed`) text transformation over an
existing description's own content — synonym substitution from a fixed table,
sentence-level reordering of sentences already present — with **no LLM call and no
free-text generation anywhere in the operator**. F-16's existing FEATURES.md wording
("bounded structural paraphrase... within the existing content") already implied
this; recorded here as a deliberate architectural choice, not an incidental reading.

Consequence for SPEC.md §10's imperative-pattern regex rejection: it becomes
defense-in-depth against a *source* description that already contained injection-
shaped text before mutation, not the primary defense against a generative process's
output — a closed-set recombination of an already-reviewed description's own words
cannot manufacture genuinely novel imperative phrasing the way an LLM paraphrase
could. This also keeps `description_update` consistent with `docs/gate0/NOTES.md`'s own
stated architectural philosophy ("Drifter enforces the equivalent constraint
architecturally... a stronger guarantee, not dependent on an LLM following
instructions") — an LLM-paraphrase-then-reject design would have made Drifter's own
operator rely on exactly the weaker mechanism that note draws a contrast against.
Also keeps mutation generation free of API dependency/cost, matching this project's
consistent record/replay-once, execute-many-times-for-free architecture (most
recently demonstrated by `drifter score`'s zero-network-calls guarantee, Gate 2).

---

## 2026-08-25 — F-34's actual scope is narrower than FEATURES.md's original wording

F-34 as written in FEATURES.md described a URL-based proxy address and separate
stdout final-answer capture. Gate 2's actual implementation is stdio-wired directly to
the in-process replay proxy (matching every other Gate 2 component — no HTTP/URL
transport exists in v0 per SPEC.md), and does not capture a final answer —
`run_baseline` consumes tool-call sequences, not task conclusions; final-answer
evaluation is F-24's job, not built yet. FEATURES.md's F-34 wording should be read as
describing a later, HTTP-transport-era version of this adapter, not Gate 2's. See
`src/cli/subprocess_adapter.py`'s module docstring for the full reasoning, and
FEATURES.md's F-34 entry itself, updated alongside this note.

---

## 2026-08-25 — Gate 1 closed by override, not by passing its exit test

Gate 1 closed by explicit user override rather than passing its empirical exit test.
Recorded here so this isn't indistinguishable from a gate that actually passed, six
commits and one investigation down the line. See `.drifter/GATE_STATUS` for the
itemized breakdown of which exit-test items were genuinely verified (golden fixture in
CI, `.gitignore` clean, dependency audit) versus overridden without evidence (the
week-long real trial and the `drifter stats`-vs-known-usage check).

---

## v1.0.11 — 2026-08-17 — CI dependency audit fixed: `--strict` failed on every run, not just vulnerable ones

**Change:** Found during Gate 1 exit-test verification, not previously exercised — this
repo has no git remote and had never been pushed, so `.github/workflows/ci.yml`'s
dependency-audit step had never actually run. Verified locally, exactly as CI would
run it: `uv run --with pip-audit pip-audit --strict` fails unconditionally —
`ERROR: mcp-drifter: Dependency not found on PyPI and could not be audited:
mcp-drifter (0.1.0)`, exit 1 — because `pip-audit` audits every installed package
including the project's own editable-installed local package, `--strict` treats "can't
be looked up on PyPI" as a hard failure, and this project's own unpublished-at-0.1.0
package can never be looked up on PyPI. This isn't a transient or environment-specific
failure: it reproduces identically on every run, so as written this step would never
once turn green, on any commit, regardless of whether a real dependency vulnerability
exists — the opposite of PHASES.md's stated goal ("failing the build on high/critical
CVEs"), since a permanently-red check gets ignored rather than trusted.

**Fix:** `--skip-editable` (excludes the local project package from the audit,
verified it still exits 0 with "No known vulnerabilities found" for the real third-
party dependency tree) in place of `--strict` (which specifically fails on audit
*collection* failures, not just found vulnerabilities — verified the two flags
together still fail on the same editable-package error, so this isn't just "add
skip-editable," `--strict` had to go). `pip-audit`'s core behavior — non-zero exit on
an actual found vulnerability — needs no special flag and is unaffected by this
change.

---

## v1.0.10 — 2026-08-17 — `fault` added to ToolCall (SPEC.md §6 commit-one list)

**Change:** Closes the exact gap the is_error precision-pass investigation (v1.0.7–
v1.0.9) surfaced, not a new unrelated feature. That investigation established: a
`tools/call` that fails at the protocol level (a JSON-RPC error response, not a
`CallToolResult`) was, and until this change still is, dropped by `record/writer.py`'s
`observe()` with no ToolCall record written at all — no per-tool attribution possible,
invisible to `drifter stats` entirely, distinct from (and until now, structurally
unfixable in the same way as) the `is_error` gap those prior entries closed.

Added `ToolCall.fault: bool | None`. Deliberately a separate field from `is_error`, not
a shared boolean, per explicit design intent: `is_error` is `CallToolResult.isError` —
semantic, tool-reported, and often legitimate business behavior (a filesystem `search`
reporting no matches). `fault` is transport/protocol-level — the call never reached a
`CallToolResult` at all. Conflating them would make a routine "not found" read the same
as a dropped connection in a diagnostic ("where are you slow or flaky") tool whose
whole purpose is telling those apart. `record/writer.py`'s `JSONRPCError` branch now
writes a `ToolCall` for a `tools/call` fault specifically (`fault=True`,
`is_error=None` — not applicable, no result ever existed to check — `result_shape=None`,
`duration_ms` still measured); the normal success path now sets `fault=False`
explicitly, not left at the field's own default, so a corpus with zero faults can read
"definitely zero" rather than "unknown." `cli/stats.py` reports `FAULT%` as a column
separate from `ERR%`.

**Process, per explicit instruction:** the last two schema touches (v1.0.7's
required-field crash, v1.0.8's fix) both got the "how do old records without this
field behave" question wrong on the first attempt. This time: a test
(`tests/cli/test_stats.py::test_pre_fault_field_data_does_not_crash_and_does_not_misreport_as_no_fault`)
constructing a corpus that predates `fault` (but has `is_error`/`duration_ms` — a
distinct, later "age" than the v1.0.7 boundary) was written and run *before* any
`fault` implementation existed (failed: `AttributeError`, the field didn't exist),
then run again against a deliberately naive `fault: bool = False` (non-Optional,
defaulted) implementation. That naive version parsed without crashing but silently
reported `fault_rate == 0.0` for data with no fault information at all — confirmed
directly, not assumed (`collect_stats` against a hand-built pre-fault-field session:
`fault_rate: 0.0`, printed and inspected). Only then was the real implementation
(`bool | None`, `fault_unknown` tracked separately, `fault_rate` excluding unknowns
from its denominator, mirroring `error_rate` exactly) written, and the same test
re-run to confirm it now passes for the right reason.

---

## v1.0.9 — 2026-08-17 — SPEC.md §15: thinner diagnostics on pre-v1.0.7 corpora documented

**Change:** v1.0.8 made `drifter stats` handle pre-v1.0.7 data (missing `is_error`/
`duration_ms`) without crashing or misreporting it as zero. That fix is visible in a
single report's output (the `N/A`/`*` marker), but the underlying fact — that any
corpus spanning the v1.0.7 boundary has genuinely thinner diagnostic coverage for its
older calls — is a standing property of the schema's history, not something a reader
unfamiliar with that history would know to expect from the report alone. Added as
SPEC.md §15 item 10, following the same "document, don't just patch" precedent as
item 9 (v1.0.6). No behavior change; no corpus exists yet for this to apply to (Gate
1's real trial hasn't started), so this is documentation ahead of the fact, not a
correction of an observed problem.

---

## v1.0.8 — 2026-08-17 — `is_error`/`duration_ms` made backward-compatible (`| None`), not required

**Change:** Correction to v1.0.7, same day. v1.0.7 added `is_error: bool` and
`duration_ms: float` to `ToolCall` as required fields, matching the precedent set by
`timestamp` (v1.0.5). That precedent doesn't actually transfer: when `timestamp` was
added, no real recorded data existed anywhere, so nothing broke. `is_error`/
`duration_ms` are landing with Gate 1's real weekly trial imminent (PHASES.md's actual
exit test), so a required field risks exactly the failure a user request surfaced by
testing it directly: reconstructed an authentic pre-v1.0.7 corpus (via `git stash`
against the real prior commit, not a hand-guessed fixture) and ran the current
`drifter stats` against it. Result: an unhandled `pydantic.ValidationError` on the
first old-format `ToolCall`, crashing the entire read — not the silent "reads as 0%
errors" failure mode that was the original worry, but a different real failure
(`record/reader.py` has no old/new schema negotiation; a required field with no
default simply can't parse data recorded before it existed).

**Fix:** `is_error`/`duration_ms` changed to `bool | None` / `float | None`, default
`None`. `record/writer.py` is unaffected — it always knows both values at write time.
`cli/stats.py`'s `ToolStats` now tracks `error_unknown` (calls whose `is_error` is
`None`) separately from `errors`, and `error_rate`/`percentiles()` compute over the
*known* subset only, returning `None` (rendered "N/A", never coerced to `0.0%`) when
nothing is known. Verified against three cases: an all-old-data corpus (previously
crashed; now parses, reports "N/A"), an all-new-data corpus (unaffected), and a mixed
corpus spanning the migration point (error_rate computed over the known calls only,
not diluted by unknown ones landing in the denominator as if they were confirmed
non-errors).

**Why this is a correction, not a new feature:** required-with-no-default was a
plausible-looking choice that happened to be wrong for these two fields specifically,
caught by testing against real reconstructed data rather than by reasoning about the
schema in the abstract — exactly the gap CLAUDE.md's testing-discipline note names
("prefer tests that assert exact expected values... this project's recurring bug
pattern is fields populated with plausible-but-wrong values"). SPEC.md §6's
"cannot be added retroactively" list is unchanged by this correction — both fields
still can't be backfilled onto an existing record; what changed is only that a
record predating them must still be *readable*, with their absence represented
honestly as unknown.

---

## v1.0.7 — 2026-08-17 — `is_error` and `duration_ms` added to SPEC.md §6's commit-one field list

**Change:** Gate 1 Prompt 8 (`drifter stats`, F-10) requires error rate and latency
percentiles per tool — but neither was recoverable from what Prompt 1–7's schema
actually recorded. `result_shape` (SPEC.md §6's redaction default: type/keys/length
only) never carried the `isError` boolean itself, only whether the key `isError` was
present — indistinguishable between a successful and a failed call once written. And
`timestamp` (added in v1.0.5) is an ISO 8601 string with one-second resolution, far too
coarse for a typical tool-call round trip, and only one is recorded per call rather than
a request/response pair — latency simply wasn't derivable from it. Both are genuine
schema gaps, not new requirements being introduced: F-10 was already scoped in
FEATURES.md before Prompt 8 started.

Added `is_error: bool` (from MCP's `CallToolResult.isError` — per the SDK's own
docstring, this SHOULD be how tool-execution failures are reported, versus a
protocol-level JSON-RPC error for the rarer "couldn't find the tool" case, which Gate 1
still doesn't attribute per-tool; see `record/writer.py`'s `observe()`) and
`duration_ms: float` (measured with `time.monotonic()` between the request and response
being observed in `record/writer.py`, immune to both wall-clock adjustments and
`timestamp`'s coarse resolution) to `ToolCall`, and to the "cannot be added
retroactively" list in SPEC.md §6. Schema stays at version `0.1`: Gate 1's golden
fixture (Prompt 9) hasn't been committed yet, so nothing external depends on the
pre-this-change shape.

As a direct consequence, `cli/observe.py`'s live `errors:` counter (F-09) — previously
only counting parse errors and protocol-level JSON-RPC errors — now also counts
`isError: true` tool results, which is the common case for an actual tool failure. This
was always what F-09's "see failures happening during a week-long trial" was meant to
show; it just wasn't wired up before `is_error` existed to check.

---

## v1.0.6 — 2026-08-17 — SPEC.md §15: Ctrl+C subprocess-teardown limitation documented

**Change:** Gate 1 Prompt 7 (`drifter observe`, F-09) found that `run_passthrough_proxy`'s
cooperative-cancellation shutdown path (relied on by the default Ctrl+C handling
`anyio.run()`/`asyncio.Runner` install) hangs indefinitely: `stdio_server()`'s internal
stdin read is delegated to a worker thread, and a blocking OS-level read already in
flight in a thread cannot be cancelled. `cli/observe.py`'s `handle_sigint` fixes this by
bypassing cooperative cancellation — flushing recorded data via a synchronous
`recorder.close()` and exiting directly — but as a consequence, the spawned MCP server
subprocess is never explicitly waited on or terminated by Drifter. Whether that leaves it
orphaned depends on the subprocess itself: empirically verified (real subprocess, PID
tracked via `psutil` before and after) that the SDK-built fixture server self-terminates
promptly, because the MCP spec's 2026-07-28 revision states servers "SHOULD exit promptly
when their standard input is closed or reads return end-of-file." This is a new,
genuinely-discovered limitation being documented, not a correction of a prior wrong
claim — see SPEC.md §15 item 9 for the full statement, including the SHOULD-level (not
guaranteed) caveat for third-party servers and the note that the 2025-11-25 predecessor
revision has no equivalent language.

---

## v1.0.5 — `timestamp` added to SPEC.md §6's commit-one field list

**Change:** Gate 1 Prompt 6 (F-06/F-07 trajectory segmentation) requires idle-gap
heuristic segmentation, which needs a per-call wall-clock timestamp to measure elapsed
time between calls — but no `timestamp` field existed anywhere in SPEC.md §6's schema
description or in `record/schema.py` as committed through Prompt 5. FEATURES.md's F-28
(signature grouping) already presupposed one implicitly ("normalizes away request IDs,
timestamps, and volatile argument values"), so this was a real gap in what SPEC.md §6
specified, not a new requirement being introduced. Added `timestamp` to the "cannot be
added retroactively" list (transient real-time data — an already-recorded call can't
be retroactively timestamped) and to `ToolCall`, `ToolsList`, and `TrajectoryEnd` in
`record/schema.py`. Schema stays at version `0.1`: Gate 1's golden fixture (Prompt 9)
hasn't been committed yet, so nothing external depends on the pre-timestamp shape.

---

## v1.0.4 — SPEC.md §3 principle 9 clarified

**Change:** Gate 1 Prompt 5 (F-05, environment fingerprinting) implemented every
environment field — `agent_identity`, `model_name`, `tool_manifest_hash`,
`server_versions` — as equally fatal on mismatch, with none treated as advisory.
Principle 9's original wording ("must match... or the comparison is invalid") was
ambiguous enough that resolving whether this was intended took a full options menu to
work through. Field-level fatality is now stated explicitly in SPEC.md §3 principle 9
as a deliberate choice, not just default behavior that happened to land this way —
tied to SPEC.md §15 limitation 4 (a tool's behavior can change with an unchanged
schema), which is exactly the case a server-version mismatch might be catching. No
behavior changed; this closes a real ambiguity in what was already implemented.

---

## v1.0.3 — Independent re-verification catches an interpretation error

**Change:** User independently fetched and pasted the full MCPEvol-Bench paper text
(not search snippets, not a single-pass fetch) specifically to verify C15b, C18, and
C19 rather than trusting the prior session's single verification pass. Every direct
quote checked out exactly. One interpretation built on top of a correct quote did
not.

**What was actually wrong:** `mutate/operators/NOTES.md` described Operator 4 (Tool
Integration) as merging two tools' schemas together, and used that description as the
stated reason to defer it from Gate 3 to v1 (claimed no clean replay-key inverse
existed for a schema merge). The paper's actual Table 11 definition, extracted for
the first time during this re-verification pass, says something different: Tool
Integration is "adds a new tool and refines related tool descriptions" — no merge at
all. It's compositionally Tool Addition (F-17) plus description-only updates to
adjacent tools, both of which are already scoped for Gate 3. The deferral reasoning
was built on an unverified assumption about what "Integration" meant, not on the
paper's actual definition.

**Why this matters more than a typo fix:** this is exactly the failure mode the
claims ledger (§4) and Gate 0's verification discipline exist to catch — not
fabricated quotes, but *correct quotes with an incorrect inference layered on top*,
which is harder to catch because the citation itself checks out under casual review.
It was caught here specifically because the user re-verified independently rather
than accepting the prior session's "VERIFIED" label at face value — which is the
correct response to any claims-ledger entry, including this project's own.

**Also corrected:**
- Full verbatim definitions for all 11 operators (previously only 6 had definitions,
  via their scored-subset numbers; the other 5 had names only) — added to
  `mutate/operators/NOTES.md` from Table 11.
- Corroborating evidence added: the paper's own mutation prompts (Appendix H.1)
  enforce a "Schema Immunity" constraint nearly identical to SPEC.md principle 7
  (structural mutations only) — cited as prior-art support for that design decision.
- Noted, for the record, a cross-reference error in the source paper itself (§6.3
  cites "Table 6" for data that is actually in Table 5) — not a Drifter error, logged
  so it isn't later mistaken for one.

**Process note:** the user's PyPI-adjacent question earlier in this session — "is
this really you, or was something tampered with" — and this independent
re-verification are the same discipline applied twice. Both were correct instincts.
Nothing in this project should be trusted at "VERIFIED" status, including entries
this project's own process produced, without an independent check when the stakes of
being wrong are high enough to warrant one.

---

## v1.0.2 — Gate 0 findings applied

**Change:** Gate 0's competitor survey and paper re-verification (PHASES.md items 1 and 3)
produced two corrections and one new finding, all applied before Gate 1 scaffolding, per
CLAUDE.md's directive that gate discipline is checked, not assumed.

1. **The recorder landscape is not empty — HANDOFF.md's framing was too strong.** Search
   found mcp-tape, mcpsnoop, mcpscope, and MockServer's AI Traffic Inspection, all doing
   some form of MCP traffic recording as of 2026. None meet Gate 0's kill-criterion bar
   (none combine trace segmentation, data-flow references, environment fingerprinting,
   redaction-by-default, AND mutation-aware replay — see GATE0_COMPETITOR_SURVEY.md), so
   Gate 1 proceeds as planned. But the public-facing claim narrows: not "nobody records MCP
   traffic" but "no existing recorder supports mutation-aware replay." HANDOFF.md's
   competitive framing should be read as superseded by GATE0_COMPETITOR_SURVEY.md.
2. **Two claims ledger entries (C15) were incorrectly marked UNVERIFIED.** Direct
   verification against the MCPEvol-Bench paper text (not just search snippets) confirms
   both the BGE-M3 similarity figures and the dynamic-tool-retrieval-bypass claim are
   actually stated in the paper. Corrected to VERIFIED, with the BGE-M3 citation now
   including the nuance that Drifter's earlier flat "0.63 vs 0.71" framing would have
   omitted (code-specific embeddings show the opposite pattern).
3. **New evidence found, not previously in the claims ledger (C18, C19):** real (not
   simulated) historical-version degradation numbers, and the full 11-operator taxonomy
   with all three hierarchy levels named, extracted to `mutate/operators/NOTES.md` per
   Gate 0's required deliverable.

**Why this matters beyond the specific corrections:** this is the audit discipline from
CHANGELOG.md's v1.0 entry catching something *during* Gate 0 rather than being applied
retroactively after an error shipped. That's the intended function of Gate 0 existing at
all — it worked on the first real check.

---

## v1.0.1 — Security gaps closed pre-code

**Change:** A design-level security review (applying `/security-check`'s threat
categories to SPEC.md, since no code exists yet to run the skill against directly)
found two gaps in the build plan. Both fixed in PHASES.md; full reasoning in the new
SECURITY.md.

1. **`.drifter/` had no `.gitignore` specification.** Recorded trajectories reveal
   internal tool names, server topology, and usage patterns even after F-04's
   secret-value redaction — that's a repo-hygiene exposure, not a redaction bug.
   Gate 1's task list now requires the `.gitignore` entry in the same commit that
   creates the directory, and Gate 1's exit test now checks `git status` is clean
   under `.drifter/` after a full observe session.
2. **No dependency-vulnerability scanning was specified anywhere in the plan.**
   Gate 1 is where `pyproject.toml` first exists, so it's where this needed to be
   specified. `pip-audit` (or `uv`'s equivalent) now runs in CI from the first commit
   with a dependency tree, gating the build on high/critical CVEs, added to Gate 1's
   task list and exit test.

**Why this is a `.0.1` bump, not a new major revision:** neither change touches
SPEC.md's architecture, invariants, or claims ledger — both are additions to
PHASES.md's Gate 1 checklist plus a new standalone SECURITY.md. DEC-026 (no new
planning documents before Gate 1 code exists) is not violated by SECURITY.md, since
it documents a security *posture*, not a new architectural plan — the same
distinction that lets this changelog itself exist without violating that rule.

---

## v1.0 — Locked specification

**Change:** Consolidated three prior planning passes (initial design conversation,
research memo, independent Perplexity direction doc) plus a full audit pass into one
locked spec, one feature breakdown, and one gated phase plan. Declared this the final
planning document — DEC-026 (below) forbids further spec documents before Gate 1 code
exists.

**Why now, not sooner:** an audit of the full project conversation found errors
accumulating at a rate of roughly one material mistake per major synthesis round
(see "Corrections applied" below). Each individual round felt like progress; the
audit's job was to check whether that feeling was earned. It mostly was, on the core
architecture — but not on several specific numbers and claims, which needed fixing
before they hardened into assumed fact.

### Corrections applied from the audit

| # | What was wrong | What it's fixed to |
|---|---|---|
| 1 | AgentAudit described as doing "continuous schema tracking" | It's a security vulnerability scanner; schema-drift detection is Specmatic's territory, not theirs |
| 2 | ComplexMCP's finding renamed "Clean-Slate bias" in earlier notes, then "corrected" to "over-confidence" as if the original term was wrong | Both terms actually appear in the paper — "Clean-Slate bias" in the conclusion, "over-confidence" in the abstract. Neither correction was needed; flagging this because the *correction* was itself unverified |
| 3 | BGE-M3 similarity figures (0.63 vs 0.71) cited as fact | Never found in the paper extraction. Marked UNVERIFIED, moved out of anything citable |
| 4 | "MCPEvol-Bench bypasses dynamic tool retrieval" stated as verified | It's a reasonable inference from methodology, not a confirmed claim. Downgraded to UNVERIFIED |
| 5 | TypeScript's dual-protocol-revision support framed as "you'd have to build it yourself, ~2 weeks of work" | Verified: TypeScript v2 serves both revisions via one config flag (`legacy:'stateless'`), not a from-scratch build. Python's real advantage is *default-on* vs *one flag*, not *free* vs *two weeks*. The Python decision was re-justified on its remaining, still-valid grounds (default OTel middleware, `uvx` distribution, ecosystem gravity) rather than quietly patched |
| 6 | Free-tier API numbers (e.g. "~1,500 requests/day") corrected once mid-conversation, then reused uncorrected in later cost arithmetic | Order-of-magnitude conclusions held; specific figures shouldn't have been reused after being flagged as stale. Marked SINGLE-SOURCE / verify-before-citing in the claims ledger |
| 7 | ComplexMCP's "300+ tools" cited without its task-count caveat | The benchmark's headline success-rate finding (<60% vs 90% human) rests on a curated set of 47 instructions — a deliberate determinism trade-off per the paper. Now cited with `n` attached |
| 8 | AgentAssay's scale claims (20K LoC, 751 tests, 7,605 trials) treated as established fact | These are self-reported by a solo researcher's own README/paper. Downgraded to SELF-REPORTED in the claims ledger — not dismissed, just not independently verified |
| 9 | Package name assumed available without checking | Checked directly: `drifter` is taken on PyPI (v0.0.3 exists). Package renamed to `mcp-drifter`; brand name unchanged |

### Structural changes made in response to the audit (not corrections, additions)

- **Claims ledger** (SPEC.md §4) — every citable fact now carries a verification
  status. Nothing outside the table is citable in docs or marketing. This exists
  because the audit's error rate was found via ad hoc re-checking; the ledger makes
  that checking systematic and permanent rather than a one-time cleanup.
- **Calibration register** (SPEC.md §9) — every invented constant (fidelity floor,
  segmentation idle-gap, baseline repeat count, etc.) is now explicitly labeled as an
  engineering default, not a research finding, and lives in an overridable config
  file separate from the verified operator weights.
- **Baseline fidelity gating** (F-22) — closed a gap where the audit found the
  *mutation* arm's replay quality was checked but the *baseline* arm's wasn't,
  meaning a contaminated reference distribution could silently widen the detection
  threshold and suppress real findings.
- **stdio-first onboarding story** — the "change one URL line" pitch (from an earlier
  round of the conversation) described HTTP transport, while the actual build plan
  started with stdio. Reconciled: v0 pitch is "wrap the command," v1 pitch is
  "swap the URL," and the docs will say whichever matches what's actually shipped.
- **Header integrity on mutated calls** (F-20) — the audit's fresh verification pass
  surfaced that MCP's SEP-2243 header scheme (`Mcp-Method`/`Mcp-Name`, stamped by the
  client, validated by the server) would reject a live-forwarded call whose tool name
  had been mutated. Closed by never forwarding mutated calls live at all, and
  stripping the headers as a defense in depth.
- **Gated build plan replacing open-ended phases** (PHASES.md) — each gate now has an
  explicit kill criterion, not just a success criterion. Written because the audit's
  single biggest structural finding was that the project's real risk had stopped
  being "wrong technical decision" and become "infinite correct decisions, zero code"
  — three planning documents in a row grew scope rather than shrinking it.
- **DEC-026: no further spec documents before Gate 1 code exists.** This changelog
  entry is itself compliant with that rule — it documents changes to the locked spec,
  it does not introduce a new one.

### What did NOT change

The three-axis verdict model (Behavior/Task/Safety, never collapsed), replay-first
execution, proxy-based interface-only mutation, UNKNOWN as a first-class result, the
irreversible-fields list in the record schema, and the three-tier replay key design
all survived the audit with their logic unchallenged — only their supporting
constants and evidence citations were checked and, where needed, corrected. Stability
under scrutiny is itself informative: these are treated as settled, not because they
weren't checked, but because they were checked and held.

---

## v0.2 — Post-audit revision (superseded by v1.0)

Introduced the claims ledger, calibration register, and gated phase structure for the
first time, in response to the audit described above. Folded into v1.0 without
further changes to its substance — v1.0 primarily reorganized v0.2's content across
SPEC.md / FEATURES.md / PHASES.md / HANDOFF.md instead of one combined document, and
added the feature-level breakdown (F-01–F-37) that v0.2 didn't yet have.

---

## v0.1 — Initial locked spec (superseded)

First attempt at freezing scope after three prior unstructured planning rounds
(the original architecture conversation, a research memo cross-checking claims
against arXiv sources, and an independently produced Perplexity direction document).
Introduced: the proxy architecture, the record/replay separation as the central cost-
control mechanism, the three-tier replay key concept (informally), and the
two-week-proof-of-concept framing that later became Gates 1–3.

Superseded because a subsequent audit pass found the corrections listed above, and
because v0.1's "v1 scope" had already grown across its own three source documents
in a way that needed structural (not just factual) correction.

---

## Pre-spec history (not versioned)

Prior to v0.1, the project existed only as conversational exploration: the original
problem framing (agents degrading under tool schema drift), evaluation of adjacent
research (MCPEvol-Bench, ComplexMCP), architecture and tech-stack discussion (Python
vs Rust vs TypeScript vs Go), and free-tier infrastructure planning. Useful context,
not load-bearing — anything from that period that mattered is now either in SPEC.md
or explicitly retracted above.

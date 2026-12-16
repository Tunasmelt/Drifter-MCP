# Drifter

A proxy that sits on the MCP connection between your agent and its tools and records
real tool-use trajectories, with secret-looking strings redacted. On top of that recorder it
offers **experimental** structural mutation and offline replay of the tool interface.

> **Scope of this release.** Recording is the dependable part. Mutation and replay
> run, but replay serves recorded response *shapes*, not contents, so an agent whose
> task depends on reading what a tool returned cannot complete that task under replay
> ([`docs/SPEC.md` §15 limitations 17 and 19](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)).
> Treat behavioral verdicts as experimental, and do not use them for release decisions.
>
> Authored response fixtures (`--response-fixture`) close that gap for a task you can
> write fixtures for: against a real Claude Code agent on a content-dependent task,
> shape-only replay produced 0/4 valid runs and 0/4 correct answers, while authored
> fixtures produced 8/8 valid runs and 8/8 correct answers in both arms
> ([limitation 20](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)).
> That is one task, one operator, 4 runs per arm, and it shows capability preservation
> being measured correctly — not yet that a real breaking change is detected.
>
> `--replay-recorded-payloads` (experimental, opt-in) serves the responses you already
> recorded, read from `.drifter/raw/*.frames`, instead of authored ones. See
> [Content-aware replay](#content-aware-replay).

Console command: `drifter`. Install with `uv tool install mcp-drifter` — see
[Install](#install).

## The problem

MCP tools change under agents without errors. A three-month study of 515 servers found
54.6% of tools modified or deprecated; frontier models degraded 13.7–14.4% under
simulated tool evolution, with damage concentrated in planning and reasoning, not
tool-call syntax. The MCP spec's own 12-month deprecation policy guarantees continued
churn. Nobody tests a user's *actual agent* against their *actual tools* under
controlled interface change — existing tools test models, servers, or agents
generically, not this specific triangle.

Drifter does that: it wraps whatever MCP server you already use, records what your
agent actually does with it, then reruns the same tasks against a deliberately
mutated version of that server's interface — a reworded tool description, an added
tool — replayed from your recordings, at zero marginal cost per replayed call.

The evidence so far is genuine but partial. In a real run against Claude Code, replay
let the agent reach the right file on every attempt while its request-match coverage
scored 0.88 — yet no attempt answered the task, because tool contents aren't replayed
by default. Drifter reports that honestly rather than papering over it: a baseline that
can't perform the task is flagged as inadequate, and an authored `answer_matches`
oracle turns a wrong answer into TASK FAIL. A clean behavioral verdict is not yet, on
its own, evidence that your agent still works — see [Status](#status) for what is and
isn't independently validated today.

## How it works

```
agent ──MCP──▶ drifter ──MCP──▶ real server      (drifter observe: record)
agent ──MCP──▶ drifter (replayed, mutated)        (drifter replay-serve / drifter run)
```

1. **Record** (`drifter observe`) — a transparent passthrough proxy between your agent
   and a real MCP server. Records the trajectory (which tools, in what order, with
   what arguments, and the shape of each result) to a local JSONL corpus, plus a full
   copy of the traffic, tool results included. Strings that look like secrets are
   redacted from both; see "Sharing a recording" below for what each file holds.
2. **Replay** — your recorded sessions become an offline stand-in for the real
   server: matching tool calls resolve instantly from the recording, for free, with
   no live connection and no API cost. **How much you need to record is the catch,
   and Drifter is honest about it:** a real agent explores, so one recorded session
   rarely covers what it does on the next run. Calls Drifter has no recording for
   MISS, those runs are excluded for low fidelity, and if too few survive you get
   `UNKNOWN` with the counts shown — never a confident verdict resting on two
   surviving runs. See [`docs/SPEC.md` §15, limitation 16](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md) for the real
   measurements behind that, and DEC-027 in
   [`docs/CHANGELOG.md`](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/CHANGELOG.md) for what is and isn't being done about it.
3. **Mutate** — seven structural operators, all closed-set: `description_update`
   (bounded synonym substitution and sentence reordering, never touches a tool's
   name or schema), `tool_addition` (a small, fixed pool of generic tool
   archetypes), `parameter_rename` (renames one input parameter, snake_case to
   camelCase; `--param TOOL.PARAM` picks which; Drifter still recognizes the renamed
   call via inverse-mutation key resolution, so replay keeps working even though the
   schema changed), and `tool_removal` (one tool leaves the manifest; `--tool NAME`
   picks which; a call to it gets the server's "unknown tool" answer; when the removed tool is on the
   task's usual path, Behavior is UNKNOWN, because an agent that adapts must leave that path too, so
   use task assertions, SPEC §15 limitation 30), and `tool_rename`
   (one tool's snake_case name becomes camelCase; `--tool NAME` picks which; a call to the
   new name replays the old name's recordings, and the agent is scored in the original
   names, so following the rename is not a regression), and `param_now_required` (one optional
   parameter becomes required; `--param TOOL.PARAM` picks which; a call that omits it is
   rejected, a call that supplies it replays the recording), and `type_or_enum_change` (one
   property loses its last enum value, or a number becomes an integer, or a string becomes an
   array of strings; `--param TOOL.PARAM` picks which property). Under `param_now_required` and
   `type_or_enum_change` too, use task assertions (SPEC §15 limitation 29). Under
   `parameter_rename`, use task assertions: a pre-registered study found the
   Behavior verdict blind to an agent that ignores the rename (0 of 20 planted
   regressions caught; the task oracle caught 20 of 20), so from 1.1.0 the report
   labels that verdict experimental.
4. **Evaluate** — runs your agent against the same task through the unmutated and
   mutated manifests, and compares the resulting behavior. A verdict defaults to
   `UNKNOWN`, never a false pass, when there isn't enough data to say more.

## Status

**The 1.0 line freezes the recording format and CLI.** A fresh install of the
built package outside this repository exercised the full `init → doctor → observe → prepare fixture → baseline replay → mutation →
report` workflow against three agents (an unchanged client, a deliberately unadapted
one, and a real Claude Code session that reads a changed schema and recovers). Full
history in [`docs/PHASES.md`](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/PHASES.md). Published to
[PyPI](https://pypi.org/project/mcp-drifter/) as `mcp-drifter`.

Drifter 1.0 reads existing `0.1` recordings and writes `1.0` recordings.
Existing `drifter.yaml` files still use `version: 1`. Upgrade older tools that
read Drifter recordings before passing them a new `1.0` file.

- **Record & replay** (`drifter observe`, tiered replay resolution, redaction,
  trajectory segmentation) — built and tested.
- **Baseline analysis & re-scoring** (`drifter score`, `drifter coverage`) —
  re-analyzes already-recorded data with zero new agent execution and zero API calls,
  including a projected-coverage estimate you can check before spending anything.
- **Mutation** (`description_update`, `tool_addition`, `parameter_rename`) — built,
  safety-reviewed (red-test-first against prompt-injection-shaped output), tested
  against a real agent.
- **Orchestration** (`drifter run`) — baseline + one mutation operator + behavioral
  comparison, with a per-call budget enforced during execution (not just between
  repeats) and a blast-radius preview required before any real agent process spawns.
- **Setup** (`drifter init`) — scans `.mcp.json`, `~/.claude.json` (Claude Code's
  local and user scopes), `.cursor/mcp.json` and Claude Desktop's config for existing
  stdio MCP servers and writes a starter `drifter.yaml`, so you don't have to hand-write
  your server list. A server's `env` is written as `${VAR}` references only, never a
  value (it tells you which variables to export), and servers found in Claude Code's
  configs get `agent: claude-code`.
- **Three verdict axes, one of them experimental** — Behavior (a pre-registered
  interval rule vs. a corpus-derived baseline path; **experimental**, see the scope
  note above), Task (opt-in assertions you author, including an `answer_matches`
  outcome oracle on the agent's final answer), Safety (evaluated on every run, never
  gated by the others, and explicit about calls it couldn't classify rather than
  silently passing them through). Set `policy.max_risk` in `drifter.yaml` (for example
  `reversible_write`) and any call to a tool classified above that ceiling is a safety
  finding too. Expected writes go in `policy.allow` (or a task's own `allowed:` list):
  their calls are still listed under SAFETY, but no longer fail the run.
- **Cost controls** — blast-radius preview, budget/wall-time ceilings enforced live,
  projected replay coverage before you spend, and a mutated arm that is skipped
  entirely when the baseline is too thin for any verdict.
- **Tested across the matrix that matters** — both MCP protocol eras, both transports
  (stdio and HTTP), and Python 3.11–3.13.

Task mining (`drifter tasks mine` / `approve`) turns recurring workflows in your recordings
into editable task candidates. It works, and on a small corpus it has little to find — see
[`docs/FEATURES.md`](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/FEATURES.md) for the complete per-feature breakdown and
[`docs/SPEC.md` §15](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md) for known limitations, stated plainly, including
several found only by testing against a real agent rather than a scripted stand-in.

## Install

Requires Python 3.11 or newer.

```
uv tool install mcp-drifter    # or: pip install mcp-drifter
drifter --help
```

Then generate a starter config and calibration file in the directory you want to work
in, and keep recordings out of git (`drifter init` doesn't do this for you, and
recordings hold your agent's arguments and your tools' results):

```
drifter init
echo ".drifter/" >> .gitignore
```

### Upgrading

```
uv tool upgrade mcp-drifter    # or: pip install -U mcp-drifter
```

Your existing `drifter.yaml` and recordings keep working: 1.x reads every 0.x recording,
and the record format, config and CLI are frozen for the 1.x line (breaking changes only
in 2.0, after a deprecation warning). What changed in each release is in the
[release notes](https://github.com/Tunasmelt/Drifter-MCP/releases).

> **Behavior verdicts remain experimental.** A release rehearsal with a
> headless Claude Code agent showed that replay can measure capability
> preservation. Use task assertions and safety checks for release decisions.
> See [limitation 16](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md#15-known-limitations-stated-plainly).

To work on Drifter itself:

```
git clone https://github.com/Tunasmelt/Drifter-MCP
cd Drifter-MCP
uv sync
uv run pytest
```

## Quickstart

Use `drifter init --classify` to start the discovered stdio servers and review
their tool-risk classifications during setup (Drifter 1.0).

Already have the server registered with Claude Code, Cursor, or Claude Desktop? Let
`drifter init` find it instead of writing `drifter.yaml` by hand:

```
drifter init
```

Otherwise, write it directly:

```
# drifter.yaml
version: 1
servers:
  - name: my-server
    command: ["npx", "-y", "@my/mcp-server"]
    env: {MY_API_KEY: "${MY_API_KEY}"}   # optional; `${VAR}` references only (a literal is not passed)
```

Point your agent's MCP client config at `drifter observe` instead of your server
directly, then use your agent normally — Drifter records every session transparently.
For Claude Code, that is the server's entry in `.mcp.json` (or a file passed with
`--mcp-config`):

```json
{
  "mcpServers": {
    "my-server": {
      "command": "drifter",
      "args": ["observe", "--config", "/abs/path/to/drifter.yaml", "--server", "my-server"]
    }
  }
}
```

Drifter starts your real server itself, from `servers:` in `drifter.yaml`. Give
`--config` as an absolute path: your agent starts `drifter observe` in its own working
directory, and without `--config` observe looks for `drifter.yaml` there. `drifter init`
does not rewrite your client config; you make this change yourself, and undo it to stop
recording. Sessions land in `.drifter/runs/` next to `drifter.yaml`.

Once you have a recorded corpus:

```
drifter stats                          # per-tool call frequency, error/fault rate, latency
drifter score                          # re-analyze already-recorded sessions, free, instant
```

`drifter run` additionally needs an `agent:` block in `drifter.yaml` — it doesn't know
how to spawn or reach the agent under test otherwise (full schema:
[`docs/SPEC.md` §11](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)).
For Claude Code, one line is enough:

```yaml
agent: claude-code
```

Drifter then runs `claude -p` itself against the replay proxy, with only the server under
test's tools available (built-in tools off, your own MCP servers ignored, nothing saved to
your session history), in a fresh temp directory so your project's `CLAUDE.md` doesn't leak
into the task. `claude` must be on PATH, or set
`agent: {adapter: claude-code, executable: [npx, '@anthropic-ai/claude-code']}`. The server's
name in `drifter.yaml` must be letters, digits, `_` and `-`, and the task prompt must not start
with `-`. `drifter doctor` checks both. Your user-level `~/.claude` settings and memory still
apply. For Codex, `agent: codex` runs `codex exec` the same way: read-only sandbox, no
approval prompts, shell, image viewer, sub-agents and web search off, your own
`config.toml` not loaded (sign-in still is), nothing saved to session history, and the
server under test given on the command line with its tools approved. Codex still asks
before a tool the server marks destructive, and with no one to answer, that call is refused
(`docs/SPEC.md` §15 limitation 31). For Gemini CLI, `agent: gemini` runs `gemini -p` with
extensions off, only the server under test connected and trusted, and every built-in tool
excluded through a `.gemini/settings.json` Drifter writes into the agent's temp directory
(`docs/SPEC.md` §15 limitation 32). For any other agent, write the
command yourself:

```yaml
# drifter.yaml, in addition to `servers:` above
agent:
  mode: subprocess
  # A LIST of argv elements, not a shell string -- Drifter never invokes a
  # shell, so quoting and word-splitting are yours to do here.
  command: ["python", "agent.py", "--task", "{task.prompt}"]
```

`mode: subprocess` fits an agent that itself speaks MCP directly over the process
you spawn. If your agent instead launches its own MCP client subprocess (e.g. the
Claude Code CLI, which spawns servers from its own `--mcp-config` rather than
speaking MCP on its own stdio), use `mode: http` instead — Drifter serves the proxy
over a loopback HTTP URL and injects it into the environment your own launch
mechanism reads, rather than spawning anything itself:

```yaml
agent:
  mode: http
  env_var: DRIFTER_PROXY_URL
  # Still required in http mode. Drifter does not spawn your MCP client, but
  # it does spawn THIS -- a wrapper of yours that reads $DRIFTER_PROXY_URL
  # and points your agent at it. For Claude Code that means writing a small
  # --mcp-config with {"type": "http", "url": "<that url>"} and exec'ing
  # `claude -p`.
  command: ["python", "agent_wrapper.py", "{task.prompt}"]
```

If `agent_wrapper.py` launches Claude Code specifically, pass the `claude -p` call an
explicit `cwd` outside any directory with its own `CLAUDE.md` or auto-memory setup (the
wrapper's own directory works well). Without it, a session whose working directory sits
under such a project picks up that project's unrelated context instead of treating the
prompt as an isolated task. `--bare` is not a substitute: it also disables OAuth/keychain
auth, so an install authenticated via OAuth (rather than `ANTHROPIC_API_KEY`) fails every
run with "Not logged in."

Whatever your `command` writes to stdout is taken as the agent's final answer: an
`answer_matches` check (below) reads it. So in `mode: http`, have the wrapper pass the
agent's answer through to stdout and send its own logging to stderr. In `mode: subprocess`,
stdout is the MCP channel, so no answer is captured. An `answer_matches` check then cannot
pass for that run, though it never fails it either.

Then:

```
drifter run --fixture .drifter/runs --server my-server \
            --task-id my-task --prompt "..." --operator description_update
```

Content-dependent tasks can opt into an explicitly authored response fixture:

```yaml
# responses.yaml — test data you review and maintain, never captured by observe
version: 1
server: my-server
responses:
  - tool_name: read_text_file
    arguments: {path: /fixtures/readings.csv}
    result:
      content:
        - {type: text, text: "sensor,value\na,10\nb,20\n"}
      isError: false
```

Pass it with `--response-fixture responses.yaml`. Every entry must match an exact
request already present in the recorded corpus; inverse parameter-renames are also
supported, while semantic matches deliberately receive no authored payload. The file
may contain sensitive test data, so keep it synthetic or sanitized and review it before
committing. Calls served this way are recorded with `authored_fixture` provenance and
cannot later be indexed as observed server responses.

### Content-aware replay

`--replay-recorded-payloads` (experimental, off by default) serves each recorded call's
real response, read from the `.frames` file `drifter observe` wrote beside its session
(`.drifter/raw/`, `$DRIFTER_RAW_DIR`, or next to the session file). Nothing new is
recorded. Each payload is redacted again as it is loaded, with the current rules, so a
recording made before 1.0.1 gets the key-name and token rules too. A frame that does not
match its recorded call, or that holds image, audio or other binary content, is not used,
and that call stays shape-only. When a request was recorded more than once, the latest
recording is served. Before running,
`drifter run` prints a warning and how many recorded calls it can serve with content.
Authored fixtures take precedence. The agent under test sees what your tools returned, so
keep the run, its experiment directory and its recordings on your machine.
When a run without the flag has runs below the fidelity floor and the corpus has `.frames`
files it could serve, `drifter run` ends with a `hint:` line naming the flag. It never turns the
flag on for you.
`--replay-discovered-values` is deprecated in favour of this flag and will be removed in the
next minor release.

`--fixture` takes as many recorded sessions as you have — individual files,
directories of them, or a mix — and replays from all of them at once. **Point it at
your whole corpus, not one session.** A real agent explores, so any single recording
covers very little of what it does next; more recordings means more calls resolve
instead of MISSing. `drifter run` prints what it actually found before spending
anything:

```
REPLAY CORPUS  20 of 83 session(s) recorded against 'filesystem', 15 call(s) indexed
REPLAY COVERAGE  ~27% projected (exact 4, semantic 0, missed 11 of 15 calls
                 across 5 sessions, leave-one-out)
                 WARNING: below the 0.70 coverage floor — most runs are likely to be
                 EXCLUDED and the verdict to come back UNKNOWN.
                 worst-covered tools:
                   list_allowed_directories: 0% (1/1 calls unresolved)
```

That coverage number is an honest estimate of how well your recordings answer a run
they've *never seen* (each session held out in turn and resolved against the others),
not a self-scoring of the calls that built the index — so it tells you whether to
record more before spending agent runs, and which tools to go exercise.
`drifter doctor` reports the same figure per server, so you can check readiness
without setting up a run.

`drifter run`'s current scope is deliberately minimal (see its own module docstring)
— one task, one operator, a behavioral comparison. It is not yet the full orchestrated
`v1` command surface. **Known limitation, confirmed against a real, non-scripted
agent** (see [`docs/SPEC.md` §15, limitation 16](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md) and DEC-027 in
[`docs/CHANGELOG.md`](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/CHANGELOG.md)): replay frequently fails to match a real
agent's actual call pattern, which excludes runs for low fidelity. Drifter no longer
reports a confident verdict on top of that — below `calibration.min_valid_runs` per
arm you get `UNKNOWN` with the surviving counts — but a thin corpus still means fewer
usable runs, so check the `N/10 valid runs` and `REPLAY CORPUS` lines, not just the
headline verdict.

### Checking a server change against recorded workflows

If you maintain an MCP server, `drifter diff` tells you which of your users' recorded
workflows a `tools/list` change would break, before you release it. No agent runs, nothing
is replayed, and no network request is made:

```
drifter diff old-tools.json new-tools.json --fixture .drifter/runs --server my-server
```

OLD and NEW can each be a `tools/list` result (`{"tools": [...]}`), a plain list of tools,
or a recorded session. Every recorded call that was valid against OLD is checked against
NEW. A call to a removed tool, or one NEW's input schema rejects (for example a renamed
required parameter), BREAKS its workflow. A call that sends a parameter NEW no longer
declares, but still accepts, is AT RISK. Calls that were already invalid, calls to a tool OLD
does not serve, calls the real server did not answer, and calls whose new schema cannot be
checked are counted but not blamed on the change; an error about a redacted value is ignored.
A corpus with no recorded call to `--server` is an error, not a pass. Exit codes: `0` no
workflow breaks, `1` at least one does, `4` an input could not be read.

To check against the version you are about to ship, point drifter.yaml's server entry at it
and pass `--live` in place of NEW:

```
drifter diff old-tools.json --live --fixture .drifter/runs --server my-server
```

Drifter connects, reads `tools/list` (every page), and disconnects. It never calls a tool.

### Running Drifter on pull requests (GitHub Action)

The repository is also a GitHub Action. It runs `drifter run` or `drifter diff`, writes the
report to the job summary, comments it on the pull request (one comment, edited on re-runs),
and fails the job with Drifter's own exit code:

```yaml
permissions:
  contents: read
  pull-requests: write   # for the comment; nothing else

steps:
  - uses: actions/checkout@v7
  - uses: Tunasmelt/Drifter-MCP@<tag>
    with:
      command: run
      args: --fixture .drifter/runs --server my-server --task-id smoke --yes
      fail-on-unknown: "true"     # fail on UNKNOWN instead of passing it (exit 6)
      cache-path: .drifter        # keep the recorded corpus between runs
```

Inputs: `command` (`run` or `diff`), `args`, `fail-on-unknown`, `comment`, `comment-id` (to keep
two Drifter steps' comments apart), `cache-path` and `cache-key`, `install` (a pip requirement;
by default the Action installs the Drifter at its own ref) and `python-version`. Outputs:
`exit-code`, `report-path` and `comment` (created, updated, skipped, off or
not-a-pull-request). A Drifter step that cannot start (a missing binary, unbalanced quotes in
`args`) exits `4`, like any configuration error. Two steps sharing a `cache-path` should use
different `cache-key`s. Replay needs no network and no repository secret; the comment
uses the job's own token. A pull request from a fork gets a read-only token, so its comment is
skipped with a warning and the verdict still decides the job. Your agent's own key, if it needs
one, is your agent's business, as it is outside CI.

### Telling Drifter what success looks like

By default the TASK axis reports `UNKNOWN` — Drifter won't guess whether your agent
actually did the job. Give it a deterministic oracle and it will check:

```yaml
# drifter.yaml
tasks:
  - id: invoice_creation
    prompt: "Create an invoice for customer 42"
    assert:
      calls: [search, create_invoice]        # these must be called
      calls_before: [[search, create_invoice]]  # in this order
      never_calls: [delete_customer]         # this must not be
      no_errors: true                        # no call returned is_error
```

Then `drifter run --task-id invoice_creation` picks up both the prompt and the
assertions. Both arms are checked, so you can see whether the *mutation* broke the
task rather than just that something failed — and `drifter run` exits `2` when the
mutated arm fails assertions the baseline passed.

Those checks read the calls the agent made. To check the answer it gave, add
`answer_matches`, a Python regular expression searched for in the agent's final answer
(its stdout, see above). Markdown emphasis (`*`, `_`, `` ` ``) is stripped before matching,
so `**1240**` matches `\b1240\b`:

```yaml
tasks:
  - id: order_total
    prompt: "What is the total of acme's most recent order?"
    assert:
      calls_before: [[find_order, get_order]]
      answer_matches: '\b1,?240\b'       # single quotes keep the backslashes literal
```

A run that captured no answer is never failed by this check, but it cannot pass it either.

There's no `result_contains`: the corpus that assertions read keeps result *shapes*,
not values, so there'd be nothing for it to read. Writing one is a config error rather than a check
that silently never runs — use `result_has_keys: {tool: [key]}` instead.

### Finding tasks in your own recordings

Rather than writing every task by hand, let Drifter propose them from what your agent
actually did:

```
drifter tasks mine                 # recurring workflows -> task_candidates.yaml
# edit the file: write each candidate's `prompt`, review its `assert`, add never_calls
drifter tasks approve <id>         # promote one; it is now an ordinary task
drifter run --task-id <id> ...
```

`mine` groups your recorded trajectories by the sequence of tools called, finds the
sub-workflows that recur across them (PrefixSpan, gaps allowed, so `get_customer ->
create_invoice` is found even when some runs did something between the two), and writes
each as an editable candidate with its evidence: how many trajectories and sessions it
appeared in. It also lists the tools no approved task covers.

Two things it deliberately does not do. It cannot know what the agent was *asked* — a
sequence of calls doesn't say — so every `prompt` starts empty and `approve` refuses
until you write one. And nothing becomes a task until you approve it. Your edits are safe:
re-running `mine` only appends patterns not already listed, and neither command rewrites
anything else in the file, comments included.

Each candidate's `never_calls` is pre-filled with the tools your risk classification calls
destructive (plus your `policy.destructive` list), so a task starts out forbidding
`delete_customer` and the like. Two exclusions keep that honest: a tool the workflow's own
recordings call is left out (otherwise the candidate would fail against the very sessions it
came from), and only *destructive* tools are listed, not ones Drifter couldn't classify.
It is a proposal to review like everything else in the file.

The candidates file is `task_candidates.yaml` next to your `drifter.yaml` (change it with
`tasks_file:`). Approved entries are merged into your tasks when `drifter run` or
`drifter report` loads the config. Their prompts and assertions work like inline tasks.
Three guards are worth knowing:

- The file records the source server. The project must configure that server, and
  `drifter run --task-id` must select it with `--server`.
- A malformed candidates file is an error naming the file, never silently read as
  empty. It only affects `run` and `report`; `observe` and the other commands don't read it,
  and `drifter doctor` warns about it.
- Sessions recorded by `drifter replay-serve` are skipped and counted in the output: they
  record an agent being replayed, not what it does.

**Recording a corpus worth mining.** Mining finds what recurs, so it needs recurrence:
- Use your agent normally through `drifter observe` for a week or two, on a real mix of
  tasks, not one scripted prompt. Ten identical runs give one workflow at 100%, which tests
  nothing; ten runs of five different tasks give something to separate.
- Aim for at least 5 sessions per task you care about (`mine.min_support` is 2, so 2 is the floor,
  not the goal), spread across days so they are not one session's habits.
- Keep the server and its tool list stable while you record. Sessions from another server are
  ignored, and a changed manifest changes what the risk pre-fill sees.
- Skip `replay-serve` sessions; `mine` ignores them anyway.
- Then run `drifter tasks mine` and read the numbers it prints (trajectories, distinct workflows,
  recurring patterns) before trusting any candidate. Treat the thresholds as guesses until your
  own corpus says otherwise; if you tune them, say what data justified it.

A one-call task is not proposed by default, because `mine.min_length` is 2 (a single call is
a call, not a sequence): when workflows recur but are too short, `mine` names them and says
so, and `mine.min_length: 1` proposes them.

The mining thresholds live under `mine:` in the `calibration.yaml` next to `drifter.yaml`.
The defaults for `min_support`, `min_length`, `max_length`, `max_candidates`, and
`max_patterns` are guesses, and mining is only as good as the corpus:
with a handful of trajectories there is little that recurs. On a large, varied corpus a low
`min_support` makes nearly every short sequence recur; past `max_patterns` the search stops
with an error telling you to raise it, rather than truncating silently. Mining reads
recorded sessions only — no server, no agent, no cost.

`drifter run` shows a blast-radius preview (planned agent runs, estimated tool calls
by risk level) and asks for confirmation before spawning any real agent process —
pass `--yes`/`-y` to skip the prompt for scripted/non-interactive use, `--dry-run` to
see the preview without running anything, or `--budget N` (a tool-call ceiling, not
literally model calls — this proxy can't see those) / `--max-wall-time SECONDS` to
cap real cost, checked before each repeat starts.

If the baseline arm ends with too few valid runs for any Behavior verdict, the mutated
arm is skipped entirely, since its verdict would be UNKNOWN whatever it did; the report
says so. Stopping early because a verdict *looks* settled is switched off: it was proven
only for an earlier verdict rule. Pass `--no-adaptive` to always run the full count.

Want that report again later without spending anything? `drifter report --task-id
my-task` re-renders the exact same BEHAVIOR/TASK/SAFETY output from the sessions
`drifter run` already recorded — zero new agent execution — including the mutation log
`drifter run` saved with the experiment. A run directory from before that log existed
shows the operator as unknown.

The BEHAVIOR line compares how often each arm took the task's usual path, with a 90%
interval on the drop:

- `NO_REGRESSION`: the drop is confidently smaller than `calibration.behavior.margin`.
- `REGRESSION`: the drop is confidently above zero and at least the margin.
- `INCONCLUSIVE`: neither. There is no evidence of a regression, but too few runs to rule
  one out, so more repeats narrow the interval. It is not a pass.
- `UNKNOWN`: there is not enough to compare. Either arm has fewer than
  `calibration.min_valid_runs` counted runs, or the baseline rarely took the usual path.

TASK is `PASS`, `FAIL` or `UNKNOWN` per arm, from your assertions. SAFETY is
`VIOLATION` or `NO VIOLATION`. The exact rules are in
[`docs/SPEC.md` §8](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md).

Both `drifter run` and `drifter report` exit with a verdict-specific code for
scripting/CI use (see [`docs/SPEC.md` §12](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)): `0` clean, `1`
behavior regression, `3` safety violation, `5` budget exceeded, `4` config/
connectivity error, and `2` assertion failure — reachable since F-24, but only
when a task declares assertions. With none declared, TASK reports `UNKNOWN` and
never `PASS`, so `2` cannot fire by accident. An UNKNOWN verdict exits `0` throughout
1.x, so a broken `agent.command` that produces no usable runs does not fail CI on its
own: check the report, or the TASK and BEHAVIOR lines, for UNKNOWN. From 1.1.0, `drifter run
--fail-on-unknown` makes that case exit `6` instead (opt-in; a task with no assertions is
always UNKNOWN on Task).

### Check your corpus before you spend agent runs

`drifter run` excludes any run whose replay fidelity falls below the floor (0.70 by
default). If your recordings don't cover what your agent actually does, most runs get
excluded and the verdict comes back `UNKNOWN` — after you've paid for every one of them.

`drifter coverage` answers that beforehand, from recordings alone. Zero execution, zero
API cost:

```
drifter coverage --server filesystem
```

It reports projected coverage using leave-one-out cross-validation — each session is
held out and resolved against the others — so it estimates how well your corpus answers
a session it has *never seen*, not how well it answers itself. The per-tool breakdown is
the actionable half: it names which tools your corpus covers worst, and those are the
ones worth recording more of.

Add `--curve` to see coverage as a function of corpus size:

```
drifter coverage --server filesystem --curve
```

This is the measurement that matters for deciding whether recording more will help. A
curve that climbs toward the floor means corpus growth works and the only remaining cost
is effort. A curve that flattens *below* the floor means no amount of recording fixes it
for your agent, and the honest response is to narrow what you ask Drifter to do rather
than record harder. The output says which of the two it sees, along with the spread, the
subset count and the seed behind every point — see
[`docs/SPEC.md` §15 limitation 16](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)
for why that honesty is load-bearing here specifically.

**To build a corpus for one task:** run your agent against `drifter observe` repeatedly
on the *same* prompt — each run writes one session to `.drifter/runs/`. Vary nothing but
the agent's own nondeterminism. Then re-run `drifter coverage --curve` and watch the
gain-per-session column. Recordings of a *different* server or task are ignored by the
curve and don't help; it tells you how many it dropped.

### Recording a server that needs credentials (requires Drifter 0.3.0)

A `url` server can require authorization. Drifter is its own client to that server: it uses a credential
**you** give it, and never reads, forwards or stores your agent's token. Add an `auth` block to the server in
`drifter.yaml` (a `*_env` field holds the NAME of an environment variable, never the secret, and a pasted secret
is rejected at load):

```yaml
servers:
  - name: remote-crm
    url: https://mcp.example.com/mcp
    auth: {type: bearer_env, token_env: CRM_TOKEN}      # a token you already have
    # auth: {type: oauth, scopes: [crm.read]}           # a login you run once: drifter auth login remote-crm
    # auth: {type: client_credentials, client_id: ci, secret_env: CI_SECRET,
    #        issuer: https://auth.example.com/}          # unattended (CI); or private_key_env for a signed key
```

- **`oauth`:** run `drifter auth login remote-crm` once (opens your browser; `--no-browser` prints the URL
  instead). The login is kept in your OS keyring if the optional `mcp-drifter[keyring]` extra is installed, else in
  a private file under your user config directory, never inside the project. `drifter auth status` shows whether
  you are logged in and until when; `drifter auth logout` removes it. `observe` and `doctor` then use it and refresh
  it; they never start a login themselves. A login Drifter cannot use exits with code 4 and says what to run.
- **`client_credentials`:** nothing is stored. Drifter exchanges the secret (or a signed assertion) for a token on
  each run, and only ever sends it to the `issuer` you name.
- **Recordings** hold the auth type and the scopes the server granted, never a token, code or secret, and a
  recording made under different scopes than another is not silently mixed with it. `drifter run` replays offline
  and needs no credentials.
- **Client identity:** OAuth uses `auth.client_id` if you registered a client (redirect URI
  `http://127.0.0.1/callback`). Otherwise Drifter uses its GitHub Pages client ID with servers that
  advertise client ID metadata documents (CIMD). Other servers must support dynamic client registration.
  CIMD requires the server to accept an OS-assigned port for the loopback callback. If the server
  rejects that port and also supports dynamic client registration, run
  `drifter auth login remote-crm --dynamic-registration` to register the exact callback URI.
- **Limits:** a server that does not advertise PKCE `S256`, or whose endpoints are cleartext on a remote host, is
  refused.
  `drifter doctor` checks each step (login, discovery, PKCE, granted scopes) and says which one failed. See
  [`SECURITY.md`](SECURITY.md) and [`docs/SPEC.md` §5.2](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md).

## Known limitations

- **Segmentation.** Without trace context or an idle gap, the fallback can group
  unrelated calls in one trajectory (spec §15, limitation 8).
- **Description changes.** The description safety check uses a fixed list of
  text patterns. Treat server-provided tool descriptions as untrusted
  (limitation 13).
- **Tool caching.** Mutated tool lists send `ttlMs: 0` and `cacheScope: "private"`
  with the MCP 2026-07-28 handshake. Earlier handshakes omit these fields
  (limitation 15).
- **Replay and Behavior.** Coverage depends on what your recordings contain.
  Calls missing from the corpus can make a run ineligible. With too few valid
  runs, the Behavior verdict is `UNKNOWN`. Use task assertions and safety
  checks for release decisions (limitation 16).

See [the specification](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md#15-known-limitations-stated-plainly).

## Feedback from your own agent

Several of Drifter's defaults are still guesses (every value in `calibration.yaml`), and
whether replay works well enough for a given agent is an open question
([limitation 16](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)). Runs
against real agents are the only way to settle either. If you try Drifter, please
[open a field report](https://github.com/Tunasmelt/Drifter-MCP/issues/new?template=field_report.yml),
even if you only got as far as `drifter init`. For a crash, a hang or a wrong result, use a
[bug report](https://github.com/Tunasmelt/Drifter-MCP/issues/new?template=bug_report.yml).

The most useful thing to paste is `drifter coverage --server <name> --curve`. It runs from
your recordings alone, with no agent runs and no API cost, and it shows whether recording
more would help an agent like yours.

### Sharing a recording

Issues are public, so don't attach recordings to them. If you're willing to share, tick
the box in the field report and we'll arrange a private channel. Before you do, here is
what the files contain.

**`.drifter/runs/*.jsonl` (what to share)**, one file per session:

- the full name, description and input schema of every tool your server lists;
- every tool call: the tool name and **the argument values your agent sent**, such as file
  paths, IDs and search queries;
- the *shape* of each result (its keys and array lengths), never its values;
- timing, error flags, the agent's name and version, and the server's version.

Strings that look like secrets (API keys, tokens, high-entropy credentials) are redacted
before anything is written. Other argument values are not, so a path like
`/home/alice/clients/acme/` is recorded as is. Read the files before sending them, and
leave out any session you wouldn't want someone else to read.

**`.drifter/raw/*.frames` (never share)**: a full copy of every message on the wire,
including **the complete contents of every tool result**. Only secret-shaped strings are
redacted. Replay doesn't need these files, and nobody else does either.

## Design principles

The short version (full list in [`docs/SPEC.md` §3](https://github.com/Tunasmelt/Drifter-MCP/blob/master/docs/SPEC.md)):

- **Replay-first.** Mutation testing runs against recorded or synthesized responses
  by default — a live call under a mutated schema never happens.
- **Structural mutation only.** No free-text generation anywhere in a mutation
  operator. Every operator's output space is closed-set, fixed, and reviewable as
  data.
- **Honest uncertainty.** A verdict is `UNKNOWN`, never a guessed pass, when there
  isn't enough evidence. This applies uniformly — task assertions, fidelity gating,
  and behavioral effect-size scoring all default to "don't know" rather than a
  plausible-looking wrong answer.
- **Secure by default.** No telemetry. No live writes without explicit authorization.
  Recordings stay on your machine, and strings that look like secrets are redacted before
  anything is written. They are not shape-only: see "Sharing a recording" above for what
  each file holds.

## Contributing / project structure

The planning surface (`docs/SPEC.md`, `docs/FEATURES.md`, `docs/PHASES.md`,
`docs/CHANGELOG.md`, `docs/HANDOFF.md`) is locked — see [`CLAUDE.md`](CLAUDE.md) for
the working process this project follows, including why there are no other planning
documents and won't be. Gate 0's research artifacts live under `docs/gate0/`. Module
layout mirrors the pipeline: `record/` → `replay/` → `mutate/` → `evaluate/` →
`mine/` → `policy/` → `cli/`.

## License

[MIT](LICENSE).

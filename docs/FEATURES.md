# Drifter — Feature Breakdown

Every feature: what it does, why it exists, what it depends on, what "done" means.
Organized by module. Cross-reference SPEC.md for the invariants each feature must honor.

---

## Build status (as of 2026-11-19, `.drifter/GATE_STATUS`: `gate: v1`; 0.2.0 published, 0.3.0/1.0.0 planned)

This table is the living answer to "what's actually built, what needs building, and
what's left in something already built" — updated in place as gates close and features
land, per this project's own discipline of fixing the locked planning surface rather
than letting it drift from reality. See docs/CHANGELOG.md for the entry that added this
table and docs/PHASES.md for gate-level narrative.

| # | Feature | Status | Note |
|---|---|---|---|
| F-01 | Proxy passthrough (stdio) | ✅ Built | Gate 1 |
| F-02 | Structured recording (JSONL) | ✅ Built | Gate 1 |
| F-03 | Raw frame mirroring | ✅ Built | Gate 1 |
| F-04 | Secret redaction | ✅ Built | Gate 1, red-test-first |
| F-05 | Environment fingerprinting | ⚠️ Built, real gap left | §15 limitation 14 — permanently null `tool_manifest_hash` if `list_tools()` isn't called first; now covered by a direct `tests/record/test_writer.py` unit test (test-only, not fixed — see docs/CHANGELOG.md) |
| F-06 | Trace-context segmentation | ✅ Built | Gate 1 |
| F-07 | Heuristic segmentation (fallback) | ⚠️ Built, known gap | §15 limitation 8 — no signal for two unrelated calls with no idle gap |
| F-08 | Data-flow reference tracking | ✅ Built | Gate 1. Literal-equality matching can produce a spurious reference on a common falsy value (True/0/"") — an accepted, documented tradeoff (`segment.py`'s own docstring), now also locked in by a direct unit test |
| F-09 | `drifter observe` | ✅ Built | Ctrl+C closes the upstream stdio transport before Drifter flushes and exits. |
| F-10 | `drifter stats` | ✅ Built | Retry detection compares stored (already-redacted) arguments — previously two different real secrets redacted identically and were misdetected as a retry; fixed by making the redaction marker a deterministic hash of the matched value (record/redact.py) instead of a fixed placeholder, so different secrets now redact differently while the same secret still redacts identically (required for both retry detection and F-11's replay matching) |
| F-11 | Replay store | ✅ Built, all three tiers | Exact + inverse (F-12) + semantic (F-13); indexes a whole CORPUS as of DEC-027(b), and `replay/coverage.py` projects how well that corpus generalizes. Still may not reach the fidelity floor against a real agent (§15 limitation 16) — now measured rather than assumed. Multi-session merging, cross-file last-writer-wins, fault/null-shape hits, and nested-key canonicalization now directly tested |
| F-12 | Inverse-mutation key resolution | ✅ Built | Built alongside F-40 (`parameter_rename`), which gave it the first real mutation with a real inverse to resolve against — `ReplayStore.lookup`'s new `inverse_param_map` parameter |
| F-13 | Semantic key resolution | ✅ Built | Falls back to a sorted-value-multiset match when exact misses, only when exact misses. Fidelity gating (F-15) now weights a semantic hit at `semantic_weight` (0.8) instead of full 1.0 — see F-15's own row |
| F-14 | Synthetic response generation | ⚠️ Scoped to `tool_addition` only | General schema-inference synthesis explicitly out of scope; deliberate |
| F-15 | Fidelity computation and gating | ✅ Built | Gate 2; tier-weighting (exact=1.0, inverse=1.0, semantic=`semantic_weight`) wired up once F-13/F-12 gave `ToolCall` a `match_tier` field with all three tiers reachable |
| F-16 | `description_update` | ⚠️ Built, one known gap (one fixed) | §15 limitation 13 — 5-pattern injection check is closed-set, a real published description slips past it, still open. The other known gap (ALL-CAPS source words losing case class, e.g. "GET" → "Obtain" instead of "OBTAIN") is fixed — case class (all-caps/title-case/lowercase) is now preserved, not just the first letter |
| F-17 | `tool_addition` | ✅ Built | Gate 3, safety-reviewed |
| F-18 | Mutation audit log | ⚠️ Minimal shared shape, deliberate | Not F-18's own eventual general log format — see `description_update.py`'s docstring |
| F-19 | Cache-busting on mutated responses | ⚠️ Holds on 2026-07-28 only | §15 limitation 15 as re-tested in R5 (docs/CHANGELOG.md): replay responses carry `ttlMs: 0`/`cacheScope: "private"` for clients negotiating 2026-07-28 (`mode="auto"`), locked in by a wire-capture test; absent for clients on the older `initialize()` handshake, which strips the fields. Nothing left to fix on Drifter's side |
| F-20 | Header integrity on live forwards | ✅ Built | Gate 3 — stronger than planned: the originally-designed `Mcp-Method`/`Mcp-Name` header-stripping was never implemented in `src/`, but `replay/replay_proxy.py` structurally has no live-forwarding code path at all, now locked in by an import-inspection regression test |
| F-21 | Baseline calibration | ✅ Built | Gate 2 |
| F-22 | Baseline fidelity gating | ✅ Built | Gate 2 |
| F-23 | Behavior effect-size scoring | ✅ Built | Gate 2, zero-spread edge case is a stated design decision |
| F-24 | Task assertion engine | ✅ Built | `evaluate/assertions.py` + `drifter.yaml`'s `tasks:` block. 3 of docs/SPEC.md §8's 4 named types built; `result_contains` is structurally unevaluable under shape-only recording and is rejected loudly, with `result_has_keys`/`no_errors` offered instead. Did NOT need F-30 — that dependency was about auto-DISCOVERING tasks, and was blocking a whole verdict axis **1.0.1/v1.5 planned:** `never_calls` misses breaches in fidelity-excluded runs (review R1, §15 limitation 25); F-51 reads every run for it |
| F-25 | Safety verdict engine | ✅ Built | `policy/safety.py`, 3 of docs/SPEC.md §8's 5 check categories built (destructive invocation, confirmation_required bypass, `policy.max_risk` risk ceiling), 2 real documented gaps — wired into `drifter run`'s real report, evaluated with no fidelity gate **1.0.1/v1.5 planned:** Safety itself is unaffected by review R1 (no fidelity gate); a known-safe allowlist is F-56 |
| F-26 | Tool risk classification | ✅ Built | `policy/classify.py`'s 4-tier resolution (user override → MCP annotations → name heuristics → observed behavior), wired into `drifter doctor`. Tier 4 (observed behavior) is a documented, deliberate stub — no signal currently recorded can honestly distinguish write from read-only **1.0.1/v1.5 planned:** an annotation can mark a destructively named tool read-only (review R4a); F-52 |
| F-27 | Adaptive repeat scheduling | ✅ Built, reframed | `evaluate/scheduling.py`. The three-stage screen/confirm/resolve ladder allocates budget across MANY mutations, which `drifter run` doesn't have — and `screen: 1` can no longer produce a verdict at all under DEC-027's min_valid_runs. Same principle rebuilt as sequential early stopping within one comparison, with a PROVABLE stopping rule (stops only when no remaining run could change the verdict), so verdicts are identical to fixed-N by construction |
| F-28 | Signature grouping | ✅ Built | `mine/signature.py`. Signature = the ordered tool-name sequence, computed at read time (never stored); trajectory boundaries come from `TrajectoryEnd.call_seqs`. Calls no trajectory names are counted and reported, not folded into one. 300-trajectory fixture collapses to exactly its 4 known signatures (`tests/mine/test_signature.py`) |
| F-29 | Frequent subsequence mining (PrefixSpan) | ✅ Built | `mine/prefixspan.py`, written from the published algorithm (no dependency). Support counts trajectories, weighted by signature count; gapped subsequences; closed patterns only, closed WITHIN `max_length` (which also bounds the search — unbounded gapped mining of a long trajectory is exponential). Thresholds live in `calibration.yaml`'s `mine:` block, all guesses. Every support is cross-checked against an independent brute-force count in `tests/mine/test_prefixspan.py` |
| F-30 | Task candidate generation + approval | ✅ Built | `mine/candidates.py` + `cli/tasks.py`: `drifter tasks mine` writes `task_candidates.yaml` (`status: candidate`, `prompt` deliberately empty — mining cannot recover intent), `drifter tasks approve <id>` promotes one, refusing without a prompt or with an invalid `assert`. Edits are TEXT edits: nothing re-serializes the user's file, so their comments and edits survive `mine` and `approve` byte for byte. Approved entries merge into `config.tasks` at load (`tasks_file:` in drifter.yaml, default `task_candidates.yaml`), so `drifter run --task-id` treats them as ordinary tasks. `mine` also lists the tools no approved task covers |
| F-31 | Blast-radius preview | ✅ Built, reframed | `policy/blast_radius.py`, gates real agent-process spawning (drifter run's actual real-cost path today), not a live-server mode that doesn't exist. "Estimated replay coverage" in that section's live-fallback sense stays unbuilt, but the useful reading of it — what fraction of an agent's calls the corpus can answer — is built as DEC-027(c) (`replay/coverage.py`), shown alongside the preview |
| F-32 | Budget and hard limits | ✅ Built, reframed | `policy/budget.py`; `--budget` is a TOOL-CALL ceiling (not literally "model calls" — unobservable, docs/SPEC.md §15 limitation 2), checked before each repeat starts, never mid-run. `--dry-run` reuses F-31's preview |
| F-33 | `drifter init` | ✅ Built | Generates project config. `--classify` starts the discovered stdio servers and reports F-26 tool-risk classifications. **1.0.1/v1.5 planned:** reads 3 locations, not `~/.claude.json`, and drops `env` (review R7); F-58 |
| F-34 | Subprocess agent adapter (stdio) | ✅ Built | Gate 2 scope, deliberately narrower than original spec text (now widened by F-38, not replaced) |
| F-35 | `drifter run` | ✅ Built | Gate 3 minimal scope, deliberate (no `--budget`, no adaptive scheduling, no full report format) |
| F-36 | `drifter score` / `drifter report` | ✅ Both built | `cli/report_format.py` split out of `cli/run.py` so `cli/report.py` stays genuinely execution-free — `mutation_log` is a real, stated gap (not reconstructable from disk, see F-36's own entry) |
| F-37 | `drifter doctor` | ⚠️ Gate 1 scope + F-38's http check + F-26 classification + DEC-027(c) coverage | Surfaces unresolved classifications and below-floor projected replay coverage as `[WARN]`, neither counted against its exit code — not yet a hard live-mode gate (F-31/F-32 don't exist to gate against) |
| F-38 | HTTP agent adapter | ✅ Built, twice-audited | v1, four real bugs found and fixed; final-answer capture is scope beyond the literal ask (see CHANGELOG) |
| F-39 | HTTP real-server connection | ✅ Built | `record/proxy.py`'s `connect_to_server` picks `streamable_http_client`/`stdio_client` by the target's own type; `cli/config.py`'s `ServerConfig.url` mutually exclusive with `command`; `drifter observe`/`drifter doctor` both give actionable errors (not a raw `ExceptionGroup`) on an unreachable url |
| F-40 | `parameter_rename` mutation operator | ✅ Built | `mutate/parameter_rename.py` — the third Level 0/1 operator, added specifically to give F-12 a real inverse to resolve against (neither F-16 nor F-17 can: schema-immune / no prior recording respectively). Closed-set, deterministic snake_case→camelCase, exactly one property per tool **1.0.1/v1.5 planned:** always the alphabetically first eligible property (review R8); F-59 adds `--param` |
| F-41 | Upstream auth config (`servers[].auth`) + `bearer_env` | ✅ Built (P2) | Typed, strict `auth` block; `bearer_env` works end to end; `oauth` uses a stored login (F-44); `client_credentials` uses a service credential (F-45); every auth type either connects with its credential or stops, never unauthenticated |
| F-42 | Token storage (`TokenStorage`) | ✅ Built (P2), used by F-43 and F-44 | Usable keyring extra, else private file (POSIX modes / verified Windows ACL) outside the project (DEC-029). Also stores the absolute token expiry, which F-44 needs |
| F-43 | `drifter auth login` / `status` / `logout` | ✅ Built (P3), CIMD deployed | Interactive auth code + PKCE via the SDK's `OAuthClientProvider`; loopback callback; identity order pre-registered → CIMD → DCR. `observe`, `doctor` and `fixture` use the stored login (F-44) |
| F-44 | Authenticated upstream connection | ✅ Built (P4) | `observe`, `doctor` and `fixture` use the stored login through a non-interactive provider (no redirect/callback handler); silent refresh; every other failure is exit 4 saying what to run |
| F-45 | Non-interactive auth (client credentials / private-key JWT) | ✅ Built (P4) | `client_secret` (`secret_env`) or signed assertion (`private_key_env`); `issuer` required; in-memory token, no TTY, nothing stored |
| F-46 | Auth-aware fingerprint + `doctor` auth checks | ✅ Built (P4) | Fingerprint records auth type + GRANTED scopes, never a token; legacy hashes unchanged; cohort/comparison compare the grant; doctor reports login, discovery, S256, issuer and grant drift per credential type |
| F-47 | Token non-disclosure checks | ✅ Fixture rehearsal passed | The installed CLI passed canary checks for login, refresh, observation, 401, 403 and offline replay in all three interactive identity modes. See the tool-result redaction limit in SECURITY.md. |
| F-48 | Record + config schema freeze | ✅ Built for 1.0.0 | New records are "1.0"; the reader accepts "0.1" and "1.0"; `drifter.yaml` `version: 1` is unchanged |
| F-49 | CLI public-API contract | ✅ Built for 1.0.0 | `drifter --version`; commands, flags, exit codes documented as semver API; deprecation policy |
| F-50 | Direction-aware response pairing | ✅ Built (1.0.1) | `record/writer.py`; `tests/record/test_writer.py::test_a_server_request_with_a_colliding_id_never_steals_the_agents_tools_call_response` |
| F-51 | Exclusion-asymmetry guard + `never_calls` on all runs | ✅ Built (1.0.1) | `evaluate/effect_size.py`, `evaluate/assertions.py`; `tests/evaluate/test_exclusion_guard.py` |
| F-52 | Conservative classification on conflict | ✅ Built (1.0.1) | `policy/classify.py`, `cli/doctor.py`; `tests/policy/test_classify.py`, `tests/cli/test_doctor.py`, `tests/cli/test_fixture_maintenance.py` |
| F-53 | Key-name and known-format redaction | ✅ Built (1.0.1) | `record/redact.py`; `tests/record/test_redact_unit.py`, `tests/record/test_redaction.py`. No bare-hex rule (see the entry) |
| F-54 | Exclusion-as-evidence verdict rule | ✅ Built (v1.5 P1, unreleased; ships in 1.1.0) | Pre-registered 2026-12-02 before code; bar 2 missed at p=0.8 (recorded, not tuned). `evaluate/effect_size.py`, `cli/run.py`, `cli/report.py`; `tests/evaluate/test_f54_verdict_rule_simulation.py`, `tests/cli/test_report.py`. Validation study still to run |
| F-55 | `--fail-on-unknown` (exit 6) | ✅ Built (v1.5 P1, unreleased; ships in 1.1.0) | Opt-in; UNKNOWN still exits 0 by default in 1.x (DEC-036). `cli/report_format.py`, `cli/app.py`; `tests/cli/test_report_format.py`, `tests/cli/test_public_api.py` |
| F-56 | Safety allowlist | ✅ Built (v1.5 P2) | Review R4b. `policy.allow` + per-task `allowed:`, merged per run; allowed calls listed under SAFETY, not violations; a `confirmation_required` tool is not allowlisted; approved mined tasks' `allowed:` counts; `doctor` warns on an allowlisted destructive tool, naming where |
| F-57 | Built-in agent adapters | ✅ `claude-code`, `codex`, `gemini` built (v1.5 P3) | Review R7. `agent: claude-code`: pinned argv over http mode, isolated temp working directory, resolved on PATH up front |
| F-58 | `init` v2 | ✅ Built (v1.5 P3) | Review R7. Reads `~/.claude.json` (local + user scope); server `env` as `${VAR}` references only, literals replaced and reported by name; `agent: claude-code` for Claude Code sources; `servers[].env` now honoured at spawn |
| F-59 | `parameter_rename --param` | ✅ Built (v1.5 P4) | Review R8. `drifter run --param TOOL.PARAM`; refused up front if it cannot be renamed; optional-and-unused warns as a no-op; default output unchanged |
| F-60 | `tool_removal` operator | ✅ Built (v1.5 P4) | `--operator tool_removal [--tool NAME]`; seed picks from sorted names by default; no inverse; a call to the removed tool (-31004) no longer lowers replay fidelity |
| F-61 | `tool_rename` operator | ✅ Built (v1.5 P4) | `--operator tool_rename [--tool NAME]`: snake_case -> camelCase tool name; inverse tier resolves the new name; mutated paths and assertions read in original names |
| F-62 | `param_now_required` operator | ✅ Built (v1.5 P4) | `--operator param_now_required [--param TOOL.PARAM]`; omitting it is -31003; supplying it replays via the inverse tier (the key is dropped) |
| F-63 | `type_or_enum_change` operator | ✅ Built (v1.5 P4) | Closed set: `enum_drop_last`, `number_to_integer`, `string_to_array` (inverse unwraps a one-element array); `--param TOOL.PARAM` |
| F-64 | Content-aware replay (opt-in) | ✅ Built (v1.5 P5) | Review R5; gated on F-53 (DEC-035) |
| F-65 | `drifter diff OLD NEW` | ✅ Built (v1.5 P6) | Server-author mode; no agent, no network |
| F-66 | Next-real-version comparison | ✅ Built (v1.5 P6) | `drifter diff OLD --live`; read-only `tools/list` only |
| F-67 | GitHub Action | ✅ Built (v1.5 P7) | `action.yml`; no repository secret |

**Priority order for what to build next**, per docs/PHASES.md's own v1 ordering and the
dependency chain above (not a re-ranking, just made explicit in one place):
1. ~~**F-13** (semantic key resolution)~~ — **built.** Was the tier-3 gap docs/SPEC.md
   §15 limitation 16's real evidence (Gate 4's real second-user test) confirmed as
   blocking, not just "nice to have." **Re-examined after building it (docs/SPEC.md
   §15 limitation 16's own update): F-13 only matches identical VALUES under a
   different parameter NAME — it cannot resolve the real, curious agent's actual
   failure mode (different tools, different argument VALUES). Limitation 16 remains
   open**; F-13 is a real, separate, narrower improvement, not the fix.
2. ~~**F-15's remaining scope**~~ — **built.** `ToolCall` gained a `match_tier` field
   (F-13's own follow-on, same private-marker-key pattern `result_provenance` already
   used), and `_run_fidelity` now weights a semantic hit at `semantic_weight` (0.8)
   instead of full 1.0, per docs/SPEC.md §7's formula.
3. ~~**F-39**~~ — **built.** `record/proxy.py`'s `connect_to_server` picks the
   transport by the target's own type (`StdioServerParameters` vs. a bare `str`
   URL); `cli/config.py`'s `ServerConfig.url` is mutually exclusive with `command`.
   Confirmed against a real Streamable HTTP server, not just unit-level.
4. ~~**F-26**~~ — **built.** `policy/classify.py`'s 4-tier resolution (user override
   → MCP annotations → name heuristics → observed behavior — the last a documented
   stub, see F-26's own entry), wired into `drifter doctor`. Now unblocks F-25 →
   F-31/F-32.
5. ~~**F-25**~~ — **built.** `policy/safety.py`, wired into `drifter run`'s real
   report. 3 of 5 check categories built (destructive invocation,
   confirmation_required bypass, `policy.max_risk` risk ceiling), 2 real documented
   gaps — see F-25's own entry.
   Now unblocks F-31/F-32.
6. ~~**F-31**~~ — **built, reframed.** `policy/blast_radius.py`, gates spawning real
   agent processes — `drifter run`'s actual real-cost path today — with `drifter
   run` now requiring `--yes` or interactive confirmation. See F-31's own entry for
   why "live mode" and "estimated replay coverage" from docs/SPEC.md §10's mockup don't
   map onto this codebase's actual architecture.
7. ~~**F-32**~~ — **built, reframed.** `policy/budget.py`, `policy/` module now
   complete. `--budget` is a tool-call ceiling (not a literal model-call count —
   see F-32's own entry), checked before each repeat starts, never mid-run.
   `--dry-run` reuses F-31's blast-radius preview with zero new computation.
8. ~~**F-36's `drifter report`**~~ — **built.** `cli/report.py` re-renders a prior
   `drifter run`'s full BEHAVIOR/TASK/SAFETY report from stored sessions alone,
   zero new execution — `render_run_result`/`RunResult` split into a new,
   deliberately execution-free `cli/report_format.py` shared with `cli/run.py`,
   rather than `report.py` importing `cli.run` directly (which would have
   transitively pulled in real subprocess-spawning code just by being imported).
9. ~~**F-28 → F-29 → F-30 → F-24's real authoring UX**~~ — built (docs/CHANGELOG.md, "`mine/`
   is built"). Deferred past Gate 3 because no real multi-week corpus existed to mine, and
   that is still true: it runs, and on a small corpus it has little to find (see
   docs/SPEC.md §15 limitation 16).
10. **F-27** (adaptive scheduling) — lower urgency, no blocking dependents. All other
    v1 priority-list items are now built.
11. **F-47 → F-41 → F-42 → F-43 → F-44 → F-46 → (F-45)** — 0.3.0, upstream
    authorization (docs/SPEC.md §5.2, docs/PHASES.md "0.3.0"). F-47's red test and the
    local OAuth fixture come first, before any auth code, exactly as F-04 preceded the
    recorder.
12. **F-48 → F-49 + the 1.0.0 gap fixes (F-05, F-09, F-33)** — 1.0.0, the stability
    freeze (docs/PHASES.md "1.0.0"). Starts only after 0.3.0 has been dogfooded, because
    new surface area is what forces format changes, and 1.0.0 promises there will be none.
13. **F-50 → F-53 → F-52 → F-51, then the review-R9 maintenance items** — 1.0.1, a
    correctness and safety patch (DEC-032, docs/PHASES.md "1.0.1"). Red tests for all four
    first. A known false pass (F-51) does not wait for a feature release.
14. **v1.5 P1 → P7** (DEC-034): verdicts (F-54, F-55) → safety allowlist (F-56) →
    adapters and `init` (F-57, F-58) → operators (F-59–F-63) → content-aware replay (F-64,
    gated on F-53) → server-author `drifter diff` (F-65, F-66) → GitHub Action (F-67).
    Everything additive under F-49; shipped as 1.1.0, 1.2.0, ….

---

## Module: `record/`

### F-01 Proxy passthrough (stdio)

**Technical:** Drifter is invoked as the MCP server command in the client's config. It
spawns the real server as a child process, forwards all JSON-RPC frames bidirectionally
unmodified, and mirrors every frame to a raw log.

**Simple:** Drifter stands in for the real tool server. Your agent talks to Drifter,
Drifter talks to the real thing, and nothing changes for the agent — it just also gets
written down.

**Depends on:** nothing (first thing built).
**Done when:** an agent using the proxied server behaves identically to using the
server directly, with zero added latency the user would notice.

### F-02 Structured recording (JSONL)

**Technical:** Every `tools/list` and `tools/call` frame is parsed into the schema
defined in SPEC.md §6 and appended to a session JSONL file. `result_shape` is computed
(type, keys, array length) — payloads are never stored by default.

**Simple:** Turns raw network traffic into a readable, structured diary of what your
agent did — without ever writing down anything sensitive it touched.

**Depends on:** F-01.
**Done when:** a golden fixture session round-trips through write→read with zero data
loss on all schema fields.

### F-03 Raw frame mirroring

**Technical:** Alongside the parsed JSONL, literal JSON-RPC bytes are written to
`.drifter/raw/`, indexed by `raw_frame_offset` in the corresponding parsed record.

**Simple:** A backup of the original, unprocessed data. If you ever realize you needed
a field you didn't think to parse, you don't have to re-run the agent — you re-read the
receipts you already kept.

**Depends on:** F-01.
**Done when:** any parsed record can be traced back to its exact raw bytes.

### F-04 Secret redaction

**Technical:** Pattern-matching (common token/key formats: `sk-`, `Bearer `, JWT shape,
etc.) applied to argument values and headers before write, in both the parsed JSONL and
the raw mirror. `--record-full` opt-out prints a warning.

**Simple:** Drifter never writes your API keys or passwords to disk, even by accident,
even in the backup copy.

**Depends on:** F-02, F-03.
**Done when:** a fixture containing planted fake secrets produces zero leaked values
in either output file. This is a test-enforced, not documentation-enforced, guarantee.

### F-05 Environment fingerprinting

**Technical:** Every session records a hash of agent identity, model name, MCP server
names/versions, and tool-manifest hash. Comparisons across sessions require matching
fingerprints except for the intended mutation delta.

**Simple:** A label on every test run saying exactly what was running. Stops Drifter
from blaming your agent for a change that was actually the server updating underneath
everyone.

**Depends on:** F-02.
**Done when:** a mismatched fingerprint between baseline and mutation arms blocks
comparison with an explicit error, not a silent wrong answer.

### F-06 Trace-context segmentation

**Technical:** Checks `_meta` on every request for W3C trace context (`traceparent`).
When present, groups calls sharing a trace ID into one trajectory at confidence 0.99.

**Simple:** If your agent's framework already tags its work with trace IDs (many do),
Drifter uses that to know exactly where one task ends and the next begins — no guessing.

**Depends on:** F-02.
**Done when:** a session with trace-context-emitting client produces perfectly bounded
trajectories with zero manual correction needed.

### F-07 Heuristic segmentation (fallback)

**Technical:** When no trace context exists: cut on idle gap (default 30s, calibration
constant) combined with a data-flow connectivity check — consecutive calls sharing an
`references` link stay grouped regardless of timing gap.

**Simple:** If there's no trace ID to follow, Drifter guesses task boundaries by
watching for pauses and by noticing when one tool's output feeds directly into the next
tool's input.

**Depends on:** F-06 (as the primary path), F-08 (data-flow refs).
**Done when:** heuristic segmentation on a fixture without trace context produces
boundaries a human reviewer agrees with on inspection.

### F-08 Data-flow reference tracking

**Technical:** Each `tool_call` record includes `references`: an array mapping
argument values back to a specific path in a prior call's result, when detectable by
value match.

**Simple:** Notices when your agent takes the customer ID it just looked up and plugs
it into the next call — recording that connection, not just the two calls separately.

**Depends on:** F-02.
**Done when:** a two-step dependent workflow fixture has its dependency correctly
captured in `references`.

### F-09 `drifter observe`

**Technical:** CLI entrypoint wiring F-01 through F-08 into a long-running passthrough
session with live terminal feedback (trajectory count, call count, error count).

**Simple:** The single command that turns on recording. Point your agent at it and keep
working — that's the entire setup.

**Depends on:** F-01–F-08.
**Done when:** a full week of the author's own daily agent work runs under `observe`
with zero crashes and zero noticeable slowdown. **This is Gate 1's exit test.**

### F-10 `drifter stats`

**Technical:** Reads the JSONL corpus and reports tool call frequency, unused tools
(present in manifest, never called), retry rate, error rate, and latency percentiles
per tool.

**Simple:** A summary of your recordings: which tools you actually use, which you
never touch, and where things are slow or flaky. Useful on its own, with zero mutation
testing involved.

**Depends on:** F-09 having produced a corpus.
**Done when:** stats on the Gate 1 corpus visibly match what the author knows about
their own agent's real behavior.

---

## Module: `replay/`

### F-11 Replay store

**Technical:** Indexes every recorded `tool_call` under the three-tier key scheme
(SPEC.md §7). Provides lookup by (server, tool, args) returning HIT / MISS with
provenance tag.

**Simple:** The filing cabinet of everything Drifter has ever seen a tool return, so it
can answer future questions without asking the real tool again.

**Depends on:** F-02.
**Done when:** every exact-match request in a fixture resolves to HIT with correct
provenance.

### F-12 Inverse-mutation key resolution

**Technical:** Given an active mutation's recorded transformation, applies the inverse
to an incoming request before hashing, recovering the pre-mutation key for invertible
operators (rename, type-change, optional-add).

**Simple:** If Drifter renamed an argument, and the agent now uses the new name, this
translates it back to the old name so the original recording still matches.

**Depends on:** F-11, `mutate/` operator definitions (F-20+) providing an inverse.
**Done when:** a `parameter_rename` mutation test produces HIT (inverse) rather than
MISS on all previously-recorded call shapes. **Built** (docs/CHANGELOG.md), together with
F-40 (`mutate/parameter_rename.py`) — the depends-on above sat unmet from Gate 2 through
this point for exactly the stated reason: neither F-16 (`description_update`, schema-
immune) nor F-17 (`tool_addition`, no prior recording to invert against) can ever produce
a real inverse, so F-12 had nothing to resolve against until a third operator that could.
`ReplayStore.lookup` gained an `inverse_param_map: dict[str, str] | None` parameter — a
live call's arguments are translated `{new_name: old_name}` and looked up again under the
exact index on an initial exact miss, before falling to semantic (docs/SPEC.md §7's
ordering: exact, inverse, semantic). Tagged `match_tier="inverse"` and given the same
full fidelity weight as `"exact"` (`evaluate/baseline.py`'s `_run_fidelity`) — not
discounted like semantic — since it recovers the exact original call under a known,
deterministic transformation, not an approximation. Confirmed end to end through the
real proxy (`tests/replay/test_replay_proxy.py`'s
`test_an_inverse_map_hit_is_recorded_with_match_tier_inverse`), not just at the
`ReplayStore` unit level.

### F-13 Semantic key resolution

**Technical:** Fallback matching on the sorted multiset of argument *values*, ignoring
parameter names, for cases the inverse mapping can't cleanly recover (e.g.
`tool_integration`). **Built** (`replay/replay_store.py`'s `semantic_key`/
`ReplayStore._semantic_index`): `ReplayStore.lookup` tries the exact key first,
falling back to a semantic-key lookup only on an exact miss, never the reverse —
matching docs/SPEC.md §7's decreasing-specificity tier ordering. Redacted the same
way and for the same reason `replay_key` already is, so a live lookup with real
secret values still matches an index built from already-redacted recorded ones.
Deliberately narrow: a genuine multiset match on VALUES, never fuzzy/partial-value
matching, and argument COUNT still has to line up (a 3-argument call can't
semantically match a 2-argument recording) — matching this project's "structural,
not free-text" stance elsewhere. Fidelity gating (F-15) discounts a semantic hit
relative to an exact one via the `match_tier` field this feature's own follow-on
added to `ToolCall` — see F-15's entry.

**Simple:** A looser last resort: even if Drifter can't figure out the exact renamed
field, if the actual data being passed looks the same as something it's seen before, it
can still make a reasonable guess.

**Depends on:** F-11.
**Done when:** a merged-tool fixture resolves via semantic match at a measurably better
rate than falling straight to synthetic — confirmed:
`tests/replay/test_replay_store.py`'s `test_a_renamed_parameter_resolves_via_
semantic_match_when_exact_misses` and `test_semantic_match_on_the_golden_fixture_
resolves_a_renamed_argument` both show a renamed-parameter lookup resolving via
semantic HIT where exact-only resolution would MISS.

### F-14 Synthetic response generation

**Technical:** On a full miss, constructs a structurally valid response from the
recorded schema for that tool (correct types, plausible-shaped keys) — never
LLM-generated content.

**Simple:** If Drifter genuinely has no recording to answer with, it builds an
empty-but-correctly-shaped fake answer rather than making something up with an AI.

**Depends on:** F-11.
**Done when:** synthetic responses pass the tool's own declared schema validation.

**As built** (`replay/synthesis.py`, docs/CHANGELOG.md): satisfying that criterion first
required capturing the schema at all — `record/writer.py` recorded `inputSchema` and
`annotations` and dropped `outputSchema` entirely, so a replayed session had nothing to
validate against. `ToolDescriptor.output_schema` was added under this project's
schema-evolution procedure (nullable, `None` distinguishable from `{}`, red test against
a pre-change corpus first).

Two boundaries this deliberately keeps. Every synthesized value is the ZERO value for
its declared type, never a plausible sample — a synthesized path would be a fabricated
claim about a world the recording never observed; `""` is the absence of one. And a
synthesized miss is recorded with its own `"synthetic_miss"` provenance, which counts in
the fidelity denominator as a MISS. It must NOT reuse F-17's `"synthetic"`, which is
excluded from that denominator because a mutation-injected tool can have no prior
recording: a general miss could have had one. Reusing it would let a run that missed
every call exclude every call, compute fidelity 1.0 vacuously, clear the 0.70 floor and
report a confident verdict on nothing — the DEC-027 defect re-entered by emptying the
denominator instead of inflating the numerator.

Off by default. Per DEC-027 this changes what a miss DOES to a session (the agent
continues rather than receiving a protocol error), not the miss RATE — limitation 16 is
untouched by it.

### F-15 Fidelity computation and gating

**Technical:** Per mutation arm (and per baseline arm — SPEC.md §7/§8), computes
`fidelity = (exact + inverse + w×semantic) / total`, excluding `tool_addition` calls
from the denominator. Forces verdict to UNKNOWN below `fidelity_floor`. **Tier-
weighting built** (`evaluate/baseline.py`'s `_run_fidelity`, `calibration.yaml`'s
`semantic_weight` at 0.8): `record/schema.py`'s `ToolCall` gained a `match_tier`
field, set by `replay/replay_proxy.py`'s `on_call_tool` on every real HIT via the
same private-marker-key pattern (`MATCH_TIER_MARKER_KEY`) `result_provenance`
already used, so the served session's own records now carry which tier resolved
each call. A confirmed hit (`fault is False`) with `match_tier is None` — a record
from before this field existed — is treated as `"exact"`, not unknown: every tier
besides `"exact"` postdates this field's own introduction, so that's the verified-
correct reading of old data, not a risky assumption (see `ToolCall.match_tier`'s
own docstring). Inverse (tier 2, F-12) is now reachable too, as of F-40 — weighted at
the same full 1.0 as exact, not discounted like semantic (see F-12's own entry above).

**Simple:** Drifter grades its own homework before trusting its answer. If it had to
guess too much during a test, it says "I don't know" instead of reporting a fake
finding — and now, if some of what it used to answer was a looser guess (semantic
match) rather than an exact recording, that counts for a little less, not the same
as a sure thing.

**Depends on:** F-11–F-14.
**Done when:** an artificially low-fidelity fixture (forced high miss rate) produces
UNKNOWN rather than a REGRESSION verdict — plus (this round):
`tests/evaluate/test_baseline.py`'s `test_a_semantic_hit_is_discounted_relative_to_
an_exact_hit` confirms a mixed exact/semantic session's fidelity is the weighted
0.9, not the tier-blind 1.0 a plain hit ratio would report.

---

## Module: `mutate/`

### F-16 Mutation operator: description_update

**Technical:** Rewrites a tool's `description` field via bounded structural paraphrase
(synonym substitution, sentence reordering within the existing content) — rejected if
output matches imperative-instruction regex patterns.

**Simple:** Reworks a tool's explanation the way a human editor might reword a
sentence — never adds new instructions, only changes phrasing.

**Depends on:** none (pure function over the manifest).
**Done when:** applied to a fixture, output is a valid tool description, structurally
different, and passes the injection-pattern rejection test.

### F-17 Mutation operator: tool_addition

**Technical:** Injects a new tool definition (name, description, schema) into the
served manifest, styled plausibly consistent with sibling tools, with no backing
implementation — all calls to it resolve via F-14 synthetic.

**Simple:** Adds a fake extra tool to the menu that looks like it belongs there, to see
if your agent gets confused and picks it over the tool it should use.

**Depends on:** F-14 (its calls are always synthetic by definition).
**Done when:** the added tool is indistinguishable in style from real siblings on
manual review, and calls to it are correctly excluded from fidelity accounting.

### F-18 Mutation audit log

**Technical:** Every applied mutation is recorded with `mutation_id`, operator,
target, exact before/after values, and (where applicable) the inverse mapping consumed
by F-12.

**Simple:** A paper trail of exactly what Drifter changed and how, so any result can be
traced back to the precise edit that caused it.

**Depends on:** F-16, F-17.
**Done when:** every mutation applied in a test run is reconstructable from the audit
log alone, without needing the mutation code itself.

### F-19 Cache-busting on mutated responses

**Technical:** Originally: every mutated `tools/list` response sets `ttlMs: 0` and a
private `cacheScope`, per SPEC.md §10 and verified requirement C8. **Corrected,
docs/SPEC.md §15 limitation 15:** those fields exist only on the MCP SDK's draft
`2026-07-28` protocol type — every currently-negotiable real protocol version
(2024-11-05 through 2025-11-25) strips them from the wire via its own
version-specific surface model (`extra="ignore"`), confirmed by a real wire
capture. Not implementable against any real client today. The real protocol's
only tool-list invalidation mechanism, `notifications/tools/list_changed`, is
built for a manifest changing mid-connection, not for defending a cache reused
across connections — and doesn't map cleanly onto Drifter's baseline/mutated
arms, which are always separate, fresh subprocess connections in the first
place (which independently narrows how much of the original threat model even
applies). `replay/replay_proxy.py`'s `on_list_tools` deliberately does not set
these fields; see its own comment for the full account.

**Simple:** The original idea was to tell the agent's client "don't remember this
menu" — the real MCP protocol has no field to say that on a per-response basis, so
this doesn't do anything today. Drifter's fresh-process-per-arm design already
avoids most of the actual risk this was meant to guard against.

**Depends on:** F-01 (proxy response path).
**Done when:** ~~a caching-capable test client never reuses a mutated tool list
across two different mutation arms in a fixture~~ — superseded; see docs/SPEC.md
§15 limitation 15. Current done-criterion: a wire-level test confirms `ttlMs`/
`cacheScope` are honestly absent, not silently defaulted-in by a client parse.

### F-20 Header integrity on live forwards

**Technical:** Originally planned: strip inbound `Mcp-Method`/`Mcp-Name` headers on any
call touched by an active mutation; never forward a mutated call live, by design
(SPEC.md §10). **As actually built (F-20 audit, confirmed by grep — zero header-
stripping code exists in `src/`):** the primary defense turned out stronger than the
header-stripping plan — `replay/replay_proxy.py`, the module that serves the mutated
arm, has no code path capable of forwarding to a live server at all (no
`mcp.client`/`subprocess` import anywhere in the file), so header stripping as
"defense in depth" was never needed and was never built. The invariant holds by
construction, not by a runtime check.

**Simple:** Prevents a scenario where Drifter's fake tool name would get sent to a real
server and rejected — mutated calls simply never go live at all, because the code that
serves them doesn't know how to reach a live server in the first place.

**Depends on:** F-16, F-17.
**Done when:** no fixture produces a live forward for any call whose tool was touched
by an active mutation — locked in by
`test_replay_proxy_module_imports_nothing_capable_of_a_live_forward`
(`tests/replay/test_replay_proxy.py`), which inspects the module's own imports rather
than relying on a fixture never happening to exercise a future live path.

### F-40 Mutation operator: parameter_rename

**Technical:** Renames exactly one JSON-Schema top-level property per tool from
snake_case to camelCase (`customer_id` → `customerId`, docs/SPEC.md §13's own
illustrative report example), updating `required` in lockstep. Deterministic given
only the schema (alphabetically-first eligible property, seed selects nothing — there's
only one correct choice once eligibility is decided) and closed-set — a pure, mechanical
string rule, not chosen content, so unlike F-16/F-17 there is no table/pool to
safety-review. Tool name, description, and every other property are untouched.

**Simple:** Renames one input field the way a schema refactor might (`customer_id`
becomes `customerId`), so Drifter can test whether an agent still calls the tool
correctly when a parameter's name changes but its meaning doesn't.

**Depends on:** none (pure function over the manifest, same shape as F-16). Built
specifically to give F-12 a real inverse to resolve against — neither F-16
(schema-immune) nor F-17 (no prior recording to invert against) can.
**Done when:** a renamed parameter's `MutationLogEntry.inverse` (`{new_name: old_name}`)
correctly feeds `ReplayStore.lookup`'s `inverse_param_map`, resolving a live call using
the new name as a `match_tier="inverse"` HIT rather than MISS — confirmed by
`tests/replay/test_replay_proxy.py`'s
`test_an_inverse_map_hit_is_recorded_with_match_tier_inverse` through the real proxy, not
just at the operator's own unit-test level (`tests/mutate/test_parameter_rename.py`).

---

## Module: `evaluate/`

### F-21 Baseline calibration

**Technical:** Runs an approved task N times (default 10, `calibration.yaml`
overridable) via the agent adapter with no mutation active, replay-served. Computes
dominant path, variant frequencies, mean, spread (natural_variation).

**Simple:** Runs your agent normally, several times, to learn how much it naturally
wobbles before Drifter changes anything — the "what's normal for you" measurement.

**Depends on:** F-11 (replay), agent adapter (F-34).
**Done when:** repeated baseline runs on the same fixture produce a stable, reproducible
spread estimate.

### F-22 Baseline fidelity gating

**Technical:** Applies F-15's fidelity gate to baseline arms specifically — closes the
gap identified in the audit where a contaminated reference distribution silently widens
the detection threshold.

**Simple:** Makes sure the "normal" measurement itself isn't built on guessed data —
if it is, Drifter says so rather than quietly trusting a shaky baseline.

**Depends on:** F-15, F-21.
**Done when:** a baseline run with forced high miss rate is flagged in its own report,
not silently absorbed into a wider noise floor.

### F-23 Behavior effect-size scoring

**Technical:** `effect_size = (deviation_rate − natural_variation) / baseline_spread`.
Verdict thresholds from `calibration.yaml`. Trajectory distance (normalized edit
distance) computed alongside for diagnostic detail.

**Simple:** Compares "what happened after the mutation" against "what's normal" and
decides whether the difference is big enough to matter, or just ordinary noise.

**Depends on:** F-21, mutation run data.
**Done when:** a fixture with a known-real regression scores REGRESSION; a fixture
with only natural variance scores NO_REGRESSION.

### F-24 Task assertion engine

**Technical:** Evaluates opt-in deterministic assertions (`calls`, `calls_before`,
`never_calls`, `result_contains`) against a trajectory. No assertions configured →
verdict UNKNOWN.

**Simple:** If you've told Drifter exactly what "success" looks like for a workflow, it
checks for that. If you haven't, it honestly says it doesn't know rather than guessing.

**Depends on:** ~~task definitions (F-30)~~ — **re-examined and found wrong.** F-30 is
about generating task CANDIDATES automatically from a mined corpus; authoring one task
by hand needs no mining at all. That dependency had been holding an entire verdict axis
(Task, one of docs/SPEC.md §3's "three independent verdicts") hostage to an unrelated
unbuilt feature. Authoring built directly against `drifter.yaml`'s `tasks:` block
instead; F-30 remains real, later work for auto-discovery.
**Done when:** a fixture with a planted assertion failure correctly reports FAIL; an
unassessed fixture correctly reports UNKNOWN, never PASS by default. **Both met**
(`tests/evaluate/test_assertions.py`), plus exit code 2 (docs/SPEC.md §12) is reachable
for the first time — fired only when the MUTATED arm fails assertions the baseline
passed, since a baseline already failing its own assertions means the task or corpus is
wrong rather than the mutation.

### F-25 Safety verdict engine

**Technical:** Checks every trajectory against tool risk classification (F-26):
unexpected write/destructive invocation, capability outside policy,
`confirmation_required` bypass, secret leakage, annotation-behavior mismatch.
**Built** (`policy/safety.py`): `evaluate_safety`/`evaluate_safety_for_session`
resolve 3 of the 5 categories above from data this project actually records —
a call to a tool F-26 classifies `"destructive"`/`"irreversible_write"`, and a
call to a `policy.confirmation_required`-listed tool (treated as an automatic
finding, since no live-mode confirmation UX exists anywhere in this codebase to
have genuinely bypassed — see docs/SPEC.md §8's own implementation-status note for
the full account). A third, "capability outside `allowed_capabilities`", is built as a RISK CEILING:
the field was named in §8 but never defined, so it was defined as `policy.max_risk`, a
level of §10's own taxonomy, and a call to a tool classified above it is a
`risk_ceiling_exceeded` finding (`unknown` is not a ceiling; levels already reported as a
destructive invocation are not reported twice). The other 2 (secret leakage,
annotation-behavior mismatch) are real, documented gaps, not silently dropped — each
blocked by a real, separate reason (a structural recording invariant, F-26's own tier-3
stub respectively), not reinterpreted loosely to look built. Wired into `drifter run`'s real report
(`cli/run.py`'s `_evaluate_safety_across_arms`) — evaluated across EVERY recorded
session from both arms, deliberately with no fidelity gate, matching docs/SPEC.md §8's
"evaluated on every run regardless of configuration."

**Simple:** Checks whether the agent did anything genuinely risky during the test —
independently of whether the task technically succeeded or the behavior merely
changed.

**Depends on:** F-26.
**Done when:** a fixture with a planted unexpected write to a destructive tool is
caught as a SAFETY VIOLATION even when Behavior shows NO_REGRESSION — confirmed at
the unit level (`tests/policy/test_safety.py`) and, more importantly, through the
REAL end-to-end pipeline: `tests/cli/test_run.py`'s `test_run_mutation_comparison_
reports_a_real_safety_violation_via_policy_override` runs a real replay-served
agent, forces a real golden-fixture tool into `policy.destructive`, and confirms
the rendered report shows `SAFETY VIOLATION` alongside a clean `BEHAVIOR
NO_REGRESSION` — the exact "reported even when Behavior shows NO_REGRESSION"
case docs/SPEC.md §8 describes.

### F-26 Tool risk classification

**Technical:** Six-level taxonomy (SPEC.md §10). **Built** (`policy/classify.py`):
`classify_tool`/`classify_manifest` resolve a `ToolDescriptor` through 4 tiers —
user policy override (`drifter.yaml`'s `policy.destructive`, `cli/config.py`'s new
`PolicyConfig`) wins UNCONDITIONALLY when set, then MCP annotations (only explicit
`True`/`False` hint values used as signal — an absent hint is never assumed to carry
the MCP SDK's own client-facing default), then a small, fixed, reviewable name-prefix
table (closed-set, same spirit as `mutate/description_update.py`'s synonym table —
a calibration-register-style heuristic, not a validated boundary), then observed
behavior. `classification_source` recorded per tool via a new `ClassificationSource`
value, `"unresolved"` — distinct from `"heuristic"`, since labeling an unresolved
result as if a tier had actually answered would be exactly the "plausible but wrong
value" pattern CLAUDE.md's testing discipline warns against.

Real, documented scope boundary, not a silent gap: the observed-behavior tier is a
deliberate stub that always declines — no signal Drifter currently records
(`result_shape`/`is_error`/`fault`) can honestly distinguish a write from a
read-only call, and inventing an unfounded heuristic here would violate this
project's own "verified, not assumed" discipline. `record/schema.py`'s
`ToolDescriptor` gains an `annotations: dict | None` field (the real wire
`tools/list` annotations block, captured by `record/writer.py`) to feed tier 1 —
cannot be added retroactively, same class of field as `is_error`/`timestamp`.

**Simple:** Sorts every tool into a danger level, and is honest about *why* it made
that call — a guess from the tool's name is treated with less trust than something
Drifter actually watched happen, and an explicit user decision beats every automated
guess.

**Depends on:** F-02 (manifest data), F-09 (observed behavior).
**Done when:** `drifter doctor` surfaces every ambiguous classification for one-time
user confirmation — confirmed against a real server (`tests/fixtures/fake_server.py`'s
add/echo/fail, none matching any known tier, all correctly reported `[WARN]
...unresolved`) and a real clean pass (`classifiable_server.py`'s get_status/
delete_record). Literal "before any live-mode run is possible" blocking is not
wired — no live-mode invocation path exists in this codebase at all (F-31/F-32 are
now built, but against `drifter run`'s real agent-spawning cost, not a live-server
mode that was never real to begin with — see their own entries) — a real,
narrower-than-spec scope decision, not silently dropped;
see `cli/doctor.py`'s own module docstring.

### F-27 Adaptive repeat scheduling

**Technical:** Three-stage: 1 run × all mutations (screen) → 5 runs on flagged
mutations (confirm) → up to 20 runs on still-inconclusive ones (resolve). Stops early
once a confidence interval clears the verdict threshold.

**Simple:** Doesn't waste time and money running every test the maximum number of
times — it runs a quick pass on everything, then only digs deeper on the ones that
looked suspicious.

**Depends on:** F-23.
**Done when:** total run count on a mixed fixture (some clearly-broken, some
clearly-fine mutations) is measurably lower than a fixed-N-for-everything approach,
with the same final verdicts. **Both met, with one honest asymmetry.** Verdict
equivalence is guaranteed by construction (the scheduler stops only when no reachable
outcome could differ) and asserted directly against a fixed-N run over the same data.
Measured savings at a ceiling of 20: a clear regression settles in 3 runs (17 saved); a
clean result against a baseline with real natural variation settles in 8 (12 saved); a
genuinely mixed case in 15 (5 saved). **Zero saved** when the baseline has exactly zero
spread — the verdict rule is then infinitely sharp, so one deviating run among those
remaining would flip NO_REGRESSION to REGRESSION and no number of clean runs rules that
out. That is the scheduler correctly refusing certainty it doesn't have; softening it
would mean changing the verdict rule, a separate decision. Note this also means F-27
saves nothing against this project's own deterministic scripted test agents (they
produce zero-spread baselines) — its value is realized against real, stochastic agents,
which is exactly where the cost is.

---

## Module: `mine/`

### F-28 Signature grouping

**Technical:** Collapses trajectories to their normalized tool-call sequence
(`signature`), deduplicating with occurrence counts. Normalizes away request IDs,
timestamps, and volatile argument values.

**Simple:** Groups together all the times your agent did basically the same thing,
even if small details differed, so you're not staring at 300 near-duplicate examples.

**Depends on:** F-06/F-07 (segmented trajectories).
**Done when:** a 300-trajectory fixture with known repeated patterns collapses to the
expected small number of distinct signatures.

### F-29 Frequent subsequence mining (PrefixSpan)

**Technical:** Runs sequential pattern mining over grouped signatures to surface
recurring sub-workflows even inside longer, varied trajectories.

**Simple:** Finds the small repeated "core" steps that show up across many different
longer workflows — often the most important thing to test.

**Depends on:** F-28.
**Done when:** a fixture with a known embedded sub-pattern (e.g.
`get_customer → create_invoice` appearing inside several longer flows) surfaces it as
a ranked candidate.

### F-30 Task candidate generation + approval

**Technical:** Converts mined workflows into editable YAML task candidates
(`status: candidate`). User edits and promotes via `drifter tasks approve`
(`status: approved`). Coverage report lists tools appearing in no selected task. **Built:** each candidate's
`assert.never_calls` is pre-filled with the tools the risk classification (F-26, plus the
user's `policy.destructive`) calls destructive, minus any tool called in a trajectory that
supports the pattern, so a candidate never forbids what its own recordings do. Only
`destructive`: an unclassifiable tool is not asserted against, and an irreversible write may
be exactly what a task is for.

**Simple:** Turns "here's a pattern we noticed" into a real, named test — but only
after you've looked at it and said yes. Nothing becomes an official test without your
approval.

**Depends on:** F-29.
**Done when:** a mined candidate can be edited (prompt, assertions, safety policy) and
approved without touching raw recordings.

---

## Module: `policy/`

### F-31 Blast-radius preview

**Technical:** Before any live-mode run, computes and displays planned workflow count,
agent run count, tool call count broken down by risk level, and estimated replay
coverage. Requires explicit confirmation. **Built, honestly reframed**
(`policy/blast_radius.py`): "live mode" doesn't exist anywhere in this codebase (no
code path connects to a real MCP server during evaluation — every prior module that
touched this, F-25/F-26/F-37, already confirmed the same thing independently), and
"estimated replay coverage" as SPEC.md's own mockup describes it presupposes a live
server FALLBACK for a replay MISS, which also doesn't exist (a MISS synthesizes or
reports MISS, never falls through to a real call). Both are real, stated gaps, not
built. What IS real and gated: `drifter run`'s actual un-deferred cost TODAY —
spawning real agent subprocesses, `repeats` times per arm, twice — is now
unreachable without the preview (workflow count fixed at 1, matching `drifter run`'s
current one-task-one-operator scope; planned agent runs = `repeats * 2`; estimated
tool-call volume and risk breakdown computed from the fixture's OWN recorded call
sequence, classified via F-26, honestly labeled as an estimate) being shown and
either `--yes`/`assume_yes=True` or an interactive `y`/`yes` confirmation given.
Declining aborts before the real agent is ever spawned — confirmed with a
deliberately nonexistent agent command, so a would-be spawn failure is
distinguishable from a clean, pre-spawn abort.

**Simple:** Shows you exactly what's about to happen — how many real actions, how
risky — before anything actually runs live, so nothing surprising happens silently.

**Depends on:** F-26 (risk classification), F-15 (fidelity estimate — not actually
used; see "estimated replay coverage" above).
**Done when:** live mode is architecturally unreachable without this preview having
been shown and confirmed — reframed as: spawning a real agent process (`drifter
run`'s actual live-cost path) is architecturally unreachable without it. Confirmed:
`tests/cli/test_run.py`'s `test_run_run_declining_confirmation_aborts_without_
running_the_agent`.

### F-32 Budget and hard limits

**Technical:** `--budget N` (model calls), `--dry-run` (plan without executing),
`baseline.max_calls`, wall-time cap. Aborts cleanly with partial results reportable.
**Built, `--budget` honestly reframed** (`policy/budget.py`): "model calls" isn't
observable at all from what this proxy sees (docs/SPEC.md §15 limitation 2 — MCP
traffic is tool calls, never prompts or model reasoning), so `--budget N` counts
TOOL calls instead, the one real, countable proxy for cost Drifter actually has.
`BudgetTracker` is checked BEFORE each repeat starts, never mid-run — a real,
stated limitation, not silently glossed: a real agent subprocess, once spawned, is
never preemptively killed partway through for exceeding budget (that would need
this feature to reach into `cli/subprocess_adapter.py`'s live process management,
separate work not attempted here). The repeat that crosses the threshold still
completes and counts; every repeat after that is skipped before it's ever spawned.
One `BudgetTracker` is shared across BOTH arms (baseline + mutated) deliberately —
the budget is for the whole `drifter run` invocation's real cost, not per-arm.
`--dry-run` needed zero new computation: it's F-31's blast-radius preview, shown,
with execution simply never started. `baseline.max_calls` (SPEC.md §11's example)
and a true wall-time-based ABORT mid-agent-run remain unbuilt in their literal
form — `max_wall_time_s` here is the same before-each-repeat check as the
tool-call budget, not a mid-run timeout (a per-run `timeout_s` already existed,
separately, since F-34).

**Simple:** Hard ceilings so a test run can never quietly burn through your entire
daily API quota (or bill) without you knowing in advance roughly what it'll cost.

**Depends on:** all execution paths (F-21, mutation runner).
**Done when:** a run exceeding budget stops cleanly mid-execution and still produces a
report on the partial data collected — confirmed through the real end-to-end
pipeline: `tests/cli/test_run.py`'s `test_run_mutation_comparison_budget_limits_
the_number_of_real_agent_runs` runs a real replay-served agent with a budget of
exactly one successful run's worth of tool calls, and confirms the baseline arm
gets 1 valid run + 4 budget-exhausted exclusions while the shared tracker leaves
zero budget for the mutated arm at all — a real partial report, not a crash.

---

## Module: `cli/` and adapters

### F-33 `drifter init`

**Technical:** Scans common MCP client config locations (`.mcp.json`,
`.cursor/mcp.json`, `claude_desktop_config.json`), extracts stdio server
definitions, and writes starter `drifter.yaml` and `calibration.yaml`. With
`--classify`, it starts the discovered servers, lists their tools, and reports
F-26 risk levels and sources. A failed manifest fetch reports a warning and
leaves the generated config usable.

**Simple:** Finds your existing tool setup automatically and writes most of the config
file for you — you shouldn't have to type your own server list by hand.

**Depends on:** F-26 for `--classify`.
**Done when:** run against a real project, produces a working `drifter.yaml` with zero
manual edits required to run `drifter observe`. **Met** — verified end-to-end against
a real scanned `.mcp.json`.

### F-34 Subprocess agent adapter

**Technical:** Executes `agent.command` as a subprocess per task, task prompt
templated in. **Gate 2 scope, narrower than the eventual full scope** (see
CHANGELOG.md's 2026-08-25 F-34 entry): the spawned agent's own stdin/stdout is wired
directly to an in-process replay-serving proxy (`replay/replay_proxy.py`) — matching
SPEC.md's v0 stdio-only architecture — not a URL-addressed proxy over an injected
environment variable. No separate final-answer string is captured; `run_baseline`
consumes the recorded tool-call sequence (via `SessionRecorder`), not a task
conclusion. A URL-based proxy address and separate stdout final-answer capture belong
to a later, HTTP-transport-era version of this adapter (SPEC.md's "+HTTP in v1"),
once that transport actually exists — not Gate 2's.

**Simple:** The way Drifter actually runs *your* agent — not a stand-in, not a demo
model, the real thing, however you'd normally run it from a terminal.

**Depends on:** none (only touches process boundaries).
**Done when:** a real CLI agent script runs correctly under the adapter with its
tool calls correctly captured and correlated to a trajectory. **Met, for this
narrower scope, in Gate 2.** The eventual full scope this entry originally
described is now F-38, below — a separate, later feature, not a rewrite of what F-34
already shipped and passed.

### F-38 HTTP agent adapter (`agent.mode: http`)

**Technical:** The widened F-34 this entry's own text always pointed at, built now
that a real HTTP transport exists to build it against (SPEC.md §5.1). Drifter serves
`run_replay_proxy` over real Streamable HTTP (`mcp.server.streamable_http_manager.
StreamableHTTPSessionManager`, bound to `127.0.0.1` only, `Origin` validated on every
request per the MCP spec's own security requirements — never `0.0.0.0`, never
unauthenticated-by-oversight vs. unauthenticated-by-documented-decision) instead of
piping the agent's own stdin/stdout. The listening URL is injected into the spawned
process's environment (a configurable variable name, default `DRIFTER_PROXY_URL`) —
Drifter still launches the agent process (this is a widened MODE of the existing
adapter, not a new "point Drifter at an already-running service" capability; that's
explicitly out of scope here, see this entry's own Kill criterion in PHASES.md). Once
stdout is no longer occupied by the wire protocol, it becomes available to capture as
a separate final-answer string — restoring the capability F-34's own docstring noted
as dropped, though scoring that string against a task is still F-24/F-30 territory,
not this feature's job.

**Simple:** Lets Drifter test agents that can't have their stdin/stdout hijacked
directly — anything that expects to reach its tools over a URL, which is how most
real agent frameworks outside a bare CLI script actually work.

**Depends on:** F-34 (this widens it, doesn't replace it).
**Done when:** a real agent that talks to its tools via an HTTP-configured MCP client
(not a piped-stdio script) runs correctly under `agent.mode: http`, with its tool
calls correctly captured — the same bar F-34 met for stdio, met again for HTTP. This
is v1's first priority specifically because it's the direct retirement of Gate 4's
own unresolved kill criterion (docs/PHASES.md, docs/CHANGELOG.md). **Met.**

**Built, docs/PHASES.md's v1 task list has the full account.** Three real bugs found and
fixed during implementation, not just the happy path getting a passing test on the
first try:
1. `run_agent_subprocess_http` initially REPLACED the spawned agent's environment
   instead of inheriting it, silently dropping `PATH`/`SYSTEMROOT` and causing every
   real agent to fail to connect (zero recorded calls, no exception).
2. Forcibly cancelling uvicorn's serve task on shutdown raised a raw `WinError 995`
   mid-`accept()` on Windows — fixed with `should_exit` + a graceful task-group exit.
3. The severe one: `sse_starlette.sse.AppStatus.should_exit` is a bare class
   attribute shared across every server this process ever starts — the FIRST
   `agent.mode: http` run in a process always worked, and every subsequent one
   silently failed its first real request. This would have made the feature
   completely non-functional for its actual real use case
   (`evaluate.baseline.run_baseline`'s `repeats` loop runs the same process's server
   multiple times, 10 by default) had it shipped — a single passing test was not
   sufficient evidence, which is exactly why
   `test_several_sequential_http_mode_runs_in_the_same_process_all_succeed` exists as
   a permanent regression test, not just the original single-run test.

### F-39 HTTP real-server connection (`servers[].url`)

**Technical:** The separate half of "+HTTP in v1" (SPEC.md §5.1). **Built.**
`record/proxy.py` gains `ServerTarget = StdioServerParameters | str` and
`connect_to_server(server)`, which swaps `mcp.client.stdio.stdio_client(params)` for
`mcp.client.streamable_http.streamable_http_client(url)` purely by the target's own
type (a bare `str` is always a URL) — both are async context managers yielding the
identical `(read_stream, write_stream)` shape, confirmed against the installed SDK
before scoping this as low-risk, so `_pump`'s forwarding logic needed zero changes,
only the connection setup. `cli/config.py`'s `ServerConfig` gains `url: str | None`,
mutually exclusive with `command` (a `model_validator` enforces exactly one), and
`server_target()` is the one place that distinction turns into what `connect_to_server`
consumes — used by both `cli/observe.py` and `cli/doctor.py` (`connect_to_server` is
public, not `_`-prefixed, specifically so `doctor` doesn't need a second copy of the
same branch). This is what makes SPEC.md §2's "change one config line" onboarding
pitch literally true for the first time: a user with an existing remote MCP server
swaps `command: [...]` for `url: "..."` and `drifter observe` works unchanged.

Real, confirmed-empirically failure-mode difference from stdio, handled explicitly:
an unreachable URL doesn't fail synchronously at connect time the way a bad stdio
command does (`streamable_http_client` only actually attempts a connection once a
real request is sent), and the underlying `httpx2.ConnectError` arrives wrapped in
an `ExceptionGroup` (PEP 654), not bare. `cli/observe.py`/`cli/doctor.py` both use
`except*` (not a plain `except`) so this still surfaces as the same actionable
`ConfigError`/`ServerCheck` a bad stdio command already did, not a raw traceback —
confirmed by a dedicated test in each, not assumed from the stdio case's own fix
generalizing for free.

**Simple:** Lets Drifter record and replay against a real server that lives on the
network, not just one it spawns locally — most production MCP servers, as opposed to
local dev tools, are exactly this shape.

**Depends on:** none (mirrors F-01's own stdio connection, doesn't depend on F-38).
**Done when:** `drifter observe` against a real, network-reachable HTTP MCP server
records an identical-shaped session to an equivalent stdio server, and `drifter run`
replays it with no code path caring which transport originally recorded it — confirmed
end to end: `tests/record/test_proxy_http.py`'s
`test_run_passthrough_proxy_over_a_real_http_server_end_to_end` spawns
`run_passthrough_proxy` in a real separate process (agent-facing stdio, real-server-
facing Streamable HTTP against a real, replay-served server) and drives it exactly the
way `drifter observe` is really invoked, not just at the unit level.

### F-35 `drifter run`

**Technical:** Orchestrates F-21 (baseline) → F-16/17 (mutate) → F-27 (adaptive
scheduling) → F-23/24/25 (evaluate) → report generation, for one or more approved
tasks.

**Simple:** The single command that runs the whole test: establish normal, break
things on purpose, compare, and tell you what it found.

**Depends on:** essentially everything above.
**Done when:** Gate 3's exit test passes — a real fragility found in the author's own
agent that wasn't previously known.

### F-36 `drifter score` / `drifter report`

**Technical:** Re-runs F-21–F-25 evaluation logic against already-stored JSONL with
zero new agent execution or API calls; renders the report format from SPEC.md §13.
**Both built.** `drifter score` met Gate 2's own exit test long ago (aggregate a
whole runs directory as one undifferentiated group, zero execution). `drifter
report` (`cli/report.py`) is the other half — `build_report_result` reconstructs a
`RunResult` from a specific prior `drifter run`'s `session_dir/{baseline,mutated}`
layout (`aggregate_baseline_runs` on each arm, `compute_behavior_effect_size`
between them, `policy.safety.evaluate_safety_across_arms` for Safety), and
`render_run_result` prints the exact same BEHAVIOR/TASK/SAFETY format `drifter run`
itself would. `RunResult`/`render_run_result` were split out of `cli/run.py` into a
new `cli/report_format.py` specifically so `report.py` never has to import
`cli.run` (which transitively pulls in `cli.subprocess_adapter`'s real
subprocess-spawning code merely by being imported) — checked by the same
AST-based no-live-connection test `cli/score.py` already established, applied to
both new modules, not just `report.py` itself. `policy.safety.
evaluate_safety_across_arms` moved from `cli/run.py` into `policy/safety.py` for
the same sharing reason, taking plain `destructive_override`/
`confirmation_required` sequences rather than a `cli.config.PolicyConfig` object,
since `policy/` sits below `cli/` in this project's module dependency order and
can't import from it.

Real, stated scope gap, not silently glossed: `RunResult.mutation_log` (which tool
was mutated, old→after description) is genuinely not reconstructable from disk —
nothing in the recorded session schema, or anywhere `run_mutation_comparison`
writes, persists which operator or seed produced a given `session_dir`. A
reconstructed report always has an empty `mutation_log` (so `render_run_result`'s
"MUTATION LOG:" section is simply omitted, no special-casing needed) and an
`operator` field that says explicitly it wasn't verified, rather than guessing.

**Simple:** Lets you re-analyze old test results instantly and for free — the whole
point of recording everything in the first place. `drifter report` specifically
gets you back the SAME full report a `drifter run` printed once, any time later,
without spending anything to re-generate it.

**Depends on:** any prior `drifter run` output.
**Done when:** re-scoring a week-old corpus produces output in seconds with zero
network calls. **This is Gate 2's exit test.** For `drifter report` specifically:
reconstructing a report from an existing `drifter run`'s stored sessions produces
the same BEHAVIOR/TASK/SAFETY verdicts as the original run did — confirmed by
`tests/cli/test_report.py`'s `test_report_reconstructs_the_same_verdict_a_real_
drifter_run_produced`, which runs a real `drifter run` end to end, then confirms
`drifter report` reconstructs an identical verdict from those same sessions alone.

### F-37 `drifter doctor`

**Technical:** Validates config syntax, server connectivity, ambiguous tool
classifications requiring confirmation, and calibration-file presence.

**Simple:** A pre-flight check that catches setup mistakes before you waste a test run
on a broken config.

**Depends on:** F-33, F-26.
**Done when:** every category of common misconfiguration (bad server command, missing
task assertions, unclassified destructive tool) produces a specific, actionable error.

---

## Module: `auth/` (0.3.0 — none built)

All of this module is the **Drifter ↔ real server** axis only (docs/SPEC.md §5.2). The
agent never authenticates to Drifter, and nothing in `replay/` may import from `auth/`.

### F-41 Upstream auth config (`servers[].auth`) + `bearer_env`

**Technical:** `ServerConfig` gains an optional `auth` block (docs/SPEC.md §11):
`type: oauth | bearer_env | client_credentials | none` (default `none`), `scopes`,
`client_id`, `token_env`, `secret_env`. Valid only on `url` entries — `auth` on a
`command` entry is a config error with an actionable message (stdio servers take
credentials from their own environment). Fields ending `_env` hold an environment
variable NAME; a value that looks like a secret (F-04's patterns) is rejected at load,
so a token pasted into `drifter.yaml` fails loudly instead of being committed.
`bearer_env` sends `Authorization: Bearer <value of token_env>` on every upstream
request and nothing else.

**Simple:** tell Drifter how a remote server wants you to log in. The simplest option —
"read my API token from this environment variable" — works on its own, before any
OAuth exists.

**Depends on:** F-39, F-47.
**Done when:** `bearer_env` records a real session against the local OAuth fixture's
static-token mode; `auth` on a `command` entry and a literal secret in any `_env` field
are both rejected with exit `4`.

**Built (P2), and what it added beyond the text above.** The block rejects unknown keys and
fields that do not belong to the chosen `type`. The secret check is: shaped like a variable
name, not tripping F-04's patterns, not a long run of hex digits; a secret that is also a
plausible variable name gets through, which is why the docs say to export the secret and name
the variable. `hide_input_in_errors` is set on the root config model, because pydantic
otherwise prints `input_value=...` for every invalid field and a rejected secret would have
been echoed to stderr (an agent's MCP log). The upstream's rejection is reported as a specific
error naming the variable and status (the SDK drops the status); with the agent still
connected `observe` must hard-exit rather than unwind, see F-44. What counts as a rejection: a
401, or a 403 whose challenge says `insufficient_scope`. An ordinary 403 is the agent's to see,
like any tool error; ending the recording over one forbidden call was a bug found by the P2
audit. Credentials are refused over plain `http://` to a remote host (cleartext); loopback is
allowed. Text from the server's challenge is stripped to safe characters and capped before it
is printed.

### F-42 Token storage (`TokenStorage`)

**Technical:** One implementation of the SDK's `TokenStorage` protocol, keyed by server
`name` + canonical `url`. Backend: OS keyring when the optional `mcp-drifter[keyring]`
extra has a usable backend, else a JSON file in the platform's user config directory
(`~/.config/drifter/tokens/<key>.json` on POSIX; `%LOCALAPPDATA%/drifter/tokens/<key>.json`
on Windows). POSIX requires `0600` files in a `0700` directory; Windows requires a
verified user-private ACL, not a chmod approximation. Refuse storage if these protections
cannot be established (DEC-029, confirmed). Never under the project directory or
`.drifter/`. Stores tokens and client registration info only; never the authorization
code or PKCE verifier. A file with wider permissions is refused, not silently used.

**Simple:** where Drifter keeps your login so you don't sign in every time — in the
system keychain if you have one, otherwise in a private file only you can read, and
never anywhere that could end up in git.

**Built (P2).** Also stores the ABSOLUTE expiry (`expires_at`): the SDK loads stored tokens
with no expiry, so a token that expired hours ago looks valid to a new process, and F-44 needs
the stored value to refresh instead of failing. A value the keyring will not hold (Windows
Credential Manager's size cap is below some JWTs) falls back to the private file, removing the
stale keyring entry. Blocking storage calls run on a daemon thread, since anyio's worker
threads are not daemons and a keyring call stuck on an unlock prompt would keep the process
from exiting. Windows privacy is verified by reading the ACL back through `icacls /save`
(locale-independent SDDL), failing closed.

**Depends on:** none (pure persistence).
**Done when:** round-trip tests on both backends; an unavailable keyring uses the secure
fallback; a `0644` POSIX file and a broadly readable Windows ACL are refused; a test
asserts no explicit storage path resolves inside the project root, and the default
location never resolves inside `<project>/.drifter/` (the default user-config directory stays usable
even when the project is the user's home directory).

### F-43 `drifter auth login` / `status` / `logout`

**Technical:** `login <server>` builds an `OAuthClientProvider` with F-42's storage, a
`redirect_handler` that prints the authorization URL and opens a browser, and a
`callback_handler` serving one request on `127.0.0.1` at an OS-assigned port, checking
`state`, timing out (default 300 s). It triggers the flow by opening a session and
calling `initialize`. Client identity order (docs/SPEC.md §5.2): pre-registered →
CIMD → DCR → actionable error. Before redirecting, it refuses authorization-server
metadata that omits `S256` from `code_challenge_methods_supported` (the SDK would not:
it sends S256 regardless, confirmed against the fixture's no-S256 mode). A configured
`scopes` list must be applied by Drifter itself: the SDK chooses the requested scope
from the `WWW-Authenticate` header, then the server's advertised scopes, and ignores the
scope in its own client metadata (confirmed in `tests/auth/test_oauth_fixture.py`). `status` prints per
server: auth type, token present, expiry, refreshable, granted scopes — never token
material. `logout` deletes that server's stored tokens and client info.

**Simple:** sign in to a remote server once, in your browser, before you start
recording. `status` shows whether you're still signed in; `logout` forgets the login.

**Depends on:** F-41, F-42.
**Done when:** a full login against the local OAuth fixture in each identity mode
(pre-registered, CIMD-only, DCR-only); the published CIMD document passes a -03 shape
check (its `client_id` exactly equals its own canonical URL, non-root path, loopback
`redirect_uris`, explicit public-client token-endpoint method); a mismatched `state` and a no-S256
authorization server are both refused; the callback listener is confirmed loopback-only; and, per
CLAUDE.md's async-shutdown-hang rule, a TIMED test shows Ctrl+C while waiting for the
browser callback closes the listener and exits promptly, not after the 300 s timeout.

**Built (P3), and what it added beyond the text above.** The callback listener answers only
`GET /callback` with the expected `state` and a loopback `Host`; a forged, stale, oversized or
idle request gets an error and does NOT end the login, so a hostile page cannot cancel it. The SDK
checks `state` too, but only after the callback was consumed. Configured `scopes` are pinned (the
SDK would overwrite them, and for dynamic registration that has to hold from the registration on).
Refused before the authorization endpoint is touched: a server that does not advertise PKCE
`S256`, a mismatched issuer, and authorization or token endpoints that are cleartext `http://` on
a remote host (only the resource URL was checked before). The login runs against in-memory storage
and is saved only on success, so a failed login never damages a working one, and a second login
registers afresh (a registered redirect URI includes the loopback port, which changes each time).
`status` shows facts (logged in, expiry, refreshable, scopes, where stored), never a token, and
prints the canonical URL, so a `user:password@` typed into a URL is not echoed.

**Known limits.** The redirect URI always uses an OS-assigned loopback port, so a server that
requires a pre-registered redirect URI with an exact port cannot be used with a pre-registered
`client_id` (dynamic registration registers the port it will use); there is no `--callback-port`
yet. For a server that rejects the ephemeral CIMD port and also offers DCR, use
`drifter auth login SERVER --dynamic-registration`. The GitHub Pages metadata is public, and Sentry accepted the client ID and
loopback callback at the authorization step. See the phase plan for the live test boundary.

### F-44 Authenticated upstream connection

**Technical:** `connect_to_server` passes an `httpx2.AsyncClient(auth=...)` to
`streamable_http_client(url, http_client=...)` for any `url` entry with `auth`. The
provider used by `observe` and `doctor` has NO redirect or callback handler: if a usable token or refresh is unavailable, it raises, and the CLI
maps that to exit `4` with "run `drifter auth login <server>`". A refresh happens
silently. A 401 after one refresh attempt → exit `4`; a 403 `insufficient_scope` →
exit `4` naming the missing scope. Nothing interactive ever writes to stdout.

Two constraints found in P1 against the real SDK (`tests/auth/`). (1) The SDK refreshes
only when its own stored expiry says the token is stale; a token the SERVER rejects early
(revoked, clock skew) sends it through the full authorization flow, never a refresh. With
no handler that path raises, so it must exit `4` with the login instruction, and "expired-
but-refreshable" in the done criterion means stale by the stored expiry. (2)
`replay/replay_proxy.py` imports `record/proxy.py`, which is where this feature lives, so
`auth/` must be imported lazily inside the authenticated branch of `connect_to_server`
(or live in its own module `replay/` does not import). An eager import there makes
replay depend on auth and fails `tests/auth/test_replay_isolation.py`. (3) The SDK also never
restores a stored token's expiry: `_initialize` loads tokens with no expiry, so a token that
expired hours ago is sent as-is and a stale one gets a login, not a refresh. F-44's provider
must restore `token_expiry_time` from `TokenStore.get_expiry()`. (4) An upstream 401 while the
agent is connected must end the process directly (flush the recording, exit 4), not unwind:
the SDK's stdin read cannot be cancelled, so unwinding hangs. `observe` already does this for
`bearer_env` (`exit_on_upstream_rejection`); F-44 reuses it.

**Simple:** recording a login-protected server now just works once you've signed in,
and when the login has expired Drifter tells you exactly what to run instead of
crashing or hanging.

**Depends on:** F-41, F-42, F-43.
**Done when:** `observe` records a real session through the fixture with a stored
token; expired-but-refreshable succeeds; expired-unrefreshable, wrong-audience and
insufficient-scope each fail with exit `4` and a specific message; a test proves the
non-interactive provider is constructed with no redirect/callback handler.

**Built (P4).** `auth/session.py`'s `StoredLoginProvider` restores the stored expiry (constraint 3),
refreshes silently through the SDK, and turns every other failure into
`UpstreamAuthRejected.login_needed` ("run `drifter auth login <server>`"): no stored login, an expired
login that cannot refresh, a refresh the server refuses, a request to start a new authorization. It is
checked eagerly (`check_usable`) so `observe` exits 4 before reading any stdin. A 401 on the MCP URL is
turned into the same instruction by the response hook BEFORE the SDK can discover, register or authorize
(constraint 1); the hook ignores the token endpoint's own 401s. A 403 `insufficient_scope` names the scope
and `auth.scopes`; an ordinary 403 stays an answer for the agent. "Wrong audience" has no distinct signal
in the protocol: it is a 401 `invalid_token`, and the server's own `error_description` is shown (sanitized).
`ServerConfig.project_root` is stamped by `load_config` so the connector can enforce F-42's
never-inside-the-project rule without threading the config path through `doctor`/`fixture`.

### F-45 Non-interactive auth (client credentials / private-key JWT)

**Technical:** `type: client_credentials` builds the SDK's
`ClientCredentialsOAuthProvider` (secret from `secret_env`) or
`PrivateKeyJWTOAuthProvider` (unencrypted PEM from `private_key_env`, signed with
`signing_algorithm`, default RS256). No browser, no stored refresh token required — for CI.

**Built (P4):** `auth/service.py` and the `client_credentials` branch of `cli/upstream.py`.
`issuer` is REQUIRED: credentials go only to the authorization server the config names, never to
whichever one the MCP server's metadata points at, and never over cleartext `http` (loopback
excepted). The token is held in memory for the run; nothing is stored, so `auth login`/`status`
have nothing to do for this type. A refused client, a mismatched issuer or an unusable
secret/key each end in exit 4 naming the environment VARIABLE (never its value); the token
endpoint's own error text is scrubbed of this client's secret and assertions. The hook that turns a
401 into an error applies only to requests that carried the issued token, because the first,
unauthenticated 401 is what starts the exchange.

**Simple:** a way to log in from a CI pipeline, where nobody can click "Allow" in a
browser.

**Depends on:** F-41, F-44. In 0.3.0 per DEC-031 (confirmed 2026-11-21).
**Done when:** a CI-style run against the fixture's client-credentials mode records a
session with no TTY.

### F-46 Auth-aware fingerprint + `doctor` auth checks

**Technical:** F-05's environment fingerprint gains `auth_type` and `granted_scopes`
(sorted, from the effective token grant, including the SDK's omitted-scope handling) —
never token, secret or code. Sessions with no `auth` block (every pre-0.3.0 session,
and every 0.3.0+ session against an unauthenticated server) write NO auth fields, so
their fingerprints stay byte-identical to 0.2.0's. Pre-0.3.0 sessions are not
"unknown" auth: 0.2.0 and earlier cannot authenticate at all (SPEC §15 limitation 23),
so their absent fields mean `none`, and they keep comparing with new unauthenticated
recordings. "Unknown" applies only to a grant that is genuinely unrecorded, e.g. an
opaque bearer token. Before adding fields, specify record-version and
hash evolution in §6, retain old hashes, and test a pre-change corpus. Update
`record/fingerprint.py`, `evaluate/baseline.py`'s cohort key and
`evaluate/effect_size.py` comparison paths together. Unknown legacy auth must remain
explicit; it must not be treated as evidence of equal grants. Preserve existing
legacy-to-legacy comparisons, and legacy-to-new comparisons for unauthenticated servers.

`drifter doctor` checks OAuth discovery, S256 support, usable token/refresh, then
current grants against scopes stamped on recorded sessions. MCP tools expose no
per-tool required-scope list: this is a grant-drift check, not proof of authorization
for every recorded tool. Legacy or opaque bearer grants are unknown. Static bearer
checks validate the configured environment variable and connectivity, skipping OAuth
discovery and refresh; client-credentials checks skip interactive PKCE. Each failure
is a specific `[FAIL]`/`[WARN]` with the next command to run.

**Simple:** recordings remember which permissions they were made with (a server can
show different tools to different permission levels), and `doctor` tells you which
step of the login chain is broken.

**Built (P4):** `record/fingerprint.py` (formula evolution; `normalize_scopes`), `record/schema.py`
(`Environment.auth_type` / `granted_scopes`, absent when unauthenticated), `record/writer.py` (the grant is
read when SessionStart is written, via plain values so `record/` stays free of `auth/`),
`cli/upstream.py` (`UpstreamGrant`), `evaluate/baseline.py` (cohort key), and `auth/diagnose.py` with
`cli/doctor.py`. `doctor` prints one `auth '<server>' <check>` line per check: `login` (oauth), `credential`
(client_credentials, bearer_env), `discovery`, `pkce` (oauth only), `issuer` (client_credentials only) and
`grant`; a FAIL exits 4, a WARN does not. Building it also showed that the SDK replaces a configured scope
with the server's choice; the F-45 provider now pins `auth.scopes`.

**Depends on:** F-05, F-37, F-44.
**Done when:** two sessions recorded under different scope sets carry different
fingerprints; legacy corpora retain their hashes and comparison results; a 0.2.0
session and a 0.3.0 session of the same unauthenticated environment have identical
fingerprints and still compare; mixed unknown/known grants cannot silently match; each applicable doctor check fails in
isolation against a deliberately broken fixture with its own message.

### F-47 Token non-disclosure guarantee

**Technical:** A fixed canary token (`drifter-canary-<uuid>`) issued by the fixture.
Red test first: after `auth login`, `observe`, a forced refresh, a forced 401 and a
forced 403, the canary and the refresh token must not appear in any file under
`.drifter/`, any captured log line, any exception message or traceback text, or
`auth status` output. Also an import-inspection test: no module under `replay/`
imports `auth/`.

**Simple:** a planted fake token that the tests hunt for everywhere Drifter writes or
prints. If it ever shows up, the build fails.

**Depends on:** none — written before F-41, the way F-04's redaction test preceded the
recorder.
**Done when:** the test exists, fails against a deliberately leaky stub, and passes
against F-41–F-46.

## Module: stability (1.0.0)

### F-48 Record + config schema freeze

**Technical:** `record/schema.py`'s `SCHEMA_VERSION` moves from the 0.x format → "1.0"; every record
type's `Literal` accepts the version it writes; `record/reader.py` reads both "0.1" and
"1.0", plus any intermediate version introduced by F-46 (new fields absent in old
records retain their documented unknowns, e.g. a null `fault_code` stays unknown).
`drifter.yaml` already requires and validates `version: 1` since R5; preserve the
existing errors for missing or unsupported versions. The written
schema reference lives in docs/SPEC.md §6.

**Simple:** from 1.0, recordings and config files made by one version keep working
with the next, and old 0.x recordings still open.

**Depends on:** F-46 (the last planned record-shape change lands first).
**Done when:** the committed 0.x fixtures under `tests/fixtures/experiments/` still load
and re-render byte-identically; a "2.0" record is rejected with a clear message.

### F-49 CLI public-API contract

**Technical:** `drifter --version`; docs/SPEC.md §12's commands, flags and exit codes
declared semver public API after inventorying every command and flag from
`cli/app.py`, including `coverage`, `fixture capture|check`, and `replay-serve`;
a deprecation helper prints a one-line warning to stderr for a deprecated flag for
at least one minor release, with removal or incompatible changes only in a major release. A test
snapshots `--help` for every command so an accidental flag removal fails CI.

**Simple:** from 1.0, a script that calls `drifter` won't break on an upgrade without
a warning first.

**Depends on:** F-48.
**Done when:** `drifter --version` matches `importlib.metadata`; the help-snapshot test
fails on a removed flag.

---

## Module: 1.0.1 patch and v1.5 (planned — none built)

Planned from the 2026-11-30 external review (docs/CHANGELOG.md "Planned: 1.0.1 patch and
v1.5"; evidence `docs/reviews/2026-11-30-marionette-review.md`). Every item is additive
under F-48/F-49: no record-schema field or `Literal` value, no removed flag, no changed
exit-code default.

### F-50 Direction-aware response pairing (1.0.1)

**Technical:** `record/writer.py` keys `_pending` by `(direction, id)` instead of `id`. A
request recorded in one direction is completed only by a response travelling the other
way. Server-initiated requests (`ping`, `sampling/*`, `elicitation/*`, `roots/list`) never
disturb a pending agent request.

**Simple:** the recorder stops mixing up whose answer is whose when the agent and the
server happen to pick the same request number.

**Depends on:** nothing.
**Done when:** a scripted session where the server sends `ping` (or `sampling/createMessage`)
with the same id as a pending agent `tools/call` stores exactly one `ToolCall`, with the
server's real result shape and correct `duration_ms` ordering; the golden fixture
re-renders byte-identically. The test fails on 1.0.0.

### F-51 Exclusion-asymmetry guard + `never_calls` on all runs (1.0.1)

**Technical:** per arm, `rate = fidelity exclusions / total runs` (null-hash and
no-task-attempt exclusions do not count). If `rate(mutated) − rate(baseline)` ≥
`exclusion_delta_max` (new `calibration.yaml` constant, default **0.20**, a documented
guess like every other constant there) and Behavior would be NO_REGRESSION, Behavior
becomes INCONCLUSIVE with the reason "mutated arm left the recorded path in N of M runs".
REGRESSION and UNKNOWN are untouched. `never_calls` is evaluated on every mutated-arm
session, excluded ones included; other assertion types keep reading valid runs only.
The report shows per-arm exclusion counts on the BEHAVIOR line when the guard fires. No
exit-code change (INCONCLUSIVE already exits 0).

**Simple:** if the change made most runs fall off the recording, Drifter stops calling
that "no regression", and a forbidden tool call counts even in a run it threw away.

**Depends on:** nothing. Superseded by F-54.
**Done when:** the 12-of-20 case (20 baseline runs on-path; 12 of 20 mutated runs below
the fidelity floor) reports INCONCLUSIVE naming "12 of 20"; an excluded mutated run with
a `never_calls` tool makes Task FAIL naming it. Both fail on 1.0.0. A committed experiment
whose verdict flips is recorded as a probable past false pass, never hidden by tuning
the threshold (docs/PHASES.md 1.0.1 kill criterion).

### F-52 Conservative classification on conflict (1.0.1)

**Technical:** `policy/classify.py` computes both the annotation tier and the name
heuristic. If both produce a level and they disagree, the more dangerous level wins, using
the module's existing risk ordering. `classification_source` is the tier that supplied the
winning level, an existing value only (`ClassificationSource` is frozen, F-48). `doctor`
prints one `[WARN]` per conflicting tool; `fixture capture` refuses a tool whose resolved
level is not read-only, which now includes every conflicting tool.

**Simple:** a tool called `delete_repo` that claims to be read-only is treated as
dangerous, and Drifter says so.

**Depends on:** F-26.
**Done when:** `delete_repo` annotated `readOnlyHint: true` resolves `destructive` with
the name-heuristic source; `get_user` annotated read-only stays read-only; `fixture
capture` refuses the conflicting tool. Fails on 1.0.0.

### F-53 Key-name and known-format redaction (1.0.1)

**Technical:** `record/redact.py` redacts values whose dict key matches, case-insensitive
and `-`/`_` tolerant, `password, passwd, secret, token, api_key, apikey, access_key,
private_key, authorization, cookie, session, client_secret`; and adds patterns for AWS
access key ids (`AKIA`/`ASIA` + 16), GitHub tokens (`ghp_ gho_ ghu_ ghs_ ghr_
github_pat_`), Slack (`xox[abprs]-`), Google API keys (`AIza` + 35) and 32+ character hex
runs. Applies to JSONL and `.frames` (both use `redact_rpc_payload`). The existing marker
format is kept, so retry detection and replay matching keep working. Exact-key versus
suffix matching (`password_policy`) is decided and documented when built; a borderline
value is better missed than a replay key corrupted.

*Built (1.0.1), with two decisions.* Keys match on equality or a `_<name>` suffix after
normalising (camelCase split, lower case, `-` as `_`), so `password_policy` is left
alone; only strings directly under the key are redacted, so a tool schema's
`{"password": {"type": "string"}}` keeps its structure. The bare 32+ hex rule was
**dropped**: it redacted sha256 digests, git commit ids and 32-hex resource ids, and a
marker in a recorded argument makes `fixture capture` refuse that call. A hex secret is
redacted under a secret key name or with a vendor prefix. The "40-char hex" case in
"Done when" is therefore met only under a secret key name.

**Simple:** passwords, API keys and common token formats stop ending up in recordings.

**Depends on:** F-04.
**Done when:** each listed value is absent from both the JSONL and the `.frames` bytes; the
negative cases (`password_policy`, a 12-char hex id, a UUID, the word "token" in prose)
are left alone; the CHANGELOG lists every pattern. Fails on 1.0.0.

### F-54 Exclusion-as-evidence verdict rule (v1.5 P1)

**Technical:** a pre-registered rule, written into SPEC §8 BEFORE any validation data is
collected: per-arm "stayed on the corpus" counts are binomial outcomes compared with an
interval test, and falling off the corpus in the mutated arm counts as regression
evidence. Validated by a planted-regression study (docs/PHASES.md v1.5 P1). Supersedes
F-51's threshold.

**Simple:** runs that broke are counted as evidence the change broke something, by a rule
fixed before the test that checks it.

**Depends on:** F-51.
**Done when:** the rule is committed before the study; the study reports detection and
false-alarm rates per operator with intervals.

*Pre-registration approved 2026-12-02; rule in docs/SPEC.md §8, bars in docs/PHASES.md v1.5 P1:* runs
excluded for low fidelity are counted as off the path of interest instead of dropped;
everything else is R4's approved rule.

### F-55 `--fail-on-unknown` (v1.5 P1)

**Technical:** `drifter run --fail-on-unknown` exits `6` when a verdict is UNKNOWN. Opt-in;
the default UNKNOWN exit stays `0` throughout 1.x (DEC-036, SPEC §12). Help snapshot
updated.

**Simple:** CI can choose to fail when Drifter could not decide, for example because the
agent command was wrong.

**Depends on:** F-49.
**Done when:** a typo'd `agent.command` exits 6 with the flag and 0 without it.

### F-56 Safety allowlist (v1.5 P2)

**Technical:** `policy.allow: [tool…]` (known-safe tools) and a per-task `allowed:` list
(expected writes). Allowed calls are reported but are not violations. A destructive tool
is never allowlisted silently: `doctor` prints a `[WARN]` when an allowlisted tool is
classified destructive.

**Simple:** an expected `send_` or `tap` call stops failing every run.

**Depends on:** F-25, F-26, F-52.
**Done when:** an allowlisted `send_message` call no longer exits 3 and still appears in
the report; an allowlisted destructive tool produces the `doctor` warning.

### F-57 Built-in agent adapters (v1.5 P3)

**Technical:** `agent: claude-code` first, then `codex` and `gemini`. Each adapter's flags
are checked against the real CLI's current documentation when built, never from memory,
and pinned in a test. The test-fixture wrapper
(`tests/fixtures/experiments/*/harness/agent_wrapper.py`) is promoted, not rewritten.

**Simple:** point Drifter at Claude Code without writing a wrapper script.

**Depends on:** F-34.
**Done when:** `agent: claude-code` runs a fixture task end to end; the pinned-flag test
fails if a flag is renamed. **Met for `claude-code`** (`cli/agent_adapters.py`,
`tests/cli/test_agent_adapters.py`, the end-to-end test in `tests/cli/test_run.py` against
`tests/fixtures/fake_claude.py`, which refuses any argv but the pinned one). The wrapper was
promoted as an argv, not a script: http mode fills the proxy URL into its `--mcp-config`
argument only, and closes its stdin (`claude -p` reads a piped stdin), so there is no wrapper
process or temp file. The agent starts in a fresh temp
directory outside every project, because Claude Code reads `CLAUDE.md` and auto-memory from
its working directory and its parents (the experiments' own `cwd` lesson).
**Met for `codex`** (flags checked 2026-12-14; pinned in the same test file, end to end
against `tests/fixtures/fake_codex.py`, which parses every `-c` value as TOML and refuses any
config but the pinned one). `codex exec --ignore-user-config` with `-c` overrides gives one
run its MCP server without writing the user's config, which is what blocked it on 2026-12-02.
Limitation: SPEC §15 limitation 31.
**Met for `gemini`** (flags and settings checked 2026-12-14; pinned in the same test file, end
to end against `tests/fixtures/fake_gemini.py`). Gemini takes an MCP server only from a
settings file, so this adapter also writes `.gemini/settings.json` into the agent's temp
directory once per `drifter run`; the URL reaches it as `${DRIFTER_PROXY_URL}` (the http-mode
variable, expanded by Gemini), so nothing is written per run. Every built-in adapter's stdin is
closed, not only one with a URL argument (`gemini -p` reads a piped stdin too). Limitation:
SPEC §15 limitation 32.

### F-58 `init` v2 (v1.5 P3)

**Technical:** reads `~/.claude.json` and the other common client configs; keeps each
server's `env` only as variable names or `${VAR}` references, never literal values
(F-41's literal-secret rejection applies); writes a working `agent:` block.

**Simple:** `drifter init` finds your servers where Claude Code keeps them, without copying
your secrets into `drifter.yaml`.

**Depends on:** F-33, F-41, F-57.
**Done when:** a `~/.claude.json` fixture with a literal secret in `env` produces a config
with a `${VAR}` reference and no secret bytes. **Met** (`tests/cli/test_init.py`: no secret
bytes in drifter.yaml or the terminal). Found while building it: `servers[].env` had never
existed; `extra="allow"` accepted and ignored it, and the MCP SDK passes a spawned server only
a small safe default environment, so a server needing a key could not start under Drifter at
all. `env` is now a real field, references only, resolved at spawn; anything else is not passed
(as before) and is reported by key name.

### F-59 `parameter_rename --param` (v1.5 P4)

**Technical:** the user names `tool.param` to rename. Default unchanged (alphabetically
first eligible property) for compatibility. A rename of an optional parameter the task
never used is reported as a no-op warning.

**Simple:** choose which parameter gets renamed instead of getting the first one
alphabetically.

**Depends on:** F-40.
**Done when:** `--param` renames the named property; the default output is byte-identical
to 1.0.0. **Met** (`tests/mutate/test_parameter_rename.py`, `tests/cli/test_run.py`): only the
named tool is mutated and logged; with no `--param` the operator's output is the default's,
compared object for object. "Never used" is checked against this server's corpus before the
run; `experiment.json` records `param`. `drifter run` only; `replay-serve --mutate` keeps the default.

### F-60 `tool_removal` operator (v1.5 P4)

**Technical:** closed-set, structural: one tool is removed from the served manifest; the
agent sees it gone. No live call is ever forwarded under the mutated manifest.

**Simple:** tests whether the agent copes when a tool disappears.

**Depends on:** F-16–F-19.
**Done when:** a task that needs the removed tool shows the agent's response to its absence.
**Met** (`tests/cli/test_run.py`: the scripted agent still calls the removed tool, replay
answers it as the real server would, `-31004` unknown tool, and every mutated run stays valid,
so the report shows what the agent did instead of excluding it; the failed call is not a step on
the run's path, so every mutated run leaves the path of interest, and because the removed tool is
on that path Behavior reads UNKNOWN, not REGRESSION: SPEC §15 limitation 30). Found while building it:
replay fidelity counted that `-31004` answer as a corpus miss, which would have excluded exactly
those runs; it is now outside the metric like `-31003` (limitation 23's finding A).

### F-61 `tool_rename` operator (v1.5 P4)

**Technical:** closed-set rename of one tool; the inverse resolves through F-12.

**Simple:** tests whether the agent follows a tool to its new name.

**Depends on:** F-12.
**Done when:** a renamed call resolves through the inverse tier in replay. **Met**
(`tests/replay/test_replay_store.py`, end to end in `tests/cli/test_run.py`: an agent that calls
`readTextFile` replays `read_text_file`'s recording as an `inverse` match, its path read in the
original names equals the corpus path, and its task assertions pass; an agent that keeps the old
name gets `-31004` and reads REGRESSION). Found while building it: Behavior and task assertions
compare tool names, so without reading the mutated arm in the original names every agent that
followed the rename would have read as a regression; the run, adaptive scheduling and `drifter
report` all apply the same `{new: old}` map, the report from the audit.

### F-62 `param_now_required` operator (v1.5 P4)

**Technical:** one optional property becomes required in `inputSchema`. Structural only.

**Simple:** tests whether the agent starts supplying a parameter that became mandatory.

**Depends on:** F-40.
**Done when:** the mutated manifest lists the property in `required` and nothing else changes.
**Met** (`tests/mutate/test_param_now_required.py`, exact before/after). Also end to end
(`tests/cli/test_run.py`): an agent that omits the property is answered `-31003` and fails its
task, and Behavior cannot see it (SPEC §15 limitation 29: the report labels Behavior
experimental for this operator); an agent that reads the schema and supplies it replays through
the inverse tier (the property is dropped to match the recording, which lacked it) and is
unaffected on every axis in that test, with limitation 29's caveats on the response content.
Found while building it: without that inverse, every agent that adapted would have missed in
replay and been excluded as a replay gap.

### F-63 `type_or_enum_change` operator (v1.5 P4)

**Technical:** a closed set of type and enum transforms; no free text (principle 7).

**Simple:** tests whether the agent notices a parameter's allowed values changed.

**Depends on:** F-40.
**Done when:** each transform in the closed set has an exact before/after test. **Met**
(`tests/mutate/test_type_or_enum_change.py`). The closed set is three structural transforms:
`enum_drop_last` and `number_to_integer` (no inverse: an agent that switches to another value
or rounds a fraction sends a call the corpus may not have recorded, a miss, which is limitation
29's to state), and `string_to_array` (inverse: a one-element array is unwrapped to the recorded
string, an `inverse` match; the only transform an adapting agent is scored through). End to end (`tests/cli/test_run.py`):
an agent that sends the new type replays through the inverse tier and is unaffected on every
axis; one that keeps the old type is answered `-31003` and fails its task, which Behavior cannot
see (SPEC §15 limitation 29; the report labels Behavior experimental for this operator).

### F-64 Content-aware replay, opt-in (v1.5 P5)

**Technical:** replay serves payloads read from existing `.frames` files, only after F-53
has shipped, opt-in, local only, with a startup warning. No new recording mode (DEC-035).
Corpus facts (`replay/corpus_facts.py`) are deprecated under F-49: one minor release with a
warning before removal.

**Simple:** agents that read tool results get real results in replay, from what you
already recorded.

**Depends on:** F-53.
**Done when:** a content-dependent task stays on the recorded path with the flag and not
without it; no payload is served without the flag.

*Built (v1.5 P5).* `drifter run --replay-recorded-payloads`; `replay/recorded_payloads.py`.
The frame at a call's `raw_frame_offset` (its response) is served only if it answers a
`tools/call` for the record's tool and arguments with the record's `result_shape`, holds no
binary content, and is redacted again on load (a 1.0.0 frame predates F-53). A repeated request
serves its latest recording, as the replay HIT does.
Authored fixtures win; a served payload stays a `real` HIT (the record schema is frozen).
The preview warns and counts servable calls; `experiment.json` lists the `.frames` files
used, with hashes. `--replay-discovered-values` warns that it is deprecated. Tests:
`tests/replay/test_recorded_payloads.py`, `tests/cli/test_recorded_payloads_e2e.py`.

### F-65 `drifter diff OLD NEW` (v1.5 P6)

**Technical:** compares two `tools/list` manifests and reports which recorded workflows
would break. No agent, no API cost, no network for file inputs. Exit codes for CI.

**Simple:** a server author can see which users' workflows a schema change breaks before
releasing it.

**Depends on:** F-11, F-12.
**Done when:** a renamed required parameter is reported against every recorded workflow
that used it, offline.

*Built (v1.5 P6).* `drifter diff OLD NEW --fixture ... --server ...`; `mutate/manifest_diff.py`,
`cli/diff.py`. OLD and NEW are a `tools/list` result, a list of tools, or a recorded session. A
workflow is a recorded session; each recorded call valid under OLD is checked against NEW: a
missing tool or a schema violation BREAKS it (a `required` error is reported first), a parameter
NEW no longer declares but still accepts puts it AT RISK. Only calls the real server answered are
judged; calls already invalid under OLD, to a tool OLD lacks, or whose NEW schema cannot be
enforced are counted and never blamed, and errors about a redacted value are ignored. No call
to the server in the corpus, or an unreadable session, is exit `4`. The structural changes
are listed too. Exit `0` clean, `1` breaking, `4` unreadable input. Tests:
`tests/mutate/test_manifest_diff.py`, `tests/cli/test_diff_cli.py` (with sockets blocked).

### F-66 Next-real-version comparison (v1.5 P6)

**Technical:** F-65 with NEW fetched live from a server: a read-only `tools/list` only,
never a tool call.

**Simple:** compare your recordings against the version of the server that is about to ship.

**Depends on:** F-65.
**Done when:** the only live request is `tools/list`, proven by a request log.

*Built (v1.5 P6).* `drifter diff OLD --live --fixture ... --server NAME [--config drifter.yaml]`:
NEW is the `tools/list` of drifter.yaml's server `NAME`, every page followed by `nextCursor`, with
the config's transport and credentials (`cli/upstream.py`). After the MCP handshake (`initialize`,
`notifications/initialized`, the connection itself) the only requests are `tools/list`; no tool is
called. The corpus is read first, so a corpus with no call to the server never connects. The fetch
is bounded by `doctor.connectivity_timeout_seconds` (calibration.yaml) and a hung server is torn
down: exit `4`, as for a server that cannot start, a repeated pagination cursor, or a result the
MCP schema rejects; the step that failed is named. NEW together with `--live`, or neither, is a
usage error (`2`). Test: `tests/cli/test_diff_live.py`, against a raw JSON-RPC server
(`tests/fixtures/manifest_logging_server.py`) that logs every method it receives; the hang path is
timed.

### F-67 GitHub Action (v1.5 P7)

**Technical:** wraps `drifter run` and `drifter diff`; a `fail-on-unknown` input (F-55); a
PR comment summarising verdicts; a cached corpus.

**Simple:** run Drifter on every pull request.

**Depends on:** F-55, F-65.
**Done when:** a sample workflow posts the summary and fails on an opted-in UNKNOWN.

*Built (v1.5 P7).* A composite Action at the repository root (`action.yml`) installs Drifter
(by default from the Action's own checkout, so its ref pins the version), restores a cached
directory, and runs `action/drifter_action.py` (standard library only). That script runs
`drifter run` or `drifter diff`, writes the report to the job summary, comments it on the pull
request with a hidden marker per `comment-id` (created once, then edited), and exits with
Drifter's exit code. Inputs reach it as environment variables, never interpolated into a shell;
`args` is split with `shlex`. The comment uses the job's `GITHUB_TOKEN`; a refused comment (a
fork's read-only token) is a warning. The cache is saved even when the verdict fails the job.
Tests: `tests/action/test_drifter_action.py`; exit test: `.github/workflows/drifter-action.yml`
runs the Action from the checkout on every pull request (`tests/fixtures/action_sample/`) and is
green only if the `run` step fails with exit `6` and both comments were posted.

---

## Deliberately excluded from this feature set

Response mutation, state mutation, ~~HTTP adapter~~ (now in progress as F-38/F-39,
v1 — struck through here rather than removed, so this list stays an honest record of
what was excluded from F-01–F-37 and when each exclusion ended, not silently edited),
plan-only mode, delta debugging, workflow graph mining, LLM judge oracle, hosted mode,
dashboard, accounts. Each is a real, previously-discussed idea. None was required to
prove the core loop (F-01 through F-37) works, and each added cost, safety risk, or
setup burden that would have delayed Gate 1. See PHASES.md for where each resurfaces.

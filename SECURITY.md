# Security Policy

## Reporting a vulnerability

Please report security vulnerabilities privately, not in a public issue.

Use [GitHub Security Advisories](https://github.com/Tunasmelt/Drifter-MCP/security/advisories/new)
for this repository. Include what you found, how to reproduce it, and its impact. We'll
acknowledge receipt and follow up with next steps.

## Supported versions

Security fixes go to the latest published release on
[PyPI](https://pypi.org/project/mcp-drifter/). For the 1.x line, upgrade to
the latest 1.x release to receive security updates. Drifter maintains one
release line at a time.

## Threat model

Drifter is a single-user, local CLI tool: no accounts, no hosted server, no telemetry.
Everything it does runs as the invoking user's own process, with the invoking user's own
filesystem and network access. The relevant boundaries are:

- **Data written to disk.** Every `drifter observe` session writes two files, and
  neither is optional:
  - `.drifter/runs/*.jsonl`: every tool's name, description and input schema; for each
    call, the argument values your agent sent (file paths, IDs, queries) and the
    *shape* of the result (its keys and array lengths, not its values); plus timing,
    error flags, and agent and server versions.
  - `.drifter/raw/*.frames`: a full copy of every message on the wire, **including the
    complete contents of every tool result**.

  Pattern-based redaction covers argument values, persisted tool descriptions,
  annotation values, schema values, and raw payload values. Ordinary values such
  as a customer name in a tool result or a path in an argument remain visible.
  Treat `.drifter/raw/` as holding everything your tools returned, and don't share it.
  `drifter run --replay-recorded-payloads` (opt-in, off by default) reads these payloads
  back and serves them to the agent under test, locally. It redacts each payload again on
  load and warns before running; it never sends them anywhere else.
  **Fixed in 1.0.1 (F-53):** in 1.0.0, redaction did not look at key names, so a value
  under `password`, `api_key` or `client_secret` was written as-is, and AWS access key ids,
  GitHub and Slack tokens and Google API keys were not recognized. 1.0.1 redacts both.
  Recordings made by 1.0.0 are not rewritten: re-record, or treat them as unredacted. Still
  not caught: an unprefixed secret (for example a bare hex key) that is not under a secret
  key name and does not look random enough for the entropy rule. A key-named value is
  replaced by a hash marker, so a weak password's marker can be confirmed by guessing;
  it is never written in clear.
  The README's "Sharing a recording" section says what is
  safe to send. Drifter's own repository ignores `.drifter/`, but `drifter init` does
  not add it to yours: add `.drifter/` to your project's `.gitignore` before recording.
- **Tool classification, fixed in 1.0.1 (F-52).** In 1.0.0 an MCP annotation outranked a
  tool's name, so a tool named `delete_repo` that declared `readOnlyHint: true` was
  classified read-only, and `fixture capture` would call it live. Annotations are untrusted
  hints (docs/SPEC.md §10): from 1.0.1, when the two disagree, the more dangerous reading
  wins and `doctor` warns. On 1.0.0, list such tools in `policy.destructive`.
- **Live fixture maintenance.** `fixture capture` and `fixture check` honor
  `policy.destructive`. The override takes precedence over server annotations and
  `--allow-tool`.
- **The loopback HTTP listener** (`agent.mode: http`, used when your agent is driven by
  a client — like the Claude Code CLI — that speaks MCP over its own subprocess rather
  than yours). Binds to `127.0.0.1` only, with no config option to widen that. Validates
  the `Origin` header on every request per the MCP Streamable HTTP transport's own
  security requirements, closing the DNS-rebinding path that section names explicitly.
  Uses an OS-assigned ephemeral port, never a fixed or predictable one. Carries no
  authentication token: the listener's lifetime is bounded to one `drifter run`
  invocation, it serves only replayed or synthesized data — never a live tool call under
  a mutated schema, a non-negotiable invariant enforced structurally, not just by
  default configuration — and the process holding the port is torn down the same way the
  spawned agent subprocess itself is.
- **Mutation output.** All three mutation operators (`description_update`,
  `tool_addition`, `parameter_rename`) are closed-set and structural: no free-text
  generation anywhere in the output space. Generated text is also checked against
  imperative-instruction patterns (`ignore`, `always call`, `you must`, `disregard`,
  `instead of`) and rejected if it matches, so a mutation can't accidentally produce
  something that reads as a prompt injection. Every mutation is logged with an exact
  before/after and an inverse mapping.
- **GitHub Action (v1.5 P7, F-67).** The Action needs no repository secret: replay is offline, and
  the pull request comment uses the job's own `GITHUB_TOKEN`, which needs only `pull-requests: write`.
  Its inputs reach its script as environment variables, never interpolated into a shell, so an input
  cannot inject a command. The comment is Drifter's report, which is shapes and redacted values
  (as recorded); a pull request from a fork gets a read-only token, and its comment is skipped.
  It edits only a comment its own token wrote: anyone can post the hidden marker, so a marker alone
  never makes a comment the verdict's. The report quotes the runner's absolute paths (the experiment
  directory), which on a self-hosted runner show its filesystem layout.
- **Upstream credentials (Drifter 0.3.0 and later, docs/SPEC.md §5.2).** A `url` server can be sent
  a credential Drifter holds on its own behalf: a static token read from a named environment variable
  (`bearer_env`), a stored OAuth login made with `drifter auth login` (`oauth`), or service credentials
  exchanged for a token on each run (`client_credentials`: a client secret or a signed-assertion key, sent
  only to the `issuer` named in the config). Drifter is its own client: it never reads, forwards or stores an
  agent's token. `drifter.yaml` holds only environment-variable NAMES; a literal secret there is rejected at load
  without being echoed.
  - **Storage.** Stored logins live in a usable OS keyring (optional extra) or a private file in the platform user
    config directory (`~/.config/drifter/` on POSIX, `%LOCALAPPDATA%/drifter/` on Windows), never inside the
    project or `.drifter/`. Files require POSIX `0600`/`0700` permissions or verified user-private Windows ACLs;
    a symbolic link, another owner or a wider mode is refused. Service credentials are kept in memory only.
  - **Login.** The callback listener binds `127.0.0.1` on an OS-assigned port, accepts only a request that
    carries the login's `state` and a loopback `Host`, and ignores anything else without ending the login. A
    server that does not advertise PKCE `S256`, or that advertises cleartext endpoints on a remote host, is
    refused. A credential is never sent over cleartext to a remote host, and a redirect to another origin is not
    followed with it.
  - **What is written.** Recordings of authenticated servers hold the auth type and the granted scope names,
    never a token, code or secret. A canary-token test (F-47) fails the build if a planted credential appears in
    any record, log or error message, including when a server echoes it back in an error (found and fixed in the
    0.3.0 audit, `tests/auth/test_reflection_audit.py`).
  - **Limits, stated plainly.** Recording redaction is pattern-based (F-04): a credential a server returns inside
    a tool RESULT is covered only if it looks like a secret. Discovery follows URLs the server's own metadata
    names (the usual OAuth trust model); credentials only go to the configured `issuer`. A revoked token ends an
    `observe` run rather than retrying. When the server supports client ID metadata documents (CIMD),
    Drifter uses its permanent GitHub Pages document as the client ID. Control of that published path
    determines the client metadata authorization servers receive.
- **Dependencies.** `pip-audit` runs in CI on every push and pull request, failing the
  build on known high/critical-severity vulnerabilities in the dependency tree.

**Out of scope**, by design, not oversight: authorization boundaries, record-level access
control, and rate limiting don't apply to a single-user local CLI tool with no accounts
and no persistent, network-exposed server. A genuine hosted mode (multi-user, persistent,
network-exposed) is not planned for v1 or v1.5 and would need this document revisited
before it shipped, not just the code.

## Design history

This file previously documented the design-level security review done at Gate 0, before
any code existed — the reasoning behind the `.gitignore` requirement above, the CI
dependency-audit requirement, and the loopback-HTTP-listener decisions were all made and
recorded there ahead of the code that implements them. That history, and the reasoning
behind each decision, is preserved in `docs/CHANGELOG.md` and `docs/SPEC.md` §3/§15 for
anyone who wants the full account rather than the current-state summary above.

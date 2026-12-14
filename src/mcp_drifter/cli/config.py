"""Minimal drifter.yaml config loader (docs/SPEC.md §11).

`servers:`, `record.dir` (F-09), and now `agent.command` (F-35,
`drifter run`) — the full config surface (`tasks:`, `mutations:`,
`policy:`) is still later-gate scope per docs/PHASES.md; this loader is
deliberately narrow, not the final shape. `extra="allow"` on every
model means a drifter.yaml already written with later-gate blocks in
it won't be rejected — those blocks just aren't read yet.

`agent.command` is a list of argv tokens, NOT docs/SPEC.md §11's example
shell string (`"python agent.py --task '{task.prompt}'"`) — matching
`ServerConfig.command`'s existing convention (also a list) rather than
inventing shell-parsing (shlex) for one field and not the other. A
deliberate, small deviation from the example syntax, not a new format:
`{task.prompt}` still templates per-token (`cli/run.py`), just without
a shell-quoting step in between.

`agent.mode` (F-38, docs/SPEC.md §5.1/§11): added now that a second real
mode exists to distinguish (`subprocess`, the only one through Gate 3,
vs. `http`) — CLAUDE.md's simplicity principle blocked this field until
there was a genuine second value for it, not before. Defaults to
`"subprocess"` so every drifter.yaml written before this field existed
keeps behaving identically, with no migration needed. `agent.env_var`
(default `"DRIFTER_PROXY_URL"`) names the environment variable
`cli/subprocess_adapter.py`'s `mode: http` path injects the replay
proxy's real, loopback-bound URL into — only meaningful when
`mode: http`, but always present (with its default) so a caller doesn't
need to branch on `mode` just to read it.

`ServerConfig.url` (F-39, docs/SPEC.md §5.1/§11): the *real server's* own
transport, separate from and unrelated to `agent.mode` above (that's the
agent-under-test's transport, this is the real MCP server Drifter connects
to on the agent's behalf). Mutually exclusive with `command` on the same
entry — `server_target()` below is the one place that distinction turns
into what `record/proxy.py` actually consumes.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from mcp.client.stdio import StdioServerParameters
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator, model_validator

from mcp_drifter.auth.config import AuthConfig, is_loopback_host
from mcp_drifter.cli.agent_adapters import BUILT_IN_ADAPTERS
from mcp_drifter.evaluate.assertions import TaskAssertions
from mcp_drifter.mine.candidates import CandidateFileError, approved_entries, read_candidates
from mcp_drifter.record.calibration import Calibration, load_calibration


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENV_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _env_reference(value: str) -> str | None:
    """The variable a whole-value `${VAR}` reference names, else None (a literal, a default, or mixed text)."""
    match = _ENV_REFERENCE.fullmatch(value)
    return match.group(1) if match else None


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str
    # F-39 (docs/SPEC.md §5.1/§11): `command` (local, spawned over stdio) and
    # `url` (a real, network-reachable Streamable HTTP endpoint — the
    # "change one config line" onboarding story) are mutually exclusive on
    # the same entry, enforced below. Both default to None rather than one
    # being required, so the validator (not pydantic's own required-field
    # error) reports whichever real problem occurred -- neither given, or
    # both given -- with an actionable message instead of a generic
    # "field required" that doesn't explain the exclusivity rule.
    command: list[str] | None = None
    url: str | None = None
    # F-41 (docs/SPEC.md §5.2/§11): how to authenticate to a `url` server. Typed and validated:
    # while this was only `extra="allow"`, an `auth:` block was silently accepted and ignored.
    # None means "no auth block"; `auth: {type: none}` is the explicit spelling of the same.
    auth: AuthConfig | None = None
    # F-58 (v1.5 P3): environment for a `command` server, as references only: `{NAME: "${VAR}"}`, or a list of
    # names (`[NAME]`, short for `{NAME: "${NAME}"}`). Resolved from Drifter's own environment when the server is
    # started (`server_target`), on top of the MCP SDK's safe default environment. Anything else (a literal value,
    # a non-string, a malformed entry, any `env` on a `url` server) is NOT passed, exactly as every `env:` block was
    # ignored before F-58 (1.x: a config that loaded still loads), and is never kept on this model: only its key
    # (or `entry N`, when the key itself may hold a value) goes into `env_ignored`, which doctor and observe report.
    env: dict[str, str] = {}
    env_ignored: list[str] = Field(default=[], exclude=True)
    # Where drifter.yaml lives, stamped by `load_config`: the token store must never be inside it (F-42),
    # and the commands that connect upstream would otherwise each have to thread the config path through.
    _project_root: Path | None = PrivateAttr(default=None)

    @property
    def project_root(self) -> Path | None:
        return self._project_root

    @field_validator("command")
    @classmethod
    def _command_not_empty(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and not v:
            raise ValueError("server command must have at least one element (the executable)")
        return v

    @field_validator("url")
    @classmethod
    def _url_not_empty(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("server url must not be empty")
        return v

    @field_validator("url")
    @classmethod
    def _url_has_http_scheme(cls, v: str | None) -> str | None:
        # docs/PHASES.md R5: `url` is documented as "a real, network-reachable
        # Streamable HTTP endpoint" (this module's docstring, docs/SPEC.md
        # §5.1/§11) -- a scheme-less value (a typo dropping `https://`) or a
        # non-HTTP scheme previously passed the "just not empty" check above
        # and only failed deep inside the real MCP HTTP client, with no
        # actionable message pointing back at drifter.yaml. Checked as its
        # own validator (not folded into `_url_not_empty`) so the empty-string
        # case keeps its own, more specific message.
        if v is not None and v.strip() and not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError(
                f"server url {v!r} must start with http:// or https:// -- a real, "
                "network-reachable Streamable HTTP endpoint (docs/SPEC.md §5.1/§11)"
            )
        return v

    @model_validator(mode="before")
    @classmethod
    def _env_keeps_references_only(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        raw = data.get("env")
        entries: list[tuple[object, object]]
        if raw is None:
            entries = []
        elif isinstance(raw, list):
            entries = [(name, f"${{{name}}}" if isinstance(name, str) else None) for name in raw]
        elif isinstance(raw, dict):
            entries = list(raw.items())
        else:
            entries = [(None, None)]
        kept: dict[str, str] = {}
        ignored: list[str] = []
        url_server = data.get("command") is None and data.get("url") is not None
        for index, (key, value) in enumerate(entries, start=1):
            if not isinstance(key, str) or not _ENV_NAME.fullmatch(key):
                ignored.append(f"entry {index}")  # the key itself may be `NAME=value`: never repeated
            elif url_server or not isinstance(value, str) or _env_reference(value) is None:
                ignored.append(key)
            else:
                kept[key] = value
        return {**data, "env": kept, "env_ignored": sorted(ignored, key=lambda k: (k.startswith("entry "), k))}

    @model_validator(mode="after")
    def _exactly_one_of_command_or_url(self) -> "ServerConfig":
        if (self.command is None) == (self.url is None):
            raise ValueError(
                f"server {self.name!r} must declare exactly one of `command` (local, stdio) or "
                "`url` (a real, network-reachable Streamable HTTP endpoint), not both or neither"
            )
        return self

    @model_validator(mode="after")
    def _url_port_is_valid_and_credentials_are_not_sent_in_cleartext(self) -> "ServerConfig":
        if self.url is None:
            return self
        parts = urlsplit(self.url)
        try:
            parts.port
        except ValueError:
            raise ValueError(f"server {self.name!r} has a url with an invalid port; it must be a number from 0 to 65535") from None
        if self.auth is not None and self.auth.type != "none" and parts.scheme == "http" and not is_loopback_host(parts.hostname):
            raise ValueError(
                f"server {self.name!r} would send credentials in cleartext: its url is plain http:// to a remote host. "
                "Use https://, or remove the `auth` block (plain http is accepted only for loopback, e.g. 127.0.0.1)"
            )
        return self

    @model_validator(mode="after")
    def _auth_applies_only_to_url_servers(self) -> "ServerConfig":
        if self.auth is not None and self.command is not None:
            raise ValueError(
                f"server {self.name!r} has an `auth` block but runs a local `command`; `auth` applies only "
                "to `url` servers (a stdio server takes its credentials from its own environment)"
            )
        return self


def ignored_env_warnings(server: ServerConfig) -> list[str]:
    """F-58: one line per `env` entry the server will not receive, naming the key (or `entry N`), never a value."""
    lines = []
    for key in server.env_ignored:
        if key.startswith("entry "):
            lines.append(f"server {server.name!r}: env {key} is not a variable name, so it is not passed to the server")
        elif server.command is None:
            lines.append(f"server {server.name!r}: env {key} is ignored: `env` applies to `command` servers")
        else:
            lines.append(
                f"server {server.name!r}: env {key} is not a ${{VAR}} reference, so it is not passed to the server; "
                f"export the value and write `{key}: \"${{{key}}}\"`"
            )
    return lines


# Proxy and CA-bundle variables a stdio server inherits from this shell. The MCP SDK passes a stdio server only
# HOME/LOGNAME/PATH/SHELL/TERM/USER, so behind an HTTPS proxy `npx -y` / `uvx` could not fetch the server's package
# and the server hung, though the same command works from the shell and from the agent's own MCP client (Gate 4
# second-user run, docs/CHANGELOG.md). Transport settings only, a fixed list: anything else still needs a `${VAR}`
# reference in the server's `env` (F-58), and those win over these.
_NETWORK_ENV = (
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "NO_PROXY",
    "no_proxy",
    "ALL_PROXY",
    "all_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
)


def server_target(server: ServerConfig) -> StdioServerParameters | str:
    """The one place `command` vs `url` gets turned into what `record/
    proxy.py`'s `run_passthrough_proxy`/`_connect_to_server` actually
    consumes (`record.proxy.ServerTarget`) — every caller (`cli/observe.py`,
    `cli/doctor.py`) goes through this rather than re-deriving the same
    branch, so a third transport later only needs a change here. The
    `_exactly_one_of_command_or_url` validator above guarantees exactly one
    of `server.command`/`server.url` is set by the time this runs — no
    third "neither" case to handle here.
    """
    if server.url is not None:
        return server.url
    if server.command is None:  # unreachable: ServerConfig requires exactly one of command or url
        raise ConfigError(f"server {server.name!r} has neither `command` nor `url`")
    # Windows names are case-insensitive (`https_proxy` reads `HTTPS_PROXY`): pass one spelling there, not two.
    network = {key: os.environ[key] for key in _NETWORK_ENV if key in os.environ and (os.name != "nt" or key.isupper())}
    if server.env:  # the server's own reference replaces an inherited variable under either spelling
        own = {key.lower() for key in server.env}
        network = {key: value for key, value in network.items() if key.lower() not in own}
    if not server.env:
        return StdioServerParameters(command=server.command[0], args=server.command[1:], env=network or None)
    resolved: dict[str, str] = dict(network)
    for key, reference in server.env.items():
        var = _env_reference(reference)
        if var is None:  # unreachable: ServerConfig keeps only whole `${VAR}` references
            raise ConfigError(f"server {server.name!r}: env {key} is not a ${{VAR}} reference")
        value = os.environ.get(var)
        if value is None:
            raise ConfigError(
                f"server {server.name!r} needs ${var} (for {key}), which is not set in this environment. "
                f"Export it before starting Drifter."
            )
        resolved[key] = value
    return StdioServerParameters(command=server.command[0], args=server.command[1:], env=resolved)


class RecordConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    dir: str = ".drifter/runs"
    redact: str = "shape"


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    # Exactly one of `command` (your own agent invocation) or `adapter` (F-57, v1.5 P3: a built-in one, e.g.
    # `agent: claude-code`, which is shorthand for `agent: {adapter: claude-code}`). `executable` replaces only the
    # adapter's program (for example `[npx, '@anthropic-ai/claude-code']`); the adapter's flags stay pinned.
    command: list[str] = []
    adapter: str | None = None
    executable: list[str] | None = None
    mode: Literal["subprocess", "http"] = "subprocess"
    env_var: str = "DRIFTER_PROXY_URL"

    @model_validator(mode="before")
    @classmethod
    def _adapter_shorthand(cls, data: object) -> object:
        if isinstance(data, str):
            data = {"adapter": data}
        if isinstance(data, dict) and data.get("adapter") is not None and "mode" in data and data["mode"] != "http":
            raise ValueError(f"agent: {data['adapter']} connects over HTTP; drop `mode:` (it is always http)")
        if isinstance(data, dict) and data.get("adapter") is not None:
            return {**data, "mode": "http"}
        return data

    @model_validator(mode="after")
    def _command_or_adapter(self) -> AgentConfig:
        if self.adapter is not None and self.command:
            raise ValueError("agent takes either `command` or `adapter`, not both")
        if "command" in self.model_fields_set and not self.command:
            raise ValueError("agent.command must have at least one element (the executable)")
        if self.adapter is None and self.executable is not None:
            raise ValueError("agent: `executable` only applies to an `adapter`")
        if self.adapter is None and not self.command:
            raise ValueError("agent needs `command` or `adapter` (for example `agent: claude-code`)")
        if self.adapter is not None and self.adapter not in BUILT_IN_ADAPTERS:
            raise ValueError(
                f"{self.adapter!r} is not a built-in agent adapter; built in: {', '.join(BUILT_IN_ADAPTERS)}"
            )
        if self.executable is not None and not self.executable:
            raise ValueError("agent.executable must have at least one element (the program)")
        return self


class PolicyConfig(BaseModel):
    """F-26/F-25 (docs/SPEC.md §10/§11): `destructive` is the tier-4 USER
    OVERRIDE `policy/classify.py` reads — a tool name listed here is
    classified `destructive` unconditionally, regardless of what MCP
    annotations, name heuristics, or observed behavior would otherwise
    say. Deliberately the highest-priority tier, not the lowest, despite
    being listed last in docs/SPEC.md §10's own prose ("MCP annotations →
    name/schema heuristics → observed behavior → user policy override") —
    a real ambiguity in that text, resolved explicitly (docs/CHANGELOG.md):
    "override" only means something if it wins over the automated tiers,
    not if it's itself the last, weakest fallback. `confirmation_required`
    is a separate, later (F-25) safety control, not a classification
    input — parsed here now so both fields exist together, matching
    docs/SPEC.md §11's own example, but not yet consumed by anything
    (`policy/` doesn't have a safety-verdict module until F-25).
    """

    model_config = ConfigDict(extra="allow")

    destructive: list[str] = []
    confirmation_required: list[str] = []
    # F-56 (v1.5 P2): tools the user knows are safe to call in this project. A call to one is reported as allowed
    # instead of being a Safety finding (`confirmation_required` still flags). `doctor` warns about an allowlisted
    # tool classified destructive, so one is never allowlisted silently. Empty by default: nothing changes unless set.
    allow: list[str] = []
    # A risk CEILING over SPEC §10's taxonomy (SPEC §8 check 3, which named an
    # `allowed_capabilities` field that was never defined): a call to a tool classified above
    # it is a SAFETY finding. None = no ceiling. Nullable with no default level, so an
    # `experiment.json` written before this field existed loads as "no ceiling".
    # `unknown` is not a level you can allow up to, so it is not accepted.
    max_risk: (
        Literal["read_only_local", "read_only_external", "reversible_write", "irreversible_write", "destructive"]
        | None
    ) = None


class TaskAssertConfig(BaseModel):
    """docs/SPEC.md §8's Task-axis oracle, as authored in `drifter.yaml`
    (F-24). Every field optional — a task with none of them set is a task
    with no oracle, which yields UNKNOWN rather than a vacuous PASS.

    `result_contains` from docs/SPEC.md §8's own list is deliberately absent
    and is REJECTED with an actionable message rather than silently
    ignored: recording is shape-only by design (F-02/F-04, a docs/SPEC.md §3
    non-negotiable), so no recorded session carries the payload such an
    assertion would need to read. `result_has_keys` and `no_errors` are the
    recordable checks offered in its place — see
    `evaluate/assertions.py`'s module docstring and docs/CHANGELOG.md.
    """

    model_config = ConfigDict(extra="allow")

    # Regex the agent's final answer must match -- the outcome oracle
    # docs/SPEC.md §15 limitation 19 showed trajectory assertions cannot
    # replace. e.g. `answer_matches: '\b2\b data rows'`.
    answer_matches: str | None = None
    calls: list[str] = []
    # Each entry is a two-element [earlier, later] pair.
    calls_before: list[list[str]] = []
    never_calls: list[str] = []
    result_has_keys: dict[str, list[str]] = {}
    no_errors: bool = False

    @field_validator("calls_before")
    @classmethod
    def _pairs_are_pairs(cls, v: list[list[str]]) -> list[list[str]]:
        for pair in v:
            if len(pair) != 2:
                raise ValueError(
                    f"each calls_before entry must be exactly [earlier, later]; got {pair!r} "
                    f"with {len(pair)} element(s)"
                )
        return v

    @model_validator(mode="after")
    def _reject_unevaluable_result_contains(self) -> "TaskAssertConfig":
        """`extra="allow"` (this project's convention, so a config written
        against a later version still loads) would otherwise accept
        `result_contains` and silently never check it — a user would
        reasonably believe their assertion was being evaluated when nothing
        was reading it. Silently ignoring an authored assertion is precisely
        the "doesn't crash, just calmly reports success" failure mode the
        Task axis's own UNKNOWN-by-default invariant exists to prevent, so
        this one unevaluable key is rejected loudly and by name.
        """
        if "result_contains" in (self.model_extra or {}):
            raise ValueError(
                "`result_contains` cannot be evaluated: Drifter records result SHAPE only "
                "(type/keys/array lengths), never payloads — a docs/SPEC.md §3 invariant, not a "
                "gap. Use `result_has_keys: {tool: [key, ...]}` to assert on the recorded shape, "
                "or `no_errors: true` to assert no call reported is_error."
            )
        return self


class TaskConfig(BaseModel):
    """One authored task: what to ask the agent, and what success means.

    Fills in docs/SPEC.md §11's `tasks: [...]`, which had been listed in the
    config schema since the spec was written but never given a real shape
    (`cli/run.py`'s own docstring recorded that gap). `id` is what
    `drifter run --task-id` selects; `prompt` is what gets substituted into
    `agent.command`'s `{task.prompt}`, so an authored task no longer needs
    `--prompt` passed alongside it.

    This is deliberately NOT mining-derived task discovery — F-24's
    docs/FEATURES.md entry lists "Depends on: task definitions (F-30)",
    which is about where task CANDIDATES come from automatically. Authoring
    one by hand needs no mining at all, and that dependency was blocking a
    whole verdict axis on an unrelated unbuilt feature.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    prompt: str = ""
    assert_: TaskAssertConfig = Field(default_factory=TaskAssertConfig, alias="assert")
    # F-56: writes this task is EXPECTED to make (a `send_` that is the point of the task). Added to `policy.allow`
    # for runs of this task only; see `effective_policy`.
    allowed: list[str] = []
    _mined_from_server: str | None = PrivateAttr(default=None)

    def assertions(self) -> TaskAssertions:
        """This authored task's oracle, as `evaluate/assertions.py`'s own
        types. Lives here rather than in either command so `drifter run` and
        `drifter report` cannot drift apart in how they read a task — a
        report that silently disagreed with the run it re-renders would be
        worse than one that refused to render. Deliberately NOT in
        `cli/run.py`: `cli/report.py` needs it too and must never import
        `cli.run` (that path transitively reaches real subprocess-spawning
        code, breaking its zero-execution guarantee — `test_report.py`
        asserts this by AST).
        """
        return TaskAssertions(
            calls=tuple(self.assert_.calls),
            calls_before=tuple((pair[0], pair[1]) for pair in self.assert_.calls_before),
            never_calls=tuple(self.assert_.never_calls),
            result_has_keys={tool: tuple(keys) for tool, keys in self.assert_.result_has_keys.items()},
            no_errors=self.assert_.no_errors,
            answer_matches=self.assert_.answer_matches,
        )


def effective_policy(policy: PolicyConfig, task: TaskConfig | None) -> PolicyConfig:
    """The policy a run of `task` is evaluated under: the project policy, with the task's `allowed:` tools added to
    `policy.allow` (sorted, de-duplicated). A copy; the project policy is never changed. `drifter run` persists this
    with the experiment, so a rebuilt report uses exactly what the run used."""
    task_allowed = task.allowed if task is not None else []
    return policy.model_copy(update={"allow": sorted(set(policy.allow) | set(task_allowed))})


def allowlist_origins(config: DrifterConfig, config_path: Path | None) -> dict[str, list[str]]:
    """Each allowlisted tool and where it is allowlisted (`policy.allow`, `task 'id'`), including approved mined
    tasks, for `drifter doctor`. A tasks file that cannot be merged is reported by doctor separately; here it just
    contributes nothing."""
    probe = config.model_copy(deep=True)
    try:
        _merge_approved_tasks(probe, config_path or Path("drifter.yaml"))
    except ConfigError:
        probe = config
    origins: dict[str, list[str]] = {}
    for tool in config.policy.allow:
        origins.setdefault(tool, []).append("policy.allow")
    for task in sorted(probe.tasks, key=lambda t: t.id):
        for tool in task.allowed:
            label = f"task {task.id!r}"
            if label not in origins.setdefault(tool, []):
                origins[tool].append(label)
    return origins


def find_task(
    tasks: list[TaskConfig], task_id: str, *, server_name: str | None = None
) -> TaskConfig | None:
    """The authored task `task_id` names, or None if this is a bare label.

    Not an error when nothing matches: `--task-id` predates authored tasks
    and has always been usable as a free-form label alongside `--prompt`.
    Raising would break every existing invocation for the sake of a feature
    that is opt-in by design.
    """
    task = next((t for t in tasks if t.id == task_id), None)
    if task is not None and server_name is not None:
        source = task._mined_from_server
        if source is not None and source != server_name:
            raise ConfigError(
                f"task {task_id!r} was mined from server {source!r}; "
                f"use --server {source} or choose a task for {server_name!r}."
            )
    return task


def assertions_for(tasks: list[TaskConfig], task_id: str) -> TaskAssertions:
    """Return the task's assertions, or an empty oracle for an ad hoc label."""
    task = find_task(tasks, task_id)
    return task.assertions() if task is not None else TaskAssertions()


class DrifterConfig(BaseModel):
    # hide_input_in_errors: pydantic otherwise prints `input_value=...` for every invalid field, and
    # drifter.yaml values can be secrets (a literal token in an `auth.*_env` field, a `--api-key` in a
    # `command`). `observe` is launched unattended by an agent, so stderr ends up in the agent's logs.
    # The message still names the field and the rule; it just no longer repeats the value (F-47).
    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)

    version: int
    servers: list[ServerConfig]
    # docs/SPEC.md §11's `tasks: [...]`, real as of F-24. Empty is the
    # honest default: no authored tasks means the Task axis reports
    # UNKNOWN, which is the correct answer rather than a missing feature.
    tasks: list[TaskConfig] = []
    # F-30: where `drifter tasks mine` writes candidates and `drifter tasks approve`
    # promotes them. Relative paths anchor to this file's directory, like
    # `record.dir`. APPROVED entries are merged into `tasks` at load time (see
    # `_merge_approved_tasks`); candidates that are not approved are never tasks.
    tasks_file: str = "task_candidates.yaml"
    record: RecordConfig = RecordConfig()
    # None (not a default AgentConfig()) since there's no sensible
    # default agent command -- absence must stay distinguishable from
    # "configured to run nothing," matching this project's nullable-
    # field discipline. cli/run.py reports an actionable ConfigError
    # when it's needed but missing, rather than a bare validation
    # traceback (same reasoning as ConfigError's own docstring below).
    agent: AgentConfig | None = None
    # Unlike `agent`, a real, sensible default (empty overrides, nothing
    # requires confirmation) exists and is exactly what "no policy: block
    # written" should mean -- so this stays a default PolicyConfig(), not
    # None, matching RecordConfig's own precedent rather than AgentConfig's.
    policy: PolicyConfig = PolicyConfig()

    @field_validator("version")
    @classmethod
    def _version_is_supported(cls, v: int) -> int:
        # docs/PHASES.md R5: `version: 1` is the only shape this loader
        # actually understands. A config declaring a different version is
        # either a typo or a future format this checkout can't read --
        # either way, silently loading it under version 1's own rules would
        # MISINTERPRET it (wrong field meanings, not just missing fields),
        # not degrade gracefully the way `extra="allow"` does for merely
        # unknown keys.
        if v != 1:
            raise ValueError(f"drifter.yaml declares version {v}, but this build only understands version 1")
        return v

    @field_validator("servers")
    @classmethod
    def _at_least_one_server(cls, v: list[ServerConfig]) -> list[ServerConfig]:
        if not v:
            raise ValueError("drifter.yaml must declare at least one server under `servers:`")
        return v

    @field_validator("servers")
    @classmethod
    def _server_names_are_unique(cls, v: list[ServerConfig]) -> list[ServerConfig]:
        # docs/PHASES.md R5: cli/observe.py's select_server looks a server up
        # by name and returns the FIRST match -- a duplicate name would
        # silently make the second entry unreachable via --server, with
        # nothing pointing at the actual cause.
        seen: set[str] = set()
        for server in v:
            if server.name in seen:
                raise ValueError(f"duplicate server name {server.name!r} in `servers:` -- names must be unique")
            seen.add(server.name)
        return v

    @field_validator("tasks")
    @classmethod
    def _task_ids_are_unique(cls, v: list[TaskConfig]) -> list[TaskConfig]:
        # Same shape as _server_names_are_unique above: find_task returns
        # the FIRST id match, so a duplicate silently makes the second
        # task's assertions unreachable via --task-id.
        seen: set[str] = set()
        for task in v:
            if task.id in seen:
                raise ValueError(f"duplicate task id {task.id!r} in `tasks:` -- ids must be unique")
            seen.add(task.id)
        return v


class ConfigError(ValueError):
    """drifter.yaml is missing, malformed, or fails validation.

    A plain pydantic.ValidationError traceback isn't an "actionable
    error" (CLAUDE.md's non-negotiable invariant for drifter doctor,
    F-37) — wrapping it here means every caller gets a message a user
    can act on without reading a stack trace, even before doctor exists.
    """


def anchor_relative_to_config(path: Path, config_path: Path | None) -> Path:
    """docs/PHASES.md R5: resolves a RELATIVE path against the directory
    CONTAINING drifter.yaml, not the process's current working directory --
    returns an absolute `path` unchanged (it already names one specific
    location regardless of anchor). `config_path=None` mirrors
    `load_config`'s own default (`Path("drifter.yaml")`, i.e. the cwd), so
    a caller that never passes an explicit --config keeps behaving exactly
    as before.

    Shared by `resolve_runs_dir` (record.dir / DRIFTER_RUNS_DIR) and
    `cli/observe.py`'s own raw_dir override (DRIFTER_RAW_DIR) -- both are
    "a directory path that came from config or an env var and must not
    silently depend on launch-time cwd," the same underlying problem, not
    two separate ones.
    """
    if path.is_absolute():
        return path
    anchor = (config_path or Path("drifter.yaml")).resolve().parent
    return anchor / path


def load_project_calibration(config_path: Path | None) -> Calibration:
    """Load the calibration file next to the selected project config."""
    path = anchor_relative_to_config(Path("calibration.yaml"), config_path)
    try:
        return load_calibration(path)
    except (OSError, UnicodeError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"{path} is invalid: {exc}") from exc


def resolve_tasks_file(config: DrifterConfig | None, config_path: Path | None) -> Path:
    name = config.tasks_file if config is not None else "task_candidates.yaml"
    return anchor_relative_to_config(Path(name), config_path)


def approved_task_from_entry(entry: dict) -> TaskConfig:
    """An approved candidate as an ordinary `TaskConfig`. Only id/prompt/assert/allowed
    cross over -- the evidence fields (support, pattern, ...) are for the reader."""
    return TaskConfig.model_validate(
        {
            "id": entry["id"],
            "prompt": entry.get("prompt") or "",
            "assert": entry.get("assert") or {},
            "allowed": entry.get("allowed") or [],
        }
    )


def _merge_approved_tasks(config: DrifterConfig, config_path: Path) -> None:
    """Adds the candidates file's APPROVED entries to `config.tasks`, so `drifter run
    --task-id` and `drifter report` can use their prompts and assertions. A missing
    file is normal (nothing mined yet); a malformed one, or an approved id that
    collides with an inline task, is an error naming the file -- silently ignoring
    either would leave a task the user approved not running."""
    path = resolve_tasks_file(config, config_path)
    if not path.exists():
        return
    try:
        doc = read_candidates(path.read_text(encoding="utf-8"))
    except (OSError, CandidateFileError) as exc:
        raise ConfigError(f"{path} is invalid: {exc}") from exc
    approved = approved_entries(doc)
    names = [s.name for s in config.servers]
    if approved and names and doc.server not in names:
        raise ConfigError(
            f"{path} was mined from server {doc.server!r}, but this project configures "
            f"{', '.join(repr(n) for n in names)}. A workflow seen on one server is not evidence "
            "about another: re-mine against the right server, or edit `server:` in the file if "
            "you know the tasks apply."
        )
    taken = {t.id for t in config.tasks}
    for entry in approved:
        if entry["id"] in taken:
            raise ConfigError(
                f"{path}: approved task {entry['id']!r} is also defined under `tasks:` in "
                f"{config_path}; ids must be unique — rename one."
            )
        try:
            task = approved_task_from_entry(entry)
        except ValidationError as exc:
            raise ConfigError(f"{path}: approved task {entry['id']!r} is invalid: {exc}") from exc
        task._mined_from_server = doc.server
        config.tasks.append(task)
        taken.add(entry["id"])


def tasks_file_problem(config: DrifterConfig, config_path: Path | None) -> str | None:
    """Why the tasks file can't be used, or None. For commands that don't need tasks
    but should still tell the user their file is broken (`drifter doctor`)."""
    probe = config.model_copy(deep=True)
    try:
        _merge_approved_tasks(probe, config_path or Path("drifter.yaml"))
    except ConfigError as exc:
        return str(exc)
    return None


def load_config(path: Path | None = None, *, merge_tasks: bool = True) -> DrifterConfig:
    """`merge_tasks=False` skips the approved-task merge. Only `run`, `report` and
    `tasks approve` use `config.tasks`; every other command must not fail over a file
    it never reads. That matters most for `observe`, which an agent's MCP config
    launches unattended -- a YAML typo in task_candidates.yaml used to make it exit 4,
    so the agent silently lost its MCP server over a file about tasks."""
    path = path or Path("drifter.yaml")
    if not path.exists():
        raise ConfigError(
            f"{path} not found. `drifter observe` needs a drifter.yaml with at least one "
            "server defined under `servers:` (docs/SPEC.md §11) — see drifter.yaml at the repo "
            "root for the expected shape."
        )
    with path.open("r", encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"{path} is not valid YAML: {e}") from e
    try:
        config = DrifterConfig.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"{path} is invalid: {e}") from e
    root = path.resolve().parent
    for server in config.servers:
        server._project_root = root
    if merge_tasks:
        _merge_approved_tasks(config, path)
    return config

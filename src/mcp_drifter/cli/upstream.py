"""Opening the connection to the real server with whatever credentials its config calls for.

The single place `cli/` turns a `ServerConfig` into a connected transport, so `observe`, `doctor`
and `fixture` cannot drift apart on authentication. Kept in `cli/` and out of `record/` on
purpose: `replay/` imports `record/proxy.py`, and replay must never depend on `auth/`
(docs/SPEC.md §5.2). `record/proxy.py` only accepts an optional ready-made `httpx2` client.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
import httpx2
from mcp import ClientSession
from mcp.shared._httpx_utils import create_mcp_http_client

from mcp_drifter.auth.errors import AuthSetupError, UpstreamAuthRejected
from mcp_drifter.auth.service import service_provider
from mcp_drifter.auth.session import StoredLoginProvider
from mcp_drifter.auth.storage import StorageError, TokenStore, canonical_server_url
from mcp_drifter.auth.upstream import bearer_headers, rejection_hook
from mcp_drifter.cli.config import ConfigError, ServerConfig, server_target
from mcp_drifter.record.proxy import connect_to_server
from mcp_drifter.record.schema import ToolDescriptor


def _login_advice(server_name: str):
    def advice(status: int, scope: str | None) -> str:
        login = f"run `drifter auth login {server_name}`"
        if status == 401:
            return login
        missing = f"scope {scope!r}" if scope else "the scope it asks for"
        return f"the stored login's scopes do not allow this; add {missing} to `auth.scopes` in drifter.yaml, then {login}"

    return advice


def _same_endpoint(server_url: str):
    wanted = canonical_server_url(server_url)

    def matches(request: httpx2.Request) -> bool:
        return canonical_server_url(str(request.url)) == wanted

    return matches


def _same_endpoint_with_a_token(server_url: str):
    same_endpoint = _same_endpoint(server_url)

    def matches(request: httpx2.Request) -> bool:
        return "authorization" in request.headers and same_endpoint(request)

    return matches


def _service_advice(auth):
    def advice(status: int, scope: str | None) -> str:
        if status == 401:
            return (
                "the server refused the access token it was just issued; check auth.issuer and that this client "
                "is allowed to use the server (there is no login to run for a service credential)"
            )
        missing = f"scope {scope!r}" if scope else "the scope it asks for"
        return f"the token's scopes do not allow this; add {missing} to `auth.scopes` in drifter.yaml"

    return advice


class UpstreamGrant:
    """What `observe` records about the credential it connected with (F-46): the auth type, and the scopes
    the server GRANTED, read from the token the connection actually holds.

    The type comes from the config, so it is known before anything is sent; the scopes only exist once the
    provider has a token, so they are read when asked (the recorder asks when it writes SessionStart, after the
    first requests have been answered), never captured early. `None` from `granted_scopes()` is an UNKNOWN
    grant (an opaque static token, or a token response with no `scope`), which is not an empty one.
    Never exposes a token: only scope names leave this object.
    """

    def __init__(self, server: ServerConfig) -> None:
        auth = server.auth
        self.auth_type: str | None = None if server.url is None or auth is None or auth.type == "none" else auth.type
        self._provider = None
        self.snapshot_scopes: list[str] | None = None

    def bind(self, provider) -> None:
        self._provider = provider

    def snapshot(self) -> None:
        """Remembers the scopes granted right now, for a caller that reads them after the connection is gone."""
        self.snapshot_scopes = self.granted_scopes()

    def granted_scopes(self) -> list[str] | None:
        tokens = getattr(getattr(self._provider, "context", None), "current_tokens", None)
        scope = getattr(tokens, "scope", None)
        return None if scope is None else sorted(set(scope.split()))


@asynccontextmanager
async def upstream_http_client(
    server: ServerConfig,
    on_rejected: Callable[[UpstreamAuthRejected], None] | None = None,
    *,
    store: TokenStore | None = None,
    project_root: Path | None = None,
    grant: UpstreamGrant | None = None,
) -> AsyncIterator[httpx2.AsyncClient | None]:
    """Yields the `httpx2` client to connect with, or `None` for "use the SDK's default".

    `None` for a stdio server and for a `url` server with no auth: unauthenticated behavior is
    unchanged. For `bearer_env`, a client carrying exactly one extra header, with the SDK's own
    timeouts, closed on exit. For `oauth`, a client whose provider uses the login stored by
    `drifter auth login` and can never start one (F-44); for `client_credentials`, a provider that exchanges the
    configured secret or key for a token, in memory only (F-45); `project_root` is the directory holding
    drifter.yaml, which the token store must never live inside (tests pass `store` instead).
    An auth type this build cannot use yet raises a config error instead of quietly connecting
    with no credentials.

    `on_rejected` (see `auth.upstream.rejection_hook`) is how `observe` gets to exit the
    process when the server refuses the credentials; omit it to just receive the exception.
    """
    auth = server.auth
    if server.url is None or auth is None or auth.type == "none":
        yield None
        return
    if auth.type == "oauth":
        if store is None:
            try:
                store = TokenStore(server.name, server.url, project_root=project_root or server.project_root)
            except StorageError as exc:
                raise ConfigError(str(exc)) from None
        provider = StoredLoginProvider(server.url, store, server_name=server.name, on_rejected=on_rejected)
        await provider.check_usable()
        if grant is not None:
            grant.bind(provider)
        client = create_mcp_http_client(auth=provider)
        client.event_hooks = {
            "request": [],
            "response": [
                rejection_hook(
                    server.name,
                    "the stored login",
                    on_rejected,
                    applies_to=_same_endpoint(server.url),
                    advice=_login_advice(server.name),
                )
            ],
        }
        async with client:
            yield client
        return
    if auth.type == "client_credentials":
        try:
            provider = service_provider(auth, server.url, server.name, os.environ, on_rejected)
        except AuthSetupError as exc:
            raise ConfigError(str(exc)) from None
        if grant is not None:
            grant.bind(provider)
        credential = auth.secret_env or auth.private_key_env
        client = create_mcp_http_client(auth=provider)
        client.event_hooks = {
            "request": [],
            "response": [
                rejection_hook(
                    server.name,
                    f"the access token issued for client {auth.client_id!r} (credential: environment variable {credential})",
                    on_rejected,
                    # Only a request that CARRIED a token: the first, unauthenticated request is answered 401 by
                    # design, and that 401 is what starts the exchange for one.
                    applies_to=_same_endpoint_with_a_token(server.url),
                    advice=_service_advice(auth),
                )
            ],
        }
        async with client:
            yield client
        return
    if auth.type != "bearer_env":  # unreachable while AuthType is none | oauth | bearer_env | client_credentials
        raise ConfigError(f"server {server.name!r} uses auth type {auth.type!r}, which this build cannot connect with")
    try:
        headers = bearer_headers(auth, server.name, os.environ)
    except AuthSetupError as exc:
        raise ConfigError(str(exc)) from None
    client = create_mcp_http_client(headers=headers)
    client.event_hooks = {"request": [], "response": [rejection_hook(server.name, f"environment variable {auth.token_env}", on_rejected)]}
    async with client:
        yield client


@asynccontextmanager
async def connect_upstream(
    server: ServerConfig,
    on_rejected: Callable[[UpstreamAuthRejected], None] | None = None,
    *,
    store: TokenStore | None = None,
    project_root: Path | None = None,
    grant: UpstreamGrant | None = None,
) -> AsyncIterator:
    """`connect_to_server` for a configured server: transport chosen by the config, credentials
    attached when the config asks for them. Yields the `(read, write)` stream pair."""
    async with upstream_http_client(server, on_rejected, store=store, project_root=project_root, grant=grant) as http_client:
        async with connect_to_server(server_target(server), http_client) as streams:
            yield streams


async def fetch_tool_manifest(server: ServerConfig, timeout_seconds: float) -> list[ToolDescriptor] | None:
    """Fetch tools/list for classification, or return None on a connection or protocol failure."""
    try:
        with anyio.fail_after(timeout_seconds):
            async with connect_upstream(server) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.list_tools()
                    return [
                        ToolDescriptor(
                            name=t.name,
                            description=t.description or "",
                            input_schema=t.input_schema or {},
                            annotations=t.annotations.model_dump(mode="json", by_alias=True, exclude_none=True)
                            if t.annotations is not None
                            else None,
                        )
                        for t in result.tools
                    ]
    except Exception:
        return None


__all__ = ["UpstreamGrant", "connect_upstream", "fetch_tool_manifest", "upstream_http_client"]

"""Core HTTP and Unix-socket client for the Nex ephemeral sandbox API (`nexd`)."""

from __future__ import annotations

import base64
import http.client
import json
import os
import socket
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence, Union
from urllib.parse import urlparse

DEFAULT_API_URL = "http://127.0.0.1:9090"
DEFAULT_IMAGE = "python:3.12-slim"
DEFAULT_TTL_SECONDS = 60
DEFAULT_TIMEOUT = 120.0

VALID_ISOLATION_TIERS = (
    "standard",
    "gvisor",
    "firecracker",
    "kata",
    "wasm",
    "confidential",
)


class NexSandboxError(RuntimeError):
    """Raised when a `nexd` sandbox API request fails or returns an error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        body: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.body = body


@dataclass
class SandboxCredential:
    """Zero-Secret-Exposure credential injected as an opaque placeholder token.

    The host-side `nexd` CredentialProxy substitutes the real secret on the fly
    only for requests matching `allowed_hosts` (and optional methods/paths).
    """

    env_var: str
    secret: str
    allowed_hosts: list[str]
    allowed_methods: Optional[list[str]] = None
    allowed_paths: Optional[list[str]] = None
    max_uses: Optional[int] = None
    ttl_seconds: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "env_var": self.env_var,
            "secret": self.secret,
            "allowed_hosts": list(self.allowed_hosts),
        }
        if self.allowed_methods is not None:
            payload["allowed_methods"] = list(self.allowed_methods)
        if self.allowed_paths is not None:
            payload["allowed_paths"] = list(self.allowed_paths)
        if self.max_uses is not None:
            payload["max_uses"] = self.max_uses
        if self.ttl_seconds is not None:
            payload["ttl_seconds"] = self.ttl_seconds
        return payload


@dataclass
class SandboxRequest:
    """Request payload for `POST /v1/sandboxes`."""

    image: str
    command: list[str]
    namespace: Optional[str] = None
    isolation: Optional[str] = None
    env: Optional[list[str]] = None
    working_dir: Optional[str] = None
    files: Optional[dict[str, Union[bytes, bytearray, str]]] = None
    ttl_seconds: Optional[int] = None
    allow_network: Optional[bool] = None
    allowed_domains: Optional[list[str]] = None
    credentials: Optional[list[Union[SandboxCredential, dict[str, Any]]]] = None
    scrub_secrets: Optional[bool] = None
    extract_paths: Optional[list[str]] = None
    cpus: Optional[float] = None
    memory_bytes: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "image": self.image,
            "command": list(self.command),
        }
        if self.namespace is not None:
            payload["namespace"] = self.namespace
        if self.isolation is not None:
            payload["isolation"] = self.isolation
        if self.env is not None:
            payload["env"] = list(self.env)
        if self.working_dir is not None:
            payload["working_dir"] = self.working_dir
        if self.files is not None:
            encoded_files: dict[str, str] = {}
            for path, content in self.files.items():
                if isinstance(content, str):
                    raw = content.encode("utf-8")
                elif isinstance(content, (bytes, bytearray)):
                    raw = bytes(content)
                else:
                    raise TypeError(
                        f"files[{path!r}] must be bytes or str, got {type(content).__name__}"
                    )
                encoded_files[path] = base64.b64encode(raw).decode("ascii")
            payload["files"] = encoded_files
        if self.ttl_seconds is not None:
            payload["ttl_seconds"] = self.ttl_seconds
        if self.allow_network is not None:
            payload["allow_network"] = self.allow_network
        if self.allowed_domains is not None:
            payload["allowed_domains"] = list(self.allowed_domains)
        if self.credentials is not None:
            payload["credentials"] = [
                cred.to_dict() if isinstance(cred, SandboxCredential) else dict(cred)
                for cred in self.credentials
            ]
        if self.scrub_secrets is not None:
            payload["scrub_secrets"] = self.scrub_secrets
        if self.extract_paths is not None:
            payload["extract_paths"] = list(self.extract_paths)
        if self.cpus is not None:
            payload["cpus"] = self.cpus
        if self.memory_bytes is not None:
            payload["memory_bytes"] = self.memory_bytes
        return payload


@dataclass
class SandboxResult:
    """Execution outcome returned by `POST /v1/sandboxes`."""

    sandbox_id: str
    pool_hit: bool
    isolation: str
    exit_code: int
    stdout: str = ""
    duration_ms: int = 0
    extracted_files: dict[str, bytes] = field(default_factory=dict)
    secrets_redacted: int = 0
    egress_events: list[dict[str, Any]] = field(default_factory=list)
    credential_events: list[dict[str, Any]] = field(default_factory=list)
    workspace_snapshot_id: Optional[str] = None
    destroyed_at: Optional[str] = None

    @property
    def ok(self) -> bool:
        """Return True if the sandbox process exited with status code 0."""
        return self.exit_code == 0

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SandboxResult:
        raw_extracted = data.get("extracted_files") or {}
        decoded_files: dict[str, bytes] = {}
        for path, b64_val in raw_extracted.items():
            if isinstance(b64_val, bytes):
                decoded_files[path] = b64_val
            elif isinstance(b64_val, str):
                decoded_files[path] = base64.b64decode(b64_val)
            else:
                raise NexSandboxError(
                    f"Invalid extracted_files entry for {path!r}: expected base64 string"
                )

        return cls(
            sandbox_id=str(data.get("sandbox_id", "")),
            pool_hit=bool(data.get("pool_hit", False)),
            isolation=str(data.get("isolation", "")),
            exit_code=int(data.get("exit_code", 0)),
            stdout=str(data.get("stdout", "")),
            duration_ms=int(data.get("duration_ms", 0)),
            extracted_files=decoded_files,
            secrets_redacted=int(data.get("secrets_redacted") or 0),
            egress_events=list(data.get("egress_events") or []),
            credential_events=list(data.get("credential_events") or []),
            workspace_snapshot_id=data.get("workspace_snapshot_id"),
            destroyed_at=data.get("destroyed_at"),
        )


@dataclass
class PoolStats:
    """Warm-pool telemetry returned by `GET /v1/sandboxes/pool`."""

    ready: int
    target_size: int
    active: int
    hits: int
    misses: int
    reaped: int
    default_image: str
    default_isolation: str
    namespace: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PoolStats:
        return cls(
            ready=int(data.get("ready", 0)),
            target_size=int(data.get("target_size", 0)),
            active=int(data.get("active", 0)),
            hits=int(data.get("hits", 0)),
            misses=int(data.get("misses", 0)),
            reaped=int(data.get("reaped", 0)),
            default_image=str(data.get("default_image", "")),
            default_isolation=str(data.get("default_isolation", "")),
            namespace=str(data.get("namespace", "")),
        )


class _UnixHTTPConnection(http.client.HTTPConnection):
    """`http.client.HTTPConnection` subclass that connects over a Unix domain socket."""

    def __init__(self, socket_path: str, timeout: float = DEFAULT_TIMEOUT) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def format_sandbox_result(result: SandboxResult) -> str:
    """Render a `SandboxResult` into concise, LLM-friendly text output."""
    parts: list[str] = []
    if result.stdout:
        parts.append(result.stdout.rstrip("\n"))
    if result.exit_code != 0:
        parts.append(f"[exit_code={result.exit_code}]")
    if result.extracted_files:
        summary = ", ".join(
            f"{path} ({len(content)} bytes)"
            for path, content in sorted(result.extracted_files.items())
        )
        parts.append(f"[extracted_files: {summary}]")
    if result.secrets_redacted:
        parts.append(f"[secrets_redacted={result.secrets_redacted}]")
    if not parts:
        return "(no output)"
    return "\n".join(parts)


class NexSandbox:
    """Zero-dependency client for the Nex ephemeral sandbox engine (`nexd`).

    Supports both TCP HTTP/HTTPS (`api_url` / `NEX_API_URL`) and Unix domain
    sockets (`socket_path` / `NEX_SOCKET`), with optional Bearer token auth
    (`token` / `NEX_API_TOKEN`).
    """

    def __init__(
        self,
        api_url: Optional[str] = None,
        *,
        token: Optional[str] = None,
        socket_path: Optional[str] = None,
        default_image: str = DEFAULT_IMAGE,
        default_isolation: Optional[str] = None,
        default_namespace: Optional[str] = None,
        default_ttl_seconds: int = DEFAULT_TTL_SECONDS,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        env_socket = os.environ.get("NEX_SOCKET", "").strip()
        resolved_socket = socket_path if socket_path is not None else (env_socket or None)
        resolved_url = api_url or os.environ.get("NEX_API_URL") or DEFAULT_API_URL
        resolved_token = token if token is not None else os.environ.get("NEX_API_TOKEN")

        self.socket_path: Optional[str] = resolved_socket
        self.api_url: str = resolved_url.rstrip("/")
        self.token: Optional[str] = resolved_token or None
        self.default_image: str = default_image
        self.default_isolation: Optional[str] = default_isolation
        self.default_namespace: Optional[str] = default_namespace
        self.default_ttl_seconds: int = default_ttl_seconds
        self.timeout: float = timeout

    def _open_connection(self) -> tuple[http.client.HTTPConnection, str]:
        if self.socket_path:
            return _UnixHTTPConnection(self.socket_path, timeout=self.timeout), ""

        parsed = urlparse(self.api_url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            raise NexSandboxError(
                f"Unsupported API URL scheme {parsed.scheme!r}; expected 'http' or 'https'"
            )
        host = parsed.hostname
        if not host:
            raise NexSandboxError(f"Invalid API URL: {self.api_url!r}")
        port = parsed.port
        base_path = parsed.path.rstrip("/")
        if scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, port or 443, timeout=self.timeout
            )
        else:
            conn = http.client.HTTPConnection(host, port or 80, timeout=self.timeout)
        return conn, base_path

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        conn, base_path = self._open_connection()
        full_path = f"{base_path}{path}"
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "nex-sandbox-py/0.1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        body_bytes: Optional[bytes] = None
        if payload is not None:
            body_bytes = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        try:
            conn.request(method, full_path, body=body_bytes, headers=headers)
            resp = conn.getresponse()
            raw_body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
        except (OSError, http.client.HTTPException) as exc:
            raise NexSandboxError(f"Failed to communicate with nexd: {exc}") from exc
        finally:
            conn.close()

        if status < 200 or status >= 300:
            err_msg = raw_body.strip() or f"HTTP {status}"
            try:
                parsed_err = json.loads(raw_body)
                if isinstance(parsed_err, dict):
                    err_msg = str(
                        parsed_err.get("error")
                        or parsed_err.get("message")
                        or err_msg
                    )
            except json.JSONDecodeError:
                pass
            raise NexSandboxError(
                f"nexd returned HTTP {status}: {err_msg}",
                status_code=status,
                body=raw_body,
            )

        if not raw_body.strip():
            return {}
        try:
            decoded = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise NexSandboxError(
                f"nexd returned invalid JSON: {exc}",
                status_code=status,
                body=raw_body,
            ) from exc
        if not isinstance(decoded, dict):
            raise NexSandboxError(
                f"Expected JSON object from nexd, got {type(decoded).__name__}",
                status_code=status,
                body=raw_body,
            )
        return decoded

    def execute(
        self,
        request: Union[SandboxRequest, Mapping[str, Any]],
    ) -> SandboxResult:
        """Execute an ephemeral sandbox via `POST /v1/sandboxes`."""
        if isinstance(request, SandboxRequest):
            payload = request.to_dict()
        elif isinstance(request, Mapping):
            payload = dict(request)
        else:
            raise TypeError(
                f"request must be a SandboxRequest or mapping, got {type(request).__name__}"
            )
        data = self._request_json("POST", "/v1/sandboxes", payload)
        return SandboxResult.from_dict(data)

    def _build_request(
        self,
        command: Sequence[str],
        *,
        image: Optional[str] = None,
        isolation: Optional[str] = None,
        namespace: Optional[str] = None,
        env: Optional[list[str]] = None,
        working_dir: Optional[str] = None,
        files: Optional[dict[str, Union[bytes, bytearray, str]]] = None,
        ttl_seconds: Optional[int] = None,
        allow_network: Optional[bool] = None,
        allowed_domains: Optional[list[str]] = None,
        credentials: Optional[list[Union[SandboxCredential, dict[str, Any]]]] = None,
        scrub_secrets: Optional[bool] = None,
        extract_paths: Optional[list[str]] = None,
        cpus: Optional[float] = None,
        memory_bytes: Optional[int] = None,
    ) -> SandboxRequest:
        return SandboxRequest(
            image=image or self.default_image,
            command=list(command),
            namespace=namespace if namespace is not None else self.default_namespace,
            isolation=isolation if isolation is not None else self.default_isolation,
            env=env,
            working_dir=working_dir,
            files=files,
            ttl_seconds=ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds,
            allow_network=allow_network,
            allowed_domains=allowed_domains,
            credentials=credentials,
            scrub_secrets=scrub_secrets,
            extract_paths=extract_paths,
            cpus=cpus,
            memory_bytes=memory_bytes,
        )

    def run_python(
        self,
        code: str,
        *,
        image: Optional[str] = None,
        isolation: Optional[str] = None,
        namespace: Optional[str] = None,
        env: Optional[list[str]] = None,
        working_dir: Optional[str] = None,
        files: Optional[dict[str, Union[bytes, bytearray, str]]] = None,
        ttl_seconds: Optional[int] = None,
        allow_network: Optional[bool] = None,
        allowed_domains: Optional[list[str]] = None,
        credentials: Optional[list[Union[SandboxCredential, dict[str, Any]]]] = None,
        scrub_secrets: Optional[bool] = None,
        extract_paths: Optional[list[str]] = None,
        cpus: Optional[float] = None,
        memory_bytes: Optional[int] = None,
    ) -> SandboxResult:
        """Execute a Python snippet inside an ephemeral Nex sandbox."""
        req = self._build_request(
            ["python3", "-c", code],
            image=image,
            isolation=isolation,
            namespace=namespace,
            env=env,
            working_dir=working_dir,
            files=files,
            ttl_seconds=ttl_seconds,
            allow_network=allow_network,
            allowed_domains=allowed_domains,
            credentials=credentials,
            scrub_secrets=scrub_secrets,
            extract_paths=extract_paths,
            cpus=cpus,
            memory_bytes=memory_bytes,
        )
        return self.execute(req)

    def run_shell(
        self,
        script: str,
        *,
        image: Optional[str] = None,
        isolation: Optional[str] = None,
        namespace: Optional[str] = None,
        env: Optional[list[str]] = None,
        working_dir: Optional[str] = None,
        files: Optional[dict[str, Union[bytes, bytearray, str]]] = None,
        ttl_seconds: Optional[int] = None,
        allow_network: Optional[bool] = None,
        allowed_domains: Optional[list[str]] = None,
        credentials: Optional[list[Union[SandboxCredential, dict[str, Any]]]] = None,
        scrub_secrets: Optional[bool] = None,
        extract_paths: Optional[list[str]] = None,
        cpus: Optional[float] = None,
        memory_bytes: Optional[int] = None,
    ) -> SandboxResult:
        """Execute a POSIX shell script inside an ephemeral Nex sandbox."""
        req = self._build_request(
            ["/bin/sh", "-c", script],
            image=image,
            isolation=isolation,
            namespace=namespace,
            env=env,
            working_dir=working_dir,
            files=files,
            ttl_seconds=ttl_seconds,
            allow_network=allow_network,
            allowed_domains=allowed_domains,
            credentials=credentials,
            scrub_secrets=scrub_secrets,
            extract_paths=extract_paths,
            cpus=cpus,
            memory_bytes=memory_bytes,
        )
        return self.execute(req)

    def pool_stats(self) -> PoolStats:
        """Fetch warm-pool telemetry via `GET /v1/sandboxes/pool`."""
        data = self._request_json("GET", "/v1/sandboxes/pool")
        return PoolStats.from_dict(data)

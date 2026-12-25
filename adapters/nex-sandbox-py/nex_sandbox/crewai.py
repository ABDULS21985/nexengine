"""CrewAI tool adapter for Nex ephemeral sandboxes."""

from __future__ import annotations

from typing import Any, Callable, Optional, Union

from .client import NexSandbox, SandboxCredential, format_sandbox_result
from .langgraph import (
    DEFAULT_TOOL_DESCRIPTION,
    DEFAULT_TOOL_NAME,
    SANDBOX_JSON_SCHEMA,
)


class NexCrewSandboxTool:
    """Duck-typed CrewAI-compatible sandbox tool.

    Used automatically when `crewai` is not installed so agents and tests can
    call `._run()` and `.run()` with the same interface as `crewai.tools.BaseTool`.
    """

    def __init__(
        self,
        *,
        name: str,
        description: str,
        func: Callable[..., str],
        args_schema: Optional[dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.description = description
        self._func = func
        self.args_schema: dict[str, Any] = args_schema or dict(SANDBOX_JSON_SCHEMA)

    def _run(
        self,
        code: str,
        language: str = "python",
        files: Optional[dict[str, str]] = None,
        extract_paths: Optional[list[str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> str:
        return self._func(
            code=code,
            language=language,
            files=files,
            extract_paths=extract_paths,
            ttl_seconds=ttl_seconds,
        )

    def run(self, *args: Any, **kwargs: Any) -> str:
        if len(args) == 1 and not kwargs and isinstance(args[0], dict):
            return self._run(**args[0])
        return self._run(*args, **kwargs)


def create_crewai_sandbox_tool(
    sandbox: Optional[NexSandbox] = None,
    *,
    name: str = DEFAULT_TOOL_NAME,
    description: str = DEFAULT_TOOL_DESCRIPTION,
    image: Optional[str] = None,
    isolation: Optional[str] = None,
    namespace: Optional[str] = None,
    env: Optional[list[str]] = None,
    working_dir: Optional[str] = None,
    ttl_seconds: Optional[int] = None,
    allow_network: Optional[bool] = None,
    allowed_domains: Optional[list[str]] = None,
    credentials: Optional[list[Union[SandboxCredential, dict[str, Any]]]] = None,
    scrub_secrets: Optional[bool] = None,
    cpus: Optional[float] = None,
    memory_bytes: Optional[int] = None,
) -> Any:
    """Create a CrewAI sandbox tool backed by `NexSandbox`.

    Returns a `crewai.tools.BaseTool` subclass instance when `crewai` is
    installed, otherwise returns a duck-typed `NexCrewSandboxTool`.
    """
    client = sandbox or NexSandbox()

    def _run_tool(
        code: str,
        language: str = "python",
        files: Optional[dict[str, str]] = None,
        extract_paths: Optional[list[str]] = None,
        ttl_seconds_override: Optional[int] = None,
        **extra: Any,
    ) -> str:
        effective_ttl = (
            extra.pop("ttl_seconds", ttl_seconds_override)
            if "ttl_seconds" in extra
            else (ttl_seconds_override if ttl_seconds_override is not None else ttl_seconds)
        )
        if extra:
            unknown = ", ".join(sorted(extra.keys()))
            raise TypeError(f"Unexpected sandbox tool argument(s): {unknown}")

        lang = (language or "python").strip().lower()
        runner = client.run_shell if lang in ("sh", "shell", "bash") else client.run_python
        result = runner(
            code,
            image=image,
            isolation=isolation,
            namespace=namespace,
            env=env,
            working_dir=working_dir,
            files=files,
            ttl_seconds=effective_ttl,
            allow_network=allow_network,
            allowed_domains=allowed_domains,
            credentials=credentials,
            scrub_secrets=scrub_secrets,
            extract_paths=extract_paths,
            cpus=cpus,
            memory_bytes=memory_bytes,
        )
        return format_sandbox_result(result)

    def _invoke(
        code: str,
        language: str = "python",
        files: Optional[dict[str, str]] = None,
        extract_paths: Optional[list[str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> str:
        return _run_tool(
            code=code,
            language=language,
            files=files,
            extract_paths=extract_paths,
            ttl_seconds_override=ttl_seconds,
        )

    try:
        from crewai.tools import BaseTool
        from pydantic import BaseModel, Field

        class NexCrewSandboxInput(BaseModel):
            code: str = Field(
                ...,
                description="Python code or shell script to execute inside the sandbox.",
            )
            language: str = Field(
                default="python",
                description="Execution runtime: 'python' (default) or 'shell'.",
            )
            files: Optional[dict[str, str]] = Field(
                default=None,
                description="Optional mapping of container file paths to UTF-8 text contents.",
            )
            extract_paths: Optional[list[str]] = Field(
                default=None,
                description="Optional list of container paths to extract after execution.",
            )
            ttl_seconds: Optional[int] = Field(
                default=None,
                description="Optional wall-clock timeout in seconds for this execution.",
            )

        class _CrewAISandboxTool(BaseTool):  # type: ignore[misc]
            name: str = ""
            description: str = ""
            args_schema: type[BaseModel] = NexCrewSandboxInput

            def _run(
                self,
                code: str,
                language: str = "python",
                files: Optional[dict[str, str]] = None,
                extract_paths: Optional[list[str]] = None,
                ttl_seconds: Optional[int] = None,
            ) -> str:
                return _invoke(
                    code=code,
                    language=language,
                    files=files,
                    extract_paths=extract_paths,
                    ttl_seconds=ttl_seconds,
                )

        return _CrewAISandboxTool(name=name, description=description)
    except ImportError:
        return NexCrewSandboxTool(
            name=name,
            description=description,
            func=_invoke,
            args_schema=dict(SANDBOX_JSON_SCHEMA),
        )

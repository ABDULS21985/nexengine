"""LangGraph / LangChain tool adapter for Nex ephemeral sandboxes."""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional, Union

from .client import NexSandbox, SandboxCredential, format_sandbox_result

DEFAULT_TOOL_NAME = "nex_sandbox"
DEFAULT_TOOL_DESCRIPTION = (
    "Execute Python code or shell scripts inside an isolated, ephemeral Nex sandbox. "
    "Supports injecting files, extracting output artifacts, and Zero-Secret-Exposure credentials."
)

SANDBOX_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "code": {
            "type": "string",
            "description": "Python code or shell script to execute inside the sandbox.",
        },
        "language": {
            "type": "string",
            "enum": ["python", "shell"],
            "default": "python",
            "description": "Execution runtime: 'python' (default) or 'shell'.",
        },
        "files": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Optional mapping of container file paths to UTF-8 text contents.",
        },
        "extract_paths": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional list of container paths to extract after execution.",
        },
        "ttl_seconds": {
            "type": "integer",
            "description": "Optional wall-clock timeout in seconds for this execution.",
        },
    },
    "required": ["code"],
}


class NexLangGraphTool:
    """Duck-typed LangGraph / LangChain-compatible sandbox tool.

    Used automatically when `langchain_core` is not installed so agents and
    tests can call `.invoke()`, `.ainvoke()`, and `__call__()` seamlessly.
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

    def __call__(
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

    def invoke(
        self,
        input: Union[dict[str, Any], str],
        config: Optional[dict[str, Any]] = None,
    ) -> str:
        del config
        if isinstance(input, str):
            return self._func(code=input)
        if isinstance(input, dict):
            return self._func(**input)
        raise TypeError(f"Expected dict or str tool input, got {type(input).__name__}")

    async def ainvoke(
        self,
        input: Union[dict[str, Any], str],
        config: Optional[dict[str, Any]] = None,
    ) -> str:
        return await asyncio.to_thread(self.invoke, input, config)


def create_langgraph_sandbox_tool(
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
    """Create a LangGraph / LangChain sandbox tool backed by `NexSandbox`.

    Returns a `langchain_core.tools.StructuredTool` when `langchain_core` is
    installed, otherwise returns a duck-typed `NexLangGraphTool`.
    """
    client = sandbox or NexSandbox()

    def _execute(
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

    def _run_tool(
        code: str,
        language: str = "python",
        files: Optional[dict[str, str]] = None,
        extract_paths: Optional[list[str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> str:
        return _execute(
            code=code,
            language=language,
            files=files,
            extract_paths=extract_paths,
            ttl_seconds_override=ttl_seconds,
        )

    try:
        from langchain_core.tools import StructuredTool
        from pydantic import BaseModel, Field

        class NexSandboxInput(BaseModel):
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

        return StructuredTool.from_function(
            func=_run_tool,
            name=name,
            description=description,
            args_schema=NexSandboxInput,
        )
    except ImportError:
        return NexLangGraphTool(
            name=name,
            description=description,
            func=_run_tool,
            args_schema=dict(SANDBOX_JSON_SCHEMA),
        )

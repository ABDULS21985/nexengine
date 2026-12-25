"""OpenAI Agents SDK & OpenAI Function Calling tool adapter for Nex sandboxes."""

from __future__ import annotations

import json
from typing import Any, Callable, Optional, Union

from .client import NexSandbox, SandboxCredential, format_sandbox_result
from .langgraph import (
    DEFAULT_TOOL_DESCRIPTION,
    DEFAULT_TOOL_NAME,
    SANDBOX_JSON_SCHEMA,
)


class NexOpenAISandboxTool:
    """OpenAI function-calling and Agents SDK-compatible sandbox tool.

    Provides `.to_openai_tool_spec()` for Chat Completions / Responses API
    function calling, `.handle_tool_call(arguments_json)` for dispatching model
    tool calls, and direct `__call__()` invocation.
    """

    def __init__(
        self,
        *,
        name: str,
        description: str,
        func: Callable[..., str],
        parameters: Optional[dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.description = description
        self._func = func
        self.parameters: dict[str, Any] = parameters or {
            **SANDBOX_JSON_SCHEMA,
            "additionalProperties": False,
        }

    def to_openai_tool_spec(self) -> dict[str, Any]:
        """Return the OpenAI Chat Completions / function-calling tool schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def handle_tool_call(self, arguments_json: Union[str, dict[str, Any]]) -> str:
        """Parse an OpenAI tool call's JSON arguments and execute the sandbox."""
        if isinstance(arguments_json, str):
            args = json.loads(arguments_json)
        elif isinstance(arguments_json, dict):
            args = arguments_json
        else:
            raise TypeError(
                f"Expected JSON string or dict arguments, got {type(arguments_json).__name__}"
            )
        if not isinstance(args, dict):
            raise ValueError("Tool call arguments must decode to a JSON object")
        return self._func(**args)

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


def create_openai_sandbox_tool(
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
    """Create an OpenAI Agents SDK `FunctionTool` or `NexOpenAISandboxTool`.

    Returns an `agents.FunctionTool` via `agents.function_tool` when the
    `openai-agents` package is installed; otherwise returns a
    `NexOpenAISandboxTool` with `.to_openai_tool_spec()` and `.handle_tool_call()`.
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

    def nex_sandbox_tool(
        code: str,
        language: str = "python",
        files: Optional[dict[str, str]] = None,
        extract_paths: Optional[list[str]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> str:
        """Execute Python or shell code inside an ephemeral Nex sandbox."""
        return _run_tool(
            code=code,
            language=language,
            files=files,
            extract_paths=extract_paths,
            ttl_seconds_override=ttl_seconds,
        )

    try:
        from agents import function_tool

        return function_tool(
            nex_sandbox_tool,
            name_override=name,
            description_override=description,
        )
    except ImportError:
        return NexOpenAISandboxTool(
            name=name,
            description=description,
            func=nex_sandbox_tool,
        )

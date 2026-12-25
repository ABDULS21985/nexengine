"""nex-sandbox: Zero-dependency Python SDK & AI agent adapters for Nex."""

from .client import (
    NexSandbox,
    NexSandboxError,
    PoolStats,
    SandboxCredential,
    SandboxRequest,
    SandboxResult,
)
from .crewai import NexCrewSandboxTool, create_crewai_sandbox_tool
from .langgraph import NexLangGraphTool, create_langgraph_sandbox_tool
from .openai_agents import NexOpenAISandboxTool, create_openai_sandbox_tool

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "NexSandbox",
    "NexSandboxError",
    "PoolStats",
    "SandboxCredential",
    "SandboxRequest",
    "SandboxResult",
    "NexLangGraphTool",
    "create_langgraph_sandbox_tool",
    "NexCrewSandboxTool",
    "create_crewai_sandbox_tool",
    "NexOpenAISandboxTool",
    "create_openai_sandbox_tool",
]

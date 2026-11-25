"""Local tool schemas and server-specific registries for the orchestrator.

Values are tool identifiers, not Python callables. Execution is handled by
the orchestrator and its tool backend. tools_definition.json declares only
local sandbox entry points; MCP schemas come from the connected server.
"""

import json
from pathlib import Path


TOOLS_DEFINITION_PATH = Path(__file__).resolve().parent.parent / "tools_definition.json"

with TOOLS_DEFINITION_PATH.open(encoding="utf-8") as file:
    TOOLS_SCHEMA = json.load(file)

AVAILABLE_TOOLS: dict[str, str] = {
    tool["function"]["name"]: tool["function"]["name"]
    for tool in TOOLS_SCHEMA
}


def build_session_tools(mcp_client):
    """Expose sandbox entry points and the connected server's actual tools.

    Use the aliases registered by MCPClient: these are also the Python names
    exposed inside the worker. Server schemas differ between benchmarks.
    """
    schemas = [
        tool for tool in TOOLS_SCHEMA
        if tool["function"]["name"] in {"run_python_code", "final_answer"}
    ]
    if mcp_client is not None:
        schemas.extend(
            {
                "type": "function",
                "function": {
                    "name": alias,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            }
            for alias, tool in mcp_client.tools.items()
        )
    registry = {
        tool["function"]["name"]: tool["function"]["name"]
        for tool in schemas
    }
    return schemas, registry

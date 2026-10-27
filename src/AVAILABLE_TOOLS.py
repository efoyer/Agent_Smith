"""Registry of tool names declared in tools_definition.json.

Values are tool identifiers, not Python callables. Execution is handled by
the orchestrator and its tool backend.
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

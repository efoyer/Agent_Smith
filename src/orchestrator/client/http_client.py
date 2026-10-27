import json
import re
import uuid
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from openai import OpenAI, APIError


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class AgentTurn:
    input_tokens: int
    output_tokens: int
    text: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    retries: int = 0


class ToolCallError(Exception):
    def __init__(self, *args: object) -> None:
        super().__init__(*args)

class HttpLLMClient:

    def __init__(self, base_url: str, api_key: str, model: str):
        self.client = OpenAI(base_url=base_url, api_key=api_key)
        self.model = model
        self.supports_native_tools = True

    def generate(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Tries native tool calling, falling back to XML/JSON prompt injection if unsupported."""
        if self.supports_native_tools:
            try:
                return self._call_native_tools(messages, tools_schema)
            except APIError as e:
                print(f"Current model '{self.model}' does not support native tool_calls ({e.status_code}). Falling back to tool injection!")
                self.supports_native_tools = False

        return self._call_prompt_fallback(messages, tools_schema)

    def _call_native_tools(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode A: Standard API Tools."""
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools_schema
        )

        input_tokens = response.usage.prompt_tokens
        output_tokens = response.usage.completion_tokens
        msg = response.choices[0].message

        parsed_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                parsed_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments)
                ))
        return AgentTurn(input_tokens=input_tokens,
                         output_tokens=output_tokens,
                         text=msg.content,
                         tool_calls=parsed_calls)

    def _call_prompt_fallback(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode B: Compatible with 100% of models (injects tools as plain text into the prompt)."""
        fallback_messages = self._convert_messages_for_fallback(messages, tools_schema)

        response = self.client.chat.completions.create(
            model=self.model,
            messages=fallback_messages,
            stop=["</tool_call>"]
        )

        input_tokens = response.usage.prompt_tokens
        output_tokens = response.usage.completion_tokens
        raw_text = response.choices[0].message.content or ""

        if "<tool_call>" in raw_text and "</tool_call>" not in raw_text:
            raw_text += "</tool_call>"

        pattern = r"<tool_call>\s*(\{.*?\})\s*</tool_call>"
        matches = re.findall(pattern, raw_text, re.DOTALL)

        clean_text = re.sub(pattern, "", raw_text, flags=re.DOTALL).strip()

        parsed_calls = []
        for match in matches:
            try:
                data = json.loads(match)
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name=data["name"],
                    arguments=data.get("arguments", {})
                ))
            except Exception as err:
                error_msg = (f"ToolCall ('{match}')"
                             f" was NOT a valid JSON: {err}" if not parsed_calls else None)
                print(f"Debug: invalid JSON. ERROR: '{error_msg}'")
                raise ToolCallError(f"{error_msg}")


        return AgentTurn(input_tokens=input_tokens,
                         output_tokens=output_tokens,
                         
                         text=clean_text if not parsed_calls else None,
                         tool_calls=parsed_calls)

    def _convert_messages_for_fallback(self, messages: List[Dict], tools_schema: List[Dict]) -> List[Dict]:
        """Translates message history and injects tool instructions for models lacking native support."""
        tools_doc = json.dumps([t["function"] for t in tools_schema], indent=2, ensure_ascii=False)
        tool_instructions = (
            f"\n\n### AVAILABLE TOOLS ###\n{tools_doc}\n\n"
            "To call a tool, reply ONLY with this XML tag containing valid JSON:\n"
            "<tool_call>\n{\"name\": \"tool_name\", \"arguments\": {\"arg1\": \"value\"}}\n</tool_call>"
        )

        converted = []
        for i, m in enumerate(messages):
            if i == 0 and m["role"] == "system":
                converted.append({"role": "system", "content": m["content"] + tool_instructions})
            elif m["role"] == "tool" and "name" in m:
                converted.append({"role": "user", "content": f"[tool result {m['name']}]:\n{m['content']}"})
            elif m["role"] == "assistant" and "tool_calls" in m:
                print(m)
                calls_str = "\n".join([f"<tool_call>{json.dumps({'name': c['function']['name'], 'arguments': c['function']['arguments']}, indent=1)}</tool_call>" for c in m["tool_calls"]])
                converted.append({"role": "assistant", "content": calls_str})
            else:
                converted.append({"role": m["role"], "content": m.get("content", "")})
        return converted

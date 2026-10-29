import json
import re
import uuid
import logging
import time
from .key_manager import KeyManager
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from openai import OpenAI, APIError

logger = logging.getLogger(__name__)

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
    def __init__(self, message: str, raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text

class RateLimitError(Exception):
    def __init__(self, message: str="Rate Limit Exceeded (Error code: 429). Please retry after some time or provide more API keys.", raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text

class ServerUnreachableError(Exception):
    def __init__(self, message: str="Server is unreachable (Error code: 500).", raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text

class HttpFilterHandler(logging.Handler):
    def __init__(self, target_phrase: str):
        super().__init__()
        self.retries = 0

    def emit(self, record: logging.LogRecord):
        if record.levelno == logging.INFO:
            message = record.getMessage()
            if phrase_cible in message:
                self.retries += 1

class HttpLLMClient:

    def __init__(self, base_url: str, key_manager: KeyManager, model: str):
        self.key_manager = key_manager
        self.api_key = self.key_manager.get_key()
        self.client = OpenAI(base_url=base_url, api_key=self.api_key)
        self.model = model
        self.supports_native_tools = True
        self.first_try = True

    def generate(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Tries native tool calling, falling back to XML/JSON prompt injection if unsupported."""
        for i in range(3):
            if self.supports_native_tools:
                try:
                    return self._call_native_tools(messages, tools_schema)
                except APIError as e:
                    status = getattr(e, "status_code", None)
                    if status in (400, 404):
                        logger.error(f"Current model '{self.model}' does not support native tool_calls ({status}). Falling back to tool injection!")
                        self.supports_native_tools = False
                        continue
                    while status in (402, 429):
                        time.sleep(5)
                        logger.info("Rate")
                        try:
                            return self._call_native_tools(messages, tools_schema)
                        except APIError as e:
                            status = getattr(e, "status_code", None)
                    if status == 500:
                        raise ServerUnreachableError()
                    else:
                        raise
            else:
                try:
                    return self._call_prompt_fallback(messages, tools_schema)
                except APIError as e:
                    status = getattr(e, "status_code", None)
                    while status in (402, 429):
                        try:
                            time.sleep(1)
                            return self._call_prompt_fallback(messages, tools_schema)
                        except KeyManager.AllKeysExhaustedError as e:
                            raise e
                except Exception as e:
                    raise e


    def _call_native_tools(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode A: Standard API Tools."""

        httpx_logger = logging.getLogger("httpx")
        httpx_logger.setLevel(logging.INFO)

        spy_handler = HttpFilterHandler("Retrying request in")
        httpx_logger.addHandler(spy_handler)

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools_schema
            )
        except APIError as e:
            status = getattr(e, "status_code", None)
            if status in (400, 404, 402, 429) and not self.first_try:
                self.key_manager.cd_key(self.api_key, 30)
                self.api_key = self.key_manager.get_key()
                raise e
            else:
                self.first_try = False
                raise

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
                         tool_calls=parsed_calls,
                         retries=spy_handler.retries)

    def _call_prompt_fallback(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode B: Compatible with 100% of models (injects tools as plain text into the prompt)."""
        fallback_messages = self._convert_messages_for_fallback(messages, tools_schema)

        httpx_logger = logging.getLogger("httpx")
        httpx_logger.setLevel(logging.INFO)

        spy_handler = HttpFilterHandler("Retrying request in")
        httpx_logger.addHandler(spy_handler)

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=fallback_messages
            )
        except APIError as e:
            status = getattr(e, "status_code", None)
            if status in (400, 404, 402, 429):
                self.key_manager.cd_key(self.api_key, 30)
                self.api_key = self.key_manager.get_key()
            raise e

        input_tokens = response.usage.prompt_tokens
        output_tokens = response.usage.completion_tokens
        raw_text = response.choices[0].message.content or ""

        tool_blocks = re.findall(r"<tool_call>(.*?)</tool_call>", raw_text, re.DOTALL)
        if not tool_blocks and "<tool_call>" in raw_text:
            # Model started a tag without closing it
            truncated = raw_text.split("<tool_call>", 1)[1]
            tool_blocks = [truncated]

        clean_text = re.sub(r"<tool_call>.*?</tool_call>", "", raw_text, flags=re.DOTALL).strip()

        parsed_calls = []
        for block in tool_blocks:
            block_content = block.strip()
            data = None

            # Handle XML-style tools, e.g. <tool_name>run_tests</tool_name>
            xml_name = re.search(r"<tool_name>(.*?)</tool_name>", block_content) or re.search(r"<name>(.*?)</name>", block_content)
            if xml_name:
                data = json.loads(xml_name)
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name=xml_name.group(1).strip(),
                    arguments=data.get("arguments", {})
                ))
                continue

            # Handle JSON format
            if "{" in block_content and "}" in block_content:
                j_str = block_content[block_content.find("{"):block_content.rfind("}") + 1]
                try:
                    data = json.loads(j_str)
                except Exception:
                    # Repair unquoted keys like {name: "foo", arguments: {...}}
                    fixed = re.compile(r"([{,\s])([a-zA-Z_]\w*)\s*:").sub(
                        lambda m: f'{m.group(1)}"{m.group(2)}":', j_str
                    )
                    # Repair common model mistakes like {"key: val", "key2": "val2"}
                    fixed = re.compile(r'"(\w+):\s*([^"}]+)"').sub(
                        lambda m: f'"{m.group(1)}": "{m.group(2).strip()}"', fixed
                    )
                    try:
                        data = json.loads(fixed)
                    except Exception:
                        pass

            if data and isinstance(data, dict) and "name" in data:
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name=data["name"],
                    arguments=data.get("arguments", {})
                ))
            elif block_content:
                error_msg = f"ToolCall ('{block_content[:100]}') was NOT a valid JSON or tool format"
                logger.debug(f"invalid JSON. ERROR: '{error_msg}'")
                raise ToolCallError(error_msg, raw_text=raw_text)

        return AgentTurn(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            text=clean_text if not parsed_calls else None,
            tool_calls=parsed_calls,
            retries=spy_handler.retries
        )

    def _convert_messages_for_fallback(self, messages: List[Dict], tools_schema: List[Dict]) -> List[Dict]:
        """Translates message history and injects tool instructions for models lacking native support."""
        tools_doc = json.dumps([t["function"] for t in tools_schema], indent=2, ensure_ascii=False)
        tool_instructions = (
            f"\n\n### AVAILABLE TOOLS ###\n{tools_doc}\n\n"
            "To call a tool, reply ONLY with this XML tag containing valid JSON:\n"
            "<tool_call>\n"
            '{"name": "tool_name", "arguments": {"arg1": "val1"}}\n'
            "</tool_call>\n\n"
            "If the tool takes NO arguments, use an empty dictionary:\n"
            "<tool_call>\n"
            '{"name": "run_tests", "arguments": {}}\n'
            "</tool_call>\n\n"
            "CRITICAL: Do NOT wrap <tool_call> inside markdown code fences (like ```python). Only use valid JSON inside <tool_call>."
        )

        converted = []
        for i, m in enumerate(messages):
            if i == 0 and m["role"] == "system":
                converted.append({"role": "system", "content": m["content"] + tool_instructions})
            elif m["role"] == "tool":
                tool_name = m.get("name", "tool")
                converted.append({"role": "user", "content": f"[tool result {tool_name}]:\n{m['content']}"})
            elif m["role"] == "assistant" and "tool_calls" in m and m["tool_calls"]:
                calls_str = "\n".join([
                    f"<tool_call>\n{json.dumps({'name': c['function']['name'], 'arguments': json.loads(c['function']['arguments']) if isinstance(c['function']['arguments'], str) else c['function']['arguments']}, indent=2)}\n</tool_call>"
                    for c in m["tool_calls"]
                ])
                converted.append({"role": "assistant", "content": calls_str})
            else:
                converted.append({"role": m["role"], "content": m.get("content", "")})
        return converted

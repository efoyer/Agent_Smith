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
    success: bool
    error_msg: str


@dataclass
class AgentTurn:
    input_tokens: int
    output_tokens: int
    text: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    retries: int = 0

class WrongConfigError(Exception):
    def __init__(self, message: str="API Config Error (Error code: 401). Make sure the env variable is correctly setup.", raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text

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

class HttpLLMClient:

    def __init__(self, base_url: str, key_manager: KeyManager, model: str):
        self.base_url = base_url
        self.key_manager = key_manager
        self.api_key = self.key_manager.get_key()
        self.client = OpenAI(base_url=base_url, api_key=self.api_key)
        self.model = model
        self.supports_native_tools = True
        self.first_try = True
        self.error_logs = []

    def _rotate_key(self, cooldown: int = 30):
        """Met la clé actuelle en cooldown et recrée le client avec une nouvelle clé."""
        self.key_manager.cd_key(self.api_key, cooldown)
        self.api_key = self.key_manager.get_key()
        self.client = OpenAI(base_url=self.base_url, api_key=self.api_key)

    def generate(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Tries native tool calling, falling back to XML/JSON prompt injection if unsupported."""
        if self.supports_native_tools:
            try:
                return self._call_native_tools(messages, tools_schema)
            except APIError as e:
                status = getattr(e, "status_code", None)
                if status in (400, 404) and self.first_try:
                    logger.warning(f"Current model '{self.model}' does not support native tool_calls ({status}). Falling back to tool injection!")
                    self.supports_native_tools = False
                    self.first_try = False
                elif status in (402, 429, 500, 502, 503):
                    logger.warning(f"API Error {status}. Rotating key and retrying native call...")
                    self._rotate_key(30)
                    return self._call_native_tools(messages, tools_schema)
                else:
                    raise e

        return self._call_prompt_fallback(messages, tools_schema)

    def _call_native_tools(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode A: Standard API Tools."""
        try:
            raw_response = self.client.chat.completions.with_raw_response.create(
                model=self.model,
                messages=messages,
                tools=tools_schema
            )
            logger.info(raw_response)
            self.first_try = False
        except APIError as e:
            self.error_logs.append(e)
            status = getattr(e, "status_code", None)
            # Si c'est le 1er essai et erreur 400/404, on laisse remonter à generate() pour activer le fallback !
            if status in (400, 404) and self.first_try:
                raise e
            elif status == 401:
                logger.warning(f"Error {status}: {e}")
                raise WrongConfigError()
            elif status in (402, 429):
                logger.warning(f"Error {status}: {e}")
                raise RateLimitError()
            else:
                raise e

        response = raw_response.parse()
        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0
        msg = response.choices[0].message

        parsed_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments
                    parsed_calls.append(ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=args,
                        success=True,
                        error_msg=""
                    ))
                except Exception as err:
                    parsed_calls.append(ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments={},
                        success=False,
                        error_msg=f"Invalid JSON arguments in native tool call: {err}"
                    ))

        parsed_text = None
        extracted_tool_calls = []
        if msg.content:
            parsed_text, extracted_tool_calls = self._text_tool_call_helper(msg.content)
        if extracted_tool_calls:
            # Si le modèle a écrit <tool_call> dans content au lieu d'utiliser msg.tool_calls,
            # on bascule automatiquement en mode fallback pour les tours suivants !
            if not msg.tool_calls:
                self.supports_native_tools = False
            parsed_calls.extend(extracted_tool_calls)

        return AgentTurn(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            text=parsed_text if parsed_text is not None else msg.content,
            tool_calls=parsed_calls,
            retries=int(raw_response.http_response.request.headers.get("x-stainless-retry-count", 0))
        )

    def _call_prompt_fallback(self, messages: List[Dict], tools_schema: List[Dict]) -> AgentTurn:
        """Mode B: Compatible with 100% of models (injects tools as plain text into the prompt)."""
        fallback_messages = self._convert_messages_for_fallback(messages, tools_schema)

        try:
            raw_response = self.client.chat.completions.with_raw_response.create(
                model=self.model,
                messages=fallback_messages
            )
            logger.info(raw_response)
        except APIError as e:
            status = getattr(e, "status_code", None)
            if status in (402, 429):
                logger.warning(f"Error {status}: {e}")
                raise RateLimitError()
            elif status == 401:
                logger.warning(f"Error {status}: {e}")
                raise WrongConfigError()
            else:
                raise e

        response = raw_response.parse()
        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0
        raw_text = response.choices[0].message.content or ""

        # Correction : Initialisation par défaut si raw_text est vide
        clean_text = ""
        parsed_calls: List[ToolCall] = []
        if raw_text:
            clean_text, parsed_calls = self._text_tool_call_helper(raw_text)

        return AgentTurn(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            text=clean_text if not parsed_calls else None,
            tool_calls=parsed_calls,
            retries=int(raw_response.http_response.request.headers.get("x-stainless-retry-count", 0))
        )

    def _text_tool_call_helper(self, raw_text: str) -> tuple[str, List[ToolCall]]:
        # Correction : Initialiser error_msg dès le départ
        default_error_msg = ""
        tool_blocks = re.findall(r"<tool_call>(.*?)</tool_call>", raw_text, re.DOTALL)
        
        if not tool_blocks and "<tool_call>" in raw_text:
            truncated = raw_text.split("<tool_call>", 1)[1]
            tool_blocks = [truncated]
            default_error_msg = "Toolcall tags were not closed."

        clean_text = re.sub(r"<tool_call>.*?</tool_call>", "", raw_text, flags=re.DOTALL).strip()

        # Correction : Chercher <invoke> UNIQUEMENT si aucun <tool_call> n'a été trouvé !
        if not tool_blocks:
            tool_blocks = re.findall(r"<invoke>(.*?)</invoke>", raw_text, re.DOTALL)
            if not tool_blocks and "<invoke>" in raw_text:
                truncated = raw_text.split("<invoke>", 1)[1]
                tool_blocks = [truncated]
                default_error_msg = "Invoke tags were not closed."
            clean_text = re.sub(r"<invoke>.*?</invoke>", "", raw_text, flags=re.DOTALL).strip()

        parsed_calls = []
        for block in tool_blocks:
            block_content = block.strip()
            data = None
            error_msg = default_error_msg

            # Handle XML-style tools, e.g. <tool_name>run_tests</tool_name>
            xml_name = re.search(r"<tool_name>(.*?)</tool_name>", block_content) or re.search(r"<name>(.*?)</name>", block_content)
            if xml_name:
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name=xml_name.group(1).strip(),
                    arguments={},
                    success=True,
                    error_msg=""
                ))
                continue

            # Handle JSON format
            if "{" in block_content and "}" in block_content:
                j_str = block_content[block_content.find("{"):block_content.rfind("}") + 1]
                try:
                    data = json.loads(j_str)
                except Exception:
                    fixed = re.compile(r"([{,\s])([a-zA-Z_]\w*)\s*:").sub(
                        lambda m: f'{m.group(1)}"{m.group(2)}":', j_str
                    )
                    fixed = re.compile(r'"(\w+):\s*([^"}]+)"').sub(
                        lambda m: f'"{m.group(1)}": "{m.group(2).strip()}"', fixed
                    )
                    try:
                        data = json.loads(fixed)
                    except Exception as e:
                        error_msg = str(e)

            if data and isinstance(data, dict) and "name" in data:
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name=data["name"],
                    arguments=data.get("arguments", {}),
                    success=True,
                    error_msg=error_msg
                ))
            elif block_content:
                error_msg = error_msg or f"ToolCall ('{block_content[:100]}') was NOT a valid JSON or tool format"
                parsed_calls.append(ToolCall(
                    id=f"call_{uuid.uuid4().hex[:8]}",
                    name="invalid_tool_call",
                    arguments={},
                    success=False,
                    error_msg=error_msg
                ))
                logger.debug(f"invalid JSON. ERROR: '{error_msg}'")

        return clean_text, parsed_calls
import ast
import json
import re
import uuid
import logging
import time
import functools
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from openai import OpenAI, APIError
from .key_manager import KeyManager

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
    finish_reason: Optional[str] = None


class IncompatibleModelError(Exception):
    def __init__(
        self,
        message: str = "Current model is not proposed in the \'/v1/models\'. Check model_name variable before retrying.",
        raw_text: str = "",
    ) -> None:
        super().__init__(message)
        self.raw_text = raw_text

class WrongConfigError(Exception):
    def __init__(
        self,
        message: str = "API Config Error (Error code: 401). Make sure the env variable is correctly setup.",
        raw_text: str = "",
    ) -> None:
        super().__init__(message)
        self.raw_text = raw_text


class ToolCallError(Exception):
    def __init__(self, message: str, raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text


class RateLimitError(Exception):
    def __init__(
        self,
        message: str = "Rate Limit Exceeded (Error code: 429). Please retry after some time or provide more API keys.",
        raw_text: str = "",
    ) -> None:
        super().__init__(message)
        self.raw_text = raw_text


class ServerUnreachableError(Exception):
    def __init__(self, message: str = "Server is unreachable (Error code: 500).", raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text


class HttpLLMClient:

    def __init__(self, base_url: str, key_manager: KeyManager, model: str, buffer_time: int = 12):
        self.base_url = base_url
        self.key_manager = key_manager
        self.api_key = self.key_manager.get_key()
        self.client = OpenAI(base_url=base_url, api_key=self.api_key, max_retries=0)
        self.model = model
        self.supports_native_tools = True
        self.char_to_token_ratio = 3.0
        self.first_try = True
        self.error_logs: List[Exception] = []
        self.buffer_time = buffer_time

    def _rotate_key(self, cooldown: int = 30) -> None:
        self.key_manager.cd_key(self.api_key, cooldown)
        self.api_key = self.key_manager.get_key()
        self.client = OpenAI(base_url=self.base_url, api_key=self.api_key, max_retries=0)

    def _extract_failed_generation(self, e: APIError, total_retries: int) -> Optional[AgentTurn]:
        """Récupère le tool_call caché dans l'erreur 400 de Groq (en mode natif OU fallback)."""
        failed_gen = ""
        body = getattr(e, "body", None)
        if isinstance(body, dict):
            failed_gen = body.get("error", {}).get("failed_generation", "") or body.get("failed_generation", "")

        if failed_gen:
            logger.warning(f"Intercepted 'failed_generation' from 400 error:\n{failed_gen}")
            clean_text, parsed_calls = self._text_tool_call_helper(failed_gen)
            if parsed_calls:
                return AgentTurn(
                    input_tokens=0,
                    output_tokens=0,
                    text=clean_text,
                    tool_calls=parsed_calls,
                    retries=total_retries,
                )
        return None

    @functools.cache
    def _model_list(self) -> list[str]:
        return [m.id for m in self.client.models.list()]

    def generate(self, messages: List[Dict], tools_schema: List[Dict], max_output_tokens: int) -> AgentTurn:
        """Gère les appels natifs, le fallback et intercepte les erreurs 400/401/429/5xx avec rotation de clés."""
        attempt = 0
        buffer_attempt = 0
        total_retries = 0
        max_rotations = max(3, len(self.key_manager.api_queue) * 2)
        rotations_done = 0

        if self.model not in self._model_list():
            raise IncompatibleModelError()

        while attempt < 3:
            try:
                if self.supports_native_tools:
                    return self._call_native_tools(messages, tools_schema, max_output_tokens, total_retries)
                return self._call_prompt_fallback(messages, tools_schema, max_output_tokens, total_retries)

            except APIError as e:
                self.error_logs.append(e)
                status = getattr(e, "status_code", None)

                if status == 400:
                    recovered_turn = self._extract_failed_generation(e, total_retries)
                    if recovered_turn:
                        return recovered_turn

                if status in (400, 404) and self.supports_native_tools:
                    logger.warning(f"Native tools failed ({status}: {e}). Switching to prompt fallback!")
                    self.supports_native_tools = False
                    self.first_try = False
                    total_retries += 1
                    attempt += 1
                    continue

                if status == 400 and not self.supports_native_tools and "called a tool" in str(e).lower():
                    logger.warning("Model forced a native tool call during fallback. Re-enabling native tools!")
                    self.supports_native_tools = True
                    total_retries += 1
                    attempt += 1
                    continue

                if status in (402, 429, 500, 502, 503):
                    total_retries += 1
                    if len(self.key_manager.api_queue) <= 3 and status in (429, 503) and buffer_attempt < 3:
                        logger.warning(
                            f"API Error {status}. Waiting for {self.buffer_time}s (attempt {buffer_attempt + 1}/3)..."
                        )
                        buffer_attempt += 1
                        time.sleep(self.buffer_time)
                        continue

                    if rotations_done >= max_rotations:
                        if status in (402, 429):
                            raise RateLimitError(raw_text=str(e)) from e
                        raise ServerUnreachableError(raw_text=str(e)) from e

                    logger.warning(f"API Error {status}. Rotating key immediately...")
                    self._rotate_key(30)
                    rotations_done += 1
                    attempt = 0
                    buffer_attempt = 0
                    continue

                if status == 401:
                    logger.warning(f"API Error {status}. Removing key from roster ({e})...")
                    if rotations_done >= max_rotations:
                        raise WrongConfigError(raw_text=str(e)) from e
                    self._rotate_key(-1)
                    rotations_done += 1
                    total_retries += 1
                    attempt = 0
                    continue

                raise e

        raise RateLimitError("All retry attempts exhausted across available API keys.")

    def _call_native_tools(
        self,
        messages: List[Dict],
        tools_schema: List[Dict],
        max_output_tokens: int,
        total_retries: int,
    ) -> AgentTurn:
        """Mode A: Standard API Tools."""
        raw_response = self.client.chat.completions.with_raw_response.create(
            model=self.model,
            messages=messages,
            tools=tools_schema,
            max_tokens=max_output_tokens,
        )
        logger.info(raw_response)

        response = raw_response.parse()
        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0
        choice = response.choices[0]
        msg = choice.message
        finish_reason = choice.finish_reason

        self._estimate_tokens_ratio(messages, input_tokens)

        logger.debug(f"RAW API MSG -> content: {repr(msg.content)} | tool_calls: {msg.tool_calls}")

        parsed_calls: List[ToolCall] = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                try:
                    args = (
                        json.loads(tc.function.arguments)
                        if isinstance(tc.function.arguments, str)
                        else tc.function.arguments
                    )
                    parsed_calls.append(
                        ToolCall(
                            id=tc.id,
                            name=tc.function.name,
                            arguments=args or {},
                            success=True,
                            error_msg="",
                        )
                    )
                except Exception as err:
                    parsed_calls.append(
                        ToolCall(
                            id=tc.id,
                            name=tc.function.name,
                            arguments={},
                            success=False,
                            error_msg=f"Invalid JSON arguments in native tool call: {err}",
                        )
                    )

        parsed_text = None
        extracted_tool_calls: List[ToolCall] = []
        if msg.content:
            parsed_text, extracted_tool_calls = self._text_tool_call_helper(
                msg.content,
                allow_fenced_python=not msg.tool_calls,
            )
        if extracted_tool_calls:
            if not msg.tool_calls:
                self.supports_native_tools = False
            parsed_calls.extend(extracted_tool_calls)

        final_text = parsed_text if parsed_text is not None else (msg.content or "")
        reasoning = getattr(msg, "reasoning", None) or getattr(msg, "reasoning_content", None) or ""
        if output_tokens > 10 and not parsed_calls and len(final_text.strip()) <= 5 and not reasoning:
            logger.warning(
                f"Provider swallowed native tool call on '{self.model}' "
                f"(output_tokens={output_tokens}, content={repr(msg.content)}). "
                "Switching to prompt fallback!"
            )
            self.supports_native_tools = False
            return self._call_prompt_fallback(messages, tools_schema, max_output_tokens, total_retries + 1)

        return AgentTurn(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            text=final_text,
            tool_calls=parsed_calls,
            retries=total_retries,
            finish_reason=finish_reason,
        )

    def _call_prompt_fallback(
        self,
        messages: List[Dict],
        tools_schema: List[Dict],
        max_output_tokens: int,
        total_retries: int,
    ) -> AgentTurn:
        """Mode B: Compatible with 100% of models (injects tools as plain text into the prompt)."""
        fallback_messages = self._convert_messages_for_fallback(messages, tools_schema)

        raw_response = self.client.chat.completions.with_raw_response.create(
            model=self.model,
            messages=fallback_messages,
            max_tokens=max_output_tokens,
            stop=["</tool_call>", "</function>", "</invoke>"],
        )
        logger.info(raw_response)

        response = raw_response.parse()
        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0
        choice = response.choices[0]
        raw_text = choice.message.content or ""
        finish_reason = choice.finish_reason

        self._estimate_tokens_ratio(fallback_messages, input_tokens)

        clean_text = ""
        parsed_calls: List[ToolCall] = []
        if raw_text:
            clean_text, parsed_calls = self._text_tool_call_helper(raw_text)

        return AgentTurn(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            text=clean_text if not parsed_calls else None,
            tool_calls=parsed_calls,
            retries=total_retries,
            finish_reason=finish_reason,
        )

    def _filter_final_answer(self, parsed_calls: List[ToolCall]) -> List[ToolCall]:
        """Si d'autres outils sont appelés en même temps que final_answer, exécute d'abord les autres outils."""
        if len(parsed_calls) > 1 and any(c.name == "final_answer" for c in parsed_calls):
            non_final = [c for c in parsed_calls if c.name != "final_answer"]
            if non_final:
                return non_final
        return parsed_calls

    def _text_tool_call_helper(self, raw_text: str, allow_fenced_python: bool = True) -> tuple[str, List[ToolCall]]:
        parsed_calls: List[ToolCall] = []
        clean_text = raw_text

        # 1. Priorité aux balises explicites <tool_call>...</tool_call> (avec ou sans balise fermante à cause du stop token)
        tag_pattern = re.compile(r"<tool_call>\s*(\{.*?\})\s*(?:</tool_call>|$)", re.DOTALL)
        tag_spans = []
        for match in tag_pattern.finditer(raw_text):
            try:
                obj = json.loads(match.group(1), strict=False)
                if isinstance(obj, dict):
                    if "function" in obj and isinstance(obj["function"], dict):
                        obj = obj["function"]
                    func_name = str(obj.get("name", "")).strip()
                    args = obj.get("arguments") or obj.get("parameters") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {"raw": args}
                    if func_name:
                        parsed_calls.append(
                            ToolCall(
                                id=f"call_{uuid.uuid4().hex[:8]}",
                                name=func_name,
                                arguments=args,
                                success=True,
                                error_msg="",
                            )
                        )
                        tag_spans.append(match.span())
            except json.JSONDecodeError:
                pass

        if parsed_calls:
            for start, end in reversed(tag_spans):
                clean_text = clean_text[:start] + clean_text[end:]
            clean_text = clean_text.strip()
            return clean_text, self._filter_final_answer(parsed_calls)

        # 2. Recherche générique d'objets JSON contenant "name" ou "function"
        decoder = json.JSONDecoder(strict=False)
        idx = 0
        spans_to_remove = []

        while idx < len(raw_text):
            brace_pos = raw_text.find("{", idx)
            if brace_pos == -1:
                break
            try:
                obj, end_pos = decoder.raw_decode(raw_text, brace_pos)
                if isinstance(obj, dict) and ("name" in obj or "function" in obj):
                    if "function" in obj and isinstance(obj["function"], dict):
                        obj = obj["function"]

                    func_name = str(obj.get("name", "")).strip()
                    args = obj.get("arguments") or obj.get("parameters") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {"raw": args}

                    if func_name:
                        parsed_calls.append(
                            ToolCall(
                                id=f"call_{uuid.uuid4().hex[:8]}",
                                name=func_name,
                                arguments=args,
                                success=True,
                                error_msg="",
                            )
                        )
                        spans_to_remove.append((brace_pos, end_pos))
                idx = end_pos
            except json.JSONDecodeError:
                idx = brace_pos + 1

        if parsed_calls:
            for start, end in reversed(spans_to_remove):
                clean_text = clean_text[:start] + clean_text[end:]
            clean_text = re.sub(r"</?(?:tool_call|invoke|function)[^>]*>", "", clean_text)
            clean_text = clean_text.replace("[TOOL_CALLS]", "").strip(" []\n\t;,")
            return clean_text, self._filter_final_answer(parsed_calls)

        # 3. Format Llama / XML <function=name>...</function>
        llama_pattern = re.compile(
            r"[<(]function=([a-zA-Z0-9_]+)[>)\s](.*?)(?:</function>|$)",
            re.DOTALL,
        )
        llama_matches = llama_pattern.findall(raw_text)
        if llama_matches:
            clean_text = llama_pattern.sub("", raw_text).strip()
            for func_name, body in llama_matches:
                func_name = func_name.strip()
                body = body.strip().lstrip(">").rstrip(")>").strip()
                args = {}
                if "=" in body:
                    attr_matches = re.findall(
                        r'([a-zA-Z_]\w*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'|([^\s,)>]+))',
                        body,
                    )
                    for key, val_dq, val_sq, val_raw in attr_matches:
                        val = val_dq or val_sq or val_raw
                        args[key] = val.replace("\\'", "'").replace('\\"', '"')

                parsed_calls.append(
                    ToolCall(
                        id=f"call_{uuid.uuid4().hex[:8]}",
                        name=func_name,
                        arguments=args,
                        success=True,
                        error_msg="",
                    )
                )
            return clean_text, self._filter_final_answer(parsed_calls)

        # 4. Blocs de code Python ```python ... ```
        if allow_fenced_python:
            fenced_pattern = re.compile(
                r"```(python|py)?[ \t]*\r?\n(.*?)```",
                re.DOTALL | re.IGNORECASE,
            )
            fenced_spans = []
            for match in fenced_pattern.finditer(raw_text):
                lang = (match.group(1) or "").strip().lower()
                code = match.group(2).strip()
                if not code:
                    continue
                if not lang:
                    try:
                        ast.parse(code)
                    except SyntaxError:
                        continue
                parsed_calls.append(
                    ToolCall(
                        id=f"call_{uuid.uuid4().hex[:8]}",
                        name="run_python_code",
                        arguments={"code": code},
                        success=True,
                        error_msg="",
                    )
                )
                fenced_spans.append(match.span())

            if parsed_calls:
                for start, end in reversed(fenced_spans):
                    clean_text = clean_text[:start] + clean_text[end:]
                clean_text = clean_text.strip()
                return clean_text, parsed_calls

        return clean_text, []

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
                calls_str = "\n".join(
                    [
                        f"<tool_call>\n{json.dumps({'name': c['function']['name'], 'arguments': json.loads(c['function']['arguments']) if isinstance(c['function']['arguments'], str) else c['function']['arguments']}, indent=2)}\n</tool_call>"
                        for c in m["tool_calls"]
                    ]
                )
                converted.append({"role": "assistant", "content": calls_str})
            else:
                converted.append({"role": m["role"], "content": m.get("content", "")})
        return converted

    def _estimate_tokens_ratio(self, messages: List[Dict], input_tokens: int) -> None:
        if input_tokens <= 0:
            return
        extra_tokens = 3 + (4 * len(messages))
        total_chat_len = sum(len(msg.get("content") or "") for msg in messages)
        effective_tokens = max(1, input_tokens - extra_tokens)
        self.char_to_token_ratio = max(1.5, total_chat_len / effective_tokens)

    def estimate_tokens(self, messages: List[Dict]) -> int:
        """Estime le nombre d'input tokens avant d'envoyer la requête à l'API."""
        extra_tokens = 3 + (4 * len(messages))
        total_chat_len = sum(len(msg.get("content") or "") for msg in messages)
        return extra_tokens + int(total_chat_len / self.char_to_token_ratio)
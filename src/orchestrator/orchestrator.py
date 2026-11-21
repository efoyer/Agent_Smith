from orchestrator.client import HttpLLMClient, KeyManager, ToolCallError, RateLimitError
from model import StepMetrics, SolutionOutput, SandboxConfig
from sandbox import SandboxSession
from textwrap import dedent
from enum import Enum
from AVAILABLE_TOOLS import build_session_tools
import threading
import _thread
from dataclasses import dataclass, field
from typing import List, Dict, Any
import traceback
import logging
import time
import json

logger = logging.getLogger(__name__)


class Agent(Enum):
    default = "default"
    mbpp = "mbpp"
    swebench = "swebench"


class Orchestrator:

    @dataclass
    class AgentResult:
        solved: bool = False
        messages: List[Dict[str, Any]] = field(default_factory=list)
        tool_logs: List[str] = field(default_factory=list)
        metric_logs: List[StepMetrics] = field(default_factory=list)
        final_output: str = ""

    class AgentLoopError(Exception):
        def __init__(self, message: str, raw_text: str = "") -> None:
            super().__init__(message)
            self.raw_text = raw_text

    class WatchdogTimer:
        def __init__(self, timeout_seconds: float, check_interval: float = 0.5):
            self.timeout = timeout_seconds
            self.interval = check_interval
            self.expired = False
            self._stop_event = threading.Event()
            self._thread = threading.Thread(target=self._watch, daemon=True)

        def _watch(self):
            start = time.monotonic()
            while not self._stop_event.is_set():
                if time.monotonic() - start >= (self.timeout * 0.98):
                    self.expired = True
                    _thread.interrupt_main()
                    break
                time.sleep(self.interval)

        def __enter__(self):
            self._thread.start()
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            self._stop_event.set()
            if exc_type is KeyboardInterrupt and self.expired:
                raise TimeoutError(f"Timeout de {self.timeout}s atteint.")

    def __init__(self) -> None:
        self.default_system_prompt = """Autonomous Python engineering agent. Solve the task correctly.
- Use tools to inspect, implement, and test.
- Diagnose failures and iterate until successful.
- Use only stdlib and authorized dependencies.
- Create ./output if absent; save generated files there.
- Submit via final_answer tool ONLY. No other final output."""

        self.mbpp_system_prompt = dedent("""\
            You are an autonomous MBPP Python coding agent.
            RULES:
1. NEVER output code directly as plain text. Every response MUST be a tool call.
2. Match exact function names, parameter order, and return types from the assertions.
3. Use Python stdlib only; include all necessary imports at the top.
4. First, call your testing tool (`run_tests` or `run_python_code`) to verify all assertions pass.
5. Once verified, you MUST call the `final_answer` tool with your raw Python code (no markdown backticks, no assertions, no explanations).""")

        self.swebench_system_prompt = dedent("""\
            You are an autonomous SWE-bench agent resolving a GitHub issue.
            RULES:
1. NEVER reply with plain text solutions. Every response MUST invoke a tool.
2. Inspect the repository, locate the root cause, and reproduce the bug first.
3. Apply a minimal in-place fix to tracked files only (never create `./output`).
4. Run unit tests to verify the fix and ensure zero regressions. Remove any temporary files.
5. To finish, you MUST call the `final_answer` tool with the final git diff.""")

    def run(
        self,
        agent: Agent,
        model_name: str,
        user_prompt: str,
        URL: str,
        mcp_command: str,
        max_iter: int = 10,
        max_input_tokens: int = 10000,
        max_output_tokens: int = 5000,
        timeout: float = 100.0,
        config_file_path: str = "config.json",
    ) -> SolutionOutput:

        start_time = time.perf_counter()

        with open(config_file_path, "r", encoding="utf-8") as f:
            provider = json.load(f).get(URL, "")

        key_manager = KeyManager(provider)
        system_prompt = getattr(self, f"{agent.value}_system_prompt", self.default_system_prompt)
        sbconfig = SandboxConfig()

        result = self.AgentResult()
        full_system_prompt = system_prompt
        error: Exception | None = None

        try:
            with self.WatchdogTimer(timeout_seconds=timeout, check_interval=0.5):
                with SandboxSession(sbconfig, mcp_command=mcp_command) as session:

                    tools_schema, available_tools = build_session_tools(session.client)
                    full_system_prompt = system_prompt + "\n\n" + session.manual
                    result.messages = [
                        {"role": "system", "content": full_system_prompt},
                        {"role": "user", "content": user_prompt},
                    ]

                    http_cli = HttpLLMClient(URL, key_manager, model_name)

                    remaining_out_budget = max_output_tokens
                    remaining_in_budget = max_input_tokens

                    for i in range(max_iter):
                        cumulative_in_tokens = max_input_tokens - remaining_in_budget

                        result.messages = self.truncate_messages_if_needed(
                            messages=result.messages,
                            cumulative_input_tokens=cumulative_in_tokens,
                            max_input_tokens=max_input_tokens,
                            char_to_token_ratio=http_cli.char_to_token_ratio,
                            keep_recent_messages=4,
                        )

                        if i == max_iter - 1:
                            warning_text = (
                                "URGENT WARNING: This is your FINAL iteration before the maximum iteration limit is reached. "
                                "Do NOT run any more searches, file reads, or exploratory tools. "
                                "You MUST call `final_answer` RIGHT NOW with your best complete solution "
                                "(for SWE-bench, call `final_answer(get_patch())`; for MBPP, call `final_answer` with your raw Python function code)."
                            )
                            if result.messages and result.messages[-1]["role"] == "user":
                                result.messages[-1]["content"] += f"\n\n{warning_text}"
                            else:
                                result.messages.append({"role": "user", "content": warning_text})

                        est_input_tokens = self.estimate_messages_tokens(
                            result.messages, http_cli.char_to_token_ratio
                        )
                        if est_input_tokens >= remaining_in_budget:
                            raise self.AgentLoopError(
                                f"Agent loop stopped before reaching max input tokens ({est_input_tokens} >= {remaining_in_budget})."
                            )
                        logger.debug(f"Remaining Output budget: {remaining_out_budget}")
                        if remaining_out_budget <= 0:
                            raise self.AgentLoopError(
                                f"Agent loop stopped: output token budget exhausted ({max_output_tokens})."
                            )

                        request_start = time.perf_counter_ns()
                        turn = http_cli.generate(result.messages, tools_schema, remaining_out_budget)
                        request_time = (time.perf_counter_ns() - request_start) / 1_000_000

                        logger.debug(turn)

                        raw_llm_log = turn.text or ""
                        if turn.tool_calls:
                            calls_repr = "\n".join(
                                f"{tc.name}({json.dumps(tc.arguments, ensure_ascii=False)})"
                                for tc in turn.tool_calls
                            )
                            raw_llm_log = f"{raw_llm_log}\n{calls_repr}".strip()

                        result.messages.append({
                            "role": "assistant",
                            "content": turn.text if turn.text else "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.name,
                                        "arguments": json.dumps(tc.arguments),
                                    },
                                }
                                for tc in turn.tool_calls
                            ],
                        })

                        remaining_in_budget -= turn.input_tokens
                        remaining_out_budget -= turn.output_tokens

                        current_step_metric = StepMetrics(
                            step=i + 1,
                            input_tokens=turn.input_tokens,
                            output_tokens=turn.output_tokens,
                            request_time_ms=request_time,
                            api_url=URL,
                            model_name=model_name,
                            llm_output=raw_llm_log,
                            sandbox_input="",
                            sandbox_output="",
                            retries=turn.retries,
                        )
                        result.metric_logs.append(current_step_metric)

                        if getattr(turn, "finish_reason", None) == "length":
                            result.messages.append({
                                "role": "user",
                                "content": (
                                    "ERROR: Your previous response was truncated because it hit the output token limit. "
                                    "Be much more concise and output only the required tool call."
                                ),
                            })
                            continue

                        if not turn.tool_calls and not result.solved:
                            if not http_cli.supports_native_tools:
                                result.messages.append({
                                    "role": "user",
                                    "content": (
                                        "ERROR: You did not call any tool. Do NOT write plain text or raw code.\n"
                                        "Reply ONLY with a valid tool call:\n"
                                        '<tool_call>{"name": "run_tests", "arguments": {...}}</tool_call>\n'
                                        "Or to submit your final code:\n"
                                        '<tool_call>{"name": "final_answer", "arguments": {"code": "..."}}</tool_call>'
                                    ),
                                })
                            else:
                                result.messages.append({
                                    "role": "user",
                                    "content": (
                                        "ERROR: You replied with plain text instead of calling a tool. "
                                        "You MUST call a tool to inspect/test, or call `final_answer` to submit."
                                    ),
                                })
                            continue

                        sb_inputs: List[str] = []
                        sb_outputs: List[str] = []

                        for tc in turn.tool_calls:
                            sandbox_res: Dict[str, Any] = {}
                            args = tc.arguments

                            if tc.success:
                                if isinstance(args, str):
                                    try:
                                        args = json.loads(args)
                                    except Exception:
                                        args = {"raw": args}

                                logger.info(f"Run tool '{tc.name}' with args:\n{args}\n")

                                is_direct_python = tc.name in ("python_code", "run_python_code", "run_code")
                                is_builtin_final = tc.name == "final_answer"
                                func = available_tools.get(tc.name)

                                if is_direct_python:
                                    code_to_run = args.get("code", "") if isinstance(args, dict) else str(args)
                                elif is_builtin_final:
                                    # Accepte final_answer(code="..."), final_answer(answer="...") ou le 1er arg
                                    if isinstance(args, dict):
                                        val = args.get("code") or args.get("answer") or args.get("patch") or (
                                            next(iter(args.values())) if args else ""
                                        )
                                    else:
                                        val = str(args)
                                    code_to_run = f"final_answer({repr(val)})"
                                else:
                                    args_kwargs = (
                                        ", ".join(f"{k}={repr(v)}" for k, v in args.items())
                                        if isinstance(args, dict)
                                        else ""
                                    )
                                    code_to_run = f"print({tc.name}({args_kwargs}))"

                                sb_inputs.append(code_to_run)

                                if is_direct_python or is_builtin_final or func is not None:
                                    sandbox_res = session.run(code=code_to_run)
                                    sb_outputs.append(str(sandbox_res))
                                else:
                                    sandbox_res = {
                                        "success": False,
                                        "error": f"Unknown tool '{tc.name}'",
                                        "output": "",
                                    }
                                    sb_outputs.append(json.dumps(sandbox_res))

                                payload = {}
                                if sandbox_res.get("output"):
                                    payload["output"] = sandbox_res["output"]
                                if sandbox_res.get("error"):
                                    payload["error"] = sandbox_res["error"]
                                if sandbox_res.get("stderr"):
                                    payload["stderr"] = sandbox_res["stderr"]
                                if "final_answer" in sandbox_res:
                                    payload["final_answer"] = "Final answer captured."

                                output = json.dumps(payload, ensure_ascii=False) if payload else "Executed successfully (no output)."
                                logger.debug(f"Sandbox response output: {output}")
                            else:
                                output = f"Format Error: {tc.error_msg}. Please use valid JSON format."
                                sb_outputs.append(output)

                            toolcall_log = {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": output,
                            }
                            result.messages.append(toolcall_log)
                            result.tool_logs.append(output)

                            if sandbox_res.get("success") and "final_answer" in sandbox_res:
                                result.solved = True
                                result.final_output = str(sandbox_res["final_answer"])
                                break

                        current_step_metric.sandbox_input = "\n".join(sb_inputs)
                        current_step_metric.sandbox_output = "\n".join(sb_outputs)

                        if result.solved:
                            break

                        if i == max_iter - 1:
                            raise self.AgentLoopError(f"Max iter reached ({max_iter}). Partial solution outputted.")

        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as e:
            if isinstance(e, TimeoutError):
                error = self.AgentLoopError(f"Timeout reached ({timeout}s). Partial solution will be outputted.")
            else:
                error = e
            logger.error(f"Agent loop stopped due to error: {traceback.format_exc()}")

        return self.generate_output(
            start_time=start_time,
            metric_logs=result.metric_logs,
            code=result.final_output,
            solved=result.solved,
            system_prompt=full_system_prompt,
            error=error,
            agent=agent,
        )

    def truncate_messages_if_needed(
        self,
        messages: List[Dict[str, Any]],
        cumulative_input_tokens: int,
        max_input_tokens: int,
        char_to_token_ratio: float,
        keep_recent_messages: int = 4,
    ) -> List[Dict[str, Any]]:
        """Compacts older tool outputs and drops oldest turns once 50% of total input token budget is spent."""
        if cumulative_input_tokens < (max_input_tokens * 0.5):
            return messages

        if len(messages) <= 2 + keep_recent_messages:
            return messages

        anchor = messages[:2]
        middle = messages[2:-keep_recent_messages]
        recent = messages[-keep_recent_messages:]

        compacted_middle = []
        for msg in middle:
            if msg.get("role") == "tool" and len(msg.get("content") or "") > 120:
                compacted_msg = dict(msg)
                compacted_msg["content"] = "[Previous tool output truncated to save context tokens]"
                compacted_middle.append(compacted_msg)
            else:
                compacted_middle.append(msg)

        compacted = anchor + compacted_middle + recent

        per_step_cap = int(max_input_tokens * 0.20)
        while (
            len(compacted) > 2 + keep_recent_messages
            and self.estimate_messages_tokens(compacted, char_to_token_ratio) > per_step_cap
        ):
            idx = 2
            if compacted[idx].get("role") == "assistant":
                compacted.pop(idx)
                while idx < len(compacted) - keep_recent_messages and compacted[idx].get("role") in ("tool", "user"):
                    compacted.pop(idx)
            else:
                compacted.pop(idx)

        return compacted

    def generate_output(
        self,
        start_time: float,
        metric_logs: List[StepMetrics],
        code: str,
        solved: bool,
        system_prompt: str,
        error: Exception | None,
        agent: Agent = Agent.default,
    ) -> SolutionOutput:

        total_time = time.perf_counter() - start_time

        return SolutionOutput(
            task_id="",
            benchmark=str(agent.value),
            success=solved,
            solution=code,
            iterations=len(metric_logs),
            total_requests=sum(1 + s.retries for s in metric_logs),
            total_input_tokens=sum(s.input_tokens for s in metric_logs),
            total_output_tokens=sum(s.output_tokens for s in metric_logs),
            total_time_seconds=total_time,
            steps=metric_logs,
            system_prompt=system_prompt,
            error=str(error) if error else None,
        )

    def estimate_messages_tokens(self, messages: list[dict], char_to_token_ratio: float) -> int:
        ratio = max(1.5, char_to_token_ratio)
        total = 3 + (4 * len(messages))
        for msg in messages:
            content = msg.get("content") or ""
            total += int(len(content) / ratio)
        return total
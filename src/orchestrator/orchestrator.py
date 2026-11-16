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
import re
import json

logger = logging.getLogger(__name__)

FINAL_ANSWER_RE = re.compile(r"<final_answer>(.*?)</final_answer>", re.DOTALL)
FORMAT_ERROR_MSG = (
    "Error: Invalid format. You must wrap your final code solution "
    "inside <final_answer>```python ... ```</final_answer> tags. "
    "Output only the tagged solution now."
)


class Agent(Enum):

    default = "default"
    mbpp = "mbpp"
    swe_bench = "swe_bench"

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
                if time.monotonic() - start >= self.timeout:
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

        self.swe_bench_system_prompt = dedent("""\
            You are an autonomous SWE-bench agent resolving a GitHub issue.
            RULES:
            1. NEVER reply with plain text solutions. Every response MUST invoke a tool.
            2. Inspect the repository, locate the root cause, and reproduce the bug first.
            3. Apply a minimal in-place fix to tracked files only (never create `./output`).
            4. Run unit tests to verify the fix and ensure zero regressions. Remove any temporary files.
            5. To finish, you MUST call the `final_answer` tool with the final git diff.""")


    def run(self,
            agent: Agent,
            model_name: str,
            user_prompt: str,
            URL: str,
            mcp_command: str,
            max_iter: int = 10,
            max_input_tokens: int = 10000,
            max_output_tokens: int = 5000,
            timeout: float = 100.0,
            config_file_path: str = "config.json"
            ) -> SolutionOutput | None:

        start_time = time.perf_counter()

        try:
            with open(config_file_path, "r", encoding="utf-8") as f:
                provider = json.load(f).get(URL, "")
        except (FileNotFoundError, PermissionError) as e:
            raise e

        key_manager = KeyManager(provider)
        system_prompt = getattr(self, f"{agent.value}_system_prompt", self.default_system_prompt)
        sbconfig = SandboxConfig()

        result = self.AgentResult()
        full_system_prompt = system_prompt
        solved = False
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

                    for i in range(max_iter):
                        request_start = time.perf_counter_ns()

                        turn = http_cli.generate(result.messages, tools_schema, remaining_out_budget)

                        logger.debug(turn)

                        request_time = (time.perf_counter_ns() - request_start) / 1000000

                        result.messages.append({
                            "role": "assistant",
                            "content": turn.text if turn else "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}
                                } for tc in turn.tool_calls
                            ]
                        })

                        logger.debug(f"Response:\n{result.messages[-1]['content']}\n\n")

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
                                    )
                                })
                            else:
                                result.messages.append({
                                    "role": "user",
                                    "content": (
                                        "ERROR: You replied with plain text instead of calling a tool. "
                                        "You MUST call `run_tests` to test your code, or call the `final_answer` tool "
                                        "passing your Python code in the `code` argument."
                                    )
                                })

                        current_step_metric = StepMetrics(
                            step=i + 1,
                            input_tokens= turn.input_tokens,
                            output_tokens=turn.output_tokens,
                            request_time_ms=request_time,
                            api_url=URL,
                            model_name=model_name,
                            llm_output=turn.text if turn.text else "",
                            sandbox_input="",
                            sandbox_output="",
                            retries=turn.retries
                        )
                        result.metric_logs.append(current_step_metric)

                        raw_sb_input = []
                        raw_sb_output = []
                        for tc in turn.tool_calls:
                            sandbox_res = {}
                            args = tc.arguments
                            if tc.success:
                                func = available_tools.get(tc.name)
                                if isinstance(args, str):
                                    try:
                                        args = json.loads(args)
                                    except Exception:
                                        args = {"raw": args}

                                logger.info(f"run tool '{tc.name}' with args:\n{args}\n")

                                if tc.name in ["python_code", "run_python_code", "run_code"]:
                                    code_to_run = args.get("code", "") if isinstance(args, dict) else str(args)
                                else:
                                    args_kwargs = ", ".join(f"{k}={repr(v)}" for k, v in args.items()) if isinstance(args, dict) else ""
                                    code_to_run = f"print({tc.name}({args_kwargs}))"

                                raw_sb_input.append(code_to_run)

                                if func:
                                    sandbox_res = session.run(code=code_to_run)
                                    raw_sb_output.append(sandbox_res)
                                else:
                                    sandbox_res = {"success": False, "error": f"Unknown {tc.name} tool", "output": ""}

                                sb_error = sandbox_res.get("error", "")
                                sb_output = sandbox_res.get("output", "")

                                payload = {}
                                if sb_output:
                                    payload["output"] = sb_output
                                if sb_error:
                                    payload["error"] = sb_error
                                output = json.dumps(payload) if payload else ""

                                logger.debug(f"Sanbox response output: {output}")
                            else:
                                output = f"Format Error: {tc.error_msg}. Please use valid JSON format."

                            toolcall_log = {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": output,
                            }
                            result.messages.append(toolcall_log)
                            result.tool_logs.append(output)

                            if tc.name == "run_python_code" and sandbox_res.get('success') == True and tc.arguments.get('code'):
                                if 'final_answer' in tc.arguments.get('code'):
                                    result.solved = True
                                    result.final_output = tc.arguments.get('code')
                            elif tc.name == "final_answer" and sandbox_res.get("success") == True:
                                result.solved = True
                                if isinstance(args, dict):
                                    raw_code = args.get("code") or args.get("solution") or args.get("answer") or ""
                                else:
                                    raw_code = str(args)
                                raw_code = re.sub(r"^```(?:python)?\n|\n```$", "", raw_code.strip())
                                result.final_output = raw_code

                        current_step_metric.sandbox_input = json.dumps(raw_sb_input)
                        current_step_metric.sandbox_output = json.dumps(raw_sb_output)

                        already_used_in = sum(m.input_tokens for m in result.metric_logs)
                        remaining_in_budget = max_input_tokens - already_used_in
                        already_used_out = sum(m.output_tokens for m in result.metric_logs)
                        remaining_out_budget = max_output_tokens - already_used_out

                        if remaining_in_budget <= turn.input_tokens*1.05 :
                            raise self.AgentLoopError(f"Agent loop stopped before reaching max input tokens ({already_used_in} >= {max_input_tokens}). Partial solution outputed.")
                        
                        avg_out_tokens = sum(m.output_tokens for m in result.metric_logs) / len([m.output_tokens for m in result.metric_logs])
                        if  remaining_out_budget < avg_out_tokens or remaining_out_budget <= 500:
                            raise self.AgentLoopError(f"Agent loop stopped before reaching max input tokens ({already_used_out + turn.output_tokens} >= {max_output_tokens}). Partial solution outputed.")

                        if result.solved:
                            break

                        if i == max_iter - 1:
                            raise self.AgentLoopError(f"Max iter reached ({max_iter}). Partial solution outputted.")

        except Exception as e:
            if isinstance(e, TimeoutError):
                error = self.AgentLoopError(f"Timeout reached ({timeout}s). Partial solution will be outputted.")
            else:
                error = e
            logger.error(f"Agent loop stopped due to error: {traceback.format_exc()}")

        finally:
            solution = self.generate_output(
                            start_time=start_time,
                            metric_logs=result.metric_logs,
                            code=result.final_output,
                            solved=result.solved,
                            system_prompt=full_system_prompt,
                            error=error,
                            agent=agent
                        )

            logger.debug(f"\n\n\n{solution}")
            return solution

    def generate_output(self, start_time: float,
                        metric_logs: List[StepMetrics],
                        code: str,
                        solved: bool,
                        system_prompt: str,
                        error: Exception | None,
                        agent: Agent = Agent.default,) -> SolutionOutput:

        total_time = time.perf_counter() - start_time

        solution = SolutionOutput(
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
        return solution

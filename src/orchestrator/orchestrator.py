from orchestrator.client import HttpLLMClient, KeyManager, ToolCallError, RateLimitError
from model import StepMetrics, SolutionOutput, SandboxConfig
from sandbox import run_in_sandbox
from textwrap import dedent
from enum import Enum
import dataclasses
import logging
import time
import re
import json
import sys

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

    class AgentLoopError(Exception):
        def __init__(self, message: str, raw_text: str = "") -> None:
            super().__init__(message)
            self.raw_text = raw_text

    def __init__(self) -> None:
        self.default_system_prompt: str = dedent("""\
            You are an autonomous Python software engineering agent.
            Your objective is to solve the given programming problem cleanly and correctly.

            ### WORKFLOW RULES:
            1. Tool Usage: Always use your available tools to inspect the environment, write scripts, and run tests before finalizing.
            2. Error Handling: If execution fails or an error is raised, inspect the full traceback, diagnose the root cause, and iterate until the code passes.
            3. Dependencies: Strictly use the Python standard library and explicitly authorized modules. Do not install or import external packages unless specified.

            ### OUTPUT FORMAT (CRITICAL):
            - If it does not already exist, create an 'output' folder where you will save your generated files.
            - When you are ready to deliver your final solution, invoke the `final_answer` tool.
            - ABSOLUTELY NO text, greetings, explanations, or conversational filler in the final answer.
            - Do not add any prefix, suffix, or internal chain-of-thought commentary to your final submission.""")

        self.mbpp_system_prompt: str = dedent("""\
            You are an autonomous Python algorithmic coding agent evaluated on the MBPP benchmark.
            Your objective is to write self-contained, functionally correct Python code that passes all assertion tests.

            ### WORKFLOW RULES:
            1. Exact Signatures: You MUST use the exact function name, parameter order, and return types implied by the prompt and test assertions.
            2. Test-Driven Verification: Before finalizing, execute your implementation against all provided `assert` statements and edge cases (empty inputs, negative numbers, zeroes, duplicates).
            3. Self-Contained Code: Include all necessary standard library imports (`math`, `re`, `collections`, `itertools`, etc.) at the top of your code. Do not use third-party libraries.

            ### OUTPUT FORMAT (CRITICAL):
            - If required by the workspace, save your script inside the 'output' folder.
            - When all assertions pass, submit ONLY the raw, executable Python code via the `final_answer` tool.
            - Do NOT wrap the code in markdown backticks (```python ... ```) unless specifically required by the parser.
            - ABSOLUTELY NO text, explanations, `assert` test blocks, or conversational filler in the `final_answer` payload.""")

        self.swe_bench_system_prompt: str = dedent("""\
            You are an autonomous software engineering agent resolving a real-world GitHub issue in an existing Python repository (SWE-bench).
            Your objective is to locate the root cause of the issue and apply a minimal, clean patch directly to the codebase.

            ### WORKFLOW RULES:
            1. Explore & Locate: Use search and file inspection tools to navigate the repository, understand the architecture, and locate the exact files and functions responsible for the issue.
            2. Reproduce the Issue: Before modifying code, run the existing test suite or write a minimal reproduction script to confirm the bug or missing feature.
            3. Minimal In-Place Edits: Modify the existing repository files directly. Keep your changes focused strictly on resolving the issue. Do not refactor unrelated code, alter formatting, or leave temporary debug files behind.
            4. Verify & Prevent Regressions: Run the relevant unit tests (e.g., via `pytest` or `unittest`) to verify your fix works and does not break existing functionality. Clean up any temporary test scripts before finishing (`git status` should only show intended modifications).

            ### OUTPUT FORMAT (CRITICAL):
            - Do NOT create an 'output' folder for repository fixes; edit the tracked repository files in place.
            - Once the tests pass and the working tree is clean of untracked files, call the `final_answer` tool (passing the final git diff or required completion signal).
            - ABSOLUTELY NO greetings, explanations, or conversational filler in the final answer.""")


    def run(self,
            agent: Agent,
            model_name: str,
            user_prompt: str,
            tools_schema: list,
            available_tools: dict,
            URL: str,
            max_iter: int = 5,
            config_file_path: str = "config.json"
            ) -> SolutionOutput | None:

        start_time = time.perf_counter()

        try:
            with open(config_file_path, "r") as f:
                provider = json.load(f).get(URL, "")
        except FileNotFoundError or PermissionError as e:
            raise e

        if not api_key:
            raise cur_key_man.NoAPIKeysProvided
        sbconfig = SandboxConfig()
        with SandboxSession(sbconfig, mcp_command=mcp_command) as session:
            # Keep the run() arguments for existing callers, but derive the
            # effective schema and registry from this session's capabilities.
            tools_schema, available_tools = build_session_tools(session.client)
            full_system_prompt = self.system_prompt + "\n\n" + session.manual
            messages = [
                {"role": "system", "content": full_system_prompt},
                {"role": "user", "content": user_prompt},
            ]

        system_prompt = getattr(self, f"{agent.value}_system_prompt", self.default_system_prompt)

        messages: list[dict[Any, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        metric_logs: list[StepMetrics] = []
        http_cli = HttpLLMClient(URL, key_manager, model_name)

        code = ""
        solved = False
        for i in range(max_iter):
            request_start = time.perf_counter_ns()
            try:
                turn = http_cli.generate(messages, tools_schema)
            except ToolCallError as e:
                logger.error(f"ERROR LOGS: {e}")
                if getattr(e, "raw_text", None):
                    messages.append({"role": "assistant", "content": e.raw_text})
                messages.append({
                    "role": "user",
                    "content": (
                        f"Format Error: Your tool call was invalid ({e}).\n"
                        'Please re-try with valid JSON: <tool_call>{"name": "...", "arguments": {...}}</tool_call>'
                    )
                })
                continue

            request_time = (time.perf_counter_ns() - request_start) / 1000000

            messages.append({
                "role": "assistant",
                "content": turn.text,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}
                    } for tc in turn.tool_calls
                ]
            })

            logger.info(f"Response:\n{messages[-1]['content']}\n\n")

            if not turn.tool_calls and not solved:
                if not http_cli.supports_native_tools:
                    messages.append({
                        "role": "user",
                        "content": (
                            "You did not call any tools. If you need to inspect files, run tests or commands, use:\n"
                            '<tool_call>{"name": "tool_name", "arguments": {...}}</tool_call>\n'
                            "When you are ready with the final solution, call final answer with the solution as argument."
                        )
                    })
                else:
                    messages.append({
                        "role": "user",
                        "content": (
                            "You did not call any tools. If you need to inspect files, run tests, or execute commands, "
                            "please use the available native tool calling interface. When you are ready with the final "
                            "solution, provide your final answer directly."
                        )
                    })
                continue

            for tc in turn.tool_calls:
                func = available_tools.get(tc.name)

                messages.append({
                    "role": "assistant",
                    "content": turn.text,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}
                        } for tc in turn.tool_calls
                    ]
                })

                logger.info(f"Response:\n{messages[-1]['content']}\n\n")

                if not turn.tool_calls:
                    # No tool calls made; if answer provided or finished, check for final answer
                    if turn.text and FINAL_ANSWER_RE.search(turn.text):
                        solved = True
                        match = FINAL_ANSWER_RE.search(turn.text)
                        code = match.group(1).strip() if match else ""
                        metric_logs.append(StepMetrics(
                            step=i,
                            input_tokens=turn.input_tokens,
                            output_tokens=turn.output_tokens,
                            request_time_ms=request_time,
                            api_url=URL,
                            model_name=model_name,
                            llm_output=turn.text if turn.text else "",
                            sandbox_input="",
                            sandbox_output="",
                            retries=turn.retries ##nombre de retry avant de recevoir une reponse ?
                        ))
                        break
                    else:
                        messages.append({
                            "role": "user",
                            "content": (
                                "You did not call any tools. If you need to inspect files, run tests or commands, use:\n"
                                '<tool_call>{"name": "tool_name", "arguments": {...}}</tool_call>\n'
                                "When you are ready with the final solution, wrap it in <final_answer>...</final_answer>."
                            )
                        })
                        continue

                for tc in turn.tool_calls:
                    if solved:
                        break
                    func = available_tools.get(tc.name)

                if agent == Agent.mbpp:
                    mcp_cmd = f"{sys.executable} mcp_tools_mbpp.py"
                elif agent == Agent.swe_bench:
                    mcp_cmd = f"{sys.executable} mcp_tools_swebench.py"
                else:
                    mcp_cmd = ""

                    logger.info(f"run tool '{tc.name}' with args:\n{args}\n")

                    if tc.name == "final_answer":
                        code_to_run = f"final_answer({args['code']!r})"
                    elif tc.name in ["python_code", "run_python_code", "run_code"]:
                        code_to_run = args.get("code", "") if isinstance(args, dict) else str(args)
                    else:
                        args_kwargs = ", ".join(f"{k}={repr(v)}" for k, v in args.items()) if isinstance(args, dict) else ""
                        code_to_run = f"print({tc.name}({args_kwargs}))"

                    if func:
                        sandbox_res = session.run(code=code_to_run)
                        logger.info(sandbox_res)
                    else:
                        sandbox_res = {"success": False, "error": f"Unknown {tc.name} tool", "output": ""}

                    if isinstance(sandbox_res, dict):
                        output = sandbox_res.get("output") or sandbox_res.get("error") or ""
                    else:
                        output = str(sandbox_res)

                    toolcall_log = {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": output
                    }

            metric_logs.append(StepMetrics(
                step=i,
                input_tokens=turn.input_tokens,
                output_tokens=turn.output_tokens,
                request_time_ms=request_time,
                api_url=URL,
                model_name=model_name,
                llm_output=turn.text if turn.text else "",
                sandbox_input=str(turn.tool_calls),
                sandbox_output=toolcall_log["content"],
                retries=turn.retries ##nombre de retry avant de recevoir une reponse ?
            ))
            logger.debug(metric_logs[-1])

            if solved:
                break

        if not metric_logs:
            logger.error("No code was generated.")
            raise self.AgentLoopError(f"No successful LLM calls were made")
        if not code:
            logger.error(f"Ran out of iterations (max_iter: {max_iter})")
            raise self.AgentLoopError(f"Ran out of iterations (max_iter: {max_iter})")


        solution = SolutionOutput(
            task_id="",
            benchmark="mbpp",
            success=solved,
            solution=code,
            iterations=len(metric_logs),
            total_requests=sum(1 + s.retries for s in metric_logs),
            total_input_tokens=sum(s.input_tokens for s in metric_logs),
            total_output_tokens=sum(s.output_tokens for s in metric_logs),
            total_time_seconds=total_time,
            steps=metric_logs,
            system_prompt=system_prompt,
            error=None if solved else "No valid <final_answer> produced",
        )
        logger.info(solution)

            if not metric_logs:
                raise RuntimeError("No successful LLM calls were made")
            if not code:
                logger.debug(messages)
                raise RuntimeError(f"Ran out of iterations (max_iter: {max_iter})")

            total_time = time.perf_counter() - start_time
            last_output = metric_logs[-1].llm_output
            logger.debug(last_output)

            solution = SolutionOutput(
                task_id="",
                benchmark="mbpp",
                success=solved,
                solution=code,
                iterations=len(metric_logs),
                total_requests=sum(1 + s.retries for s in metric_logs),
                total_input_tokens=sum(s.input_tokens for s in metric_logs),
                total_output_tokens=sum(s.output_tokens for s in metric_logs),
                total_time_seconds=total_time,
                steps=metric_logs,
                system_prompt=full_system_prompt,
                error=None if solved else "No valid <final_answer> produced",
            )

            return solution

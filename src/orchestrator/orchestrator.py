from orchestrator.client import HttpLLMClient, KeyManager, ToolCallError, RateLimitError
from model import StepMetrics, SolutionOutput, SandboxConfig
from sandbox import run_in_sandbox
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

    def __init__(self) -> None:
        self.default_system_prompt: str = """You are an autonomous Python software engineering agent.
            Your objective is to solve the given programming problem cleanly and correctly.

            ### WORKFLOW RULES:
            1. Tool Usage: Always use your available tools to inspect files, execute scripts, and run tests before finalizing.
            2. Error Handling: If execution fails or an error is raised, inspect the full traceback, diagnose the root cause, and iterate until the code passes.
            3. Dependencies: Strictly use the standard library and explicitly authorized modules. Do not import external packages unless specified.

            ### OUTPUT FORMAT (CRITICAL):
            - If it does not already exist, create an 'output' folder where you will create the files.
            - When you are ready to deliver your final solution, format your response EXACTLY as follows:
            <final_answer>
            ```python
            # Your complete, corrected code here

            ```
            </final_answer>
            ABSOLUTELY NO text, greetings, explanations, or conversational filler outside the <final_answer>...</final_answer> tags.
            Do not add any prefix, suffix, or internal chain-of-thought commentary in your final output.
            Ensure all code fences (```) and XML closing tags (</final_answer>) are properly closed."""

        self.mbpp_system_prompt: str = """You are an autonomous Python software engineering agent.
            Your objective is to solve the given programming problem cleanly and correctly.

            ### WORKFLOW RULES:
            1. Tool Usage: Always use your available tools to inspect files, execute scripts, and run tests before finalizing.
            2. Error Handling: If execution fails or an error is raised, inspect the full traceback, diagnose the root cause, and iterate until the code passes.
            3. Dependencies: Strictly use the standard library and explicitly authorized modules. Do not import external packages unless specified.

            ### OUTPUT FORMAT (CRITICAL):
            - If it does not already exist, create an 'output' folder where you will create the files.
            - When you are ready to deliver your final solution, format your response EXACTLY as follows:
            <final_answer>
            ```python
            # Your complete, corrected code here

            ```
            </final_answer>
            ABSOLUTELY NO text, greetings, explanations, or conversational filler outside the <final_answer>...</final_answer> tags.
            Do not add any prefix, suffix, or internal chain-of-thought commentary in your final output.
            Ensure all code fences (```) and XML closing tags (</final_answer>) are properly closed."""

        self.swe_bench_system_prompt: str = """You are an autonomous Python software engineering agent.
            Your objective is to solve the given programming problem cleanly and correctly.

            ### WORKFLOW RULES:
            1. Tool Usage: Always use your available tools to inspect files, execute scripts, and run tests before finalizing.
            2. Error Handling: If execution fails or an error is raised, inspect the full traceback, diagnose the root cause, and iterate until the code passes.
            3. Dependencies: Strictly use the standard library and explicitly authorized modules. Do not import external packages unless specified.

            ### OUTPUT FORMAT (CRITICAL):
            - If it does not already exist, create an 'output' folder where you will create the files.
            - When you are ready to deliver your final solution, format your response EXACTLY as follows:
            <final_answer>
            ```python
            # Your complete, corrected code here

            ```
            </final_answer>
            ABSOLUTELY NO text, greetings, explanations, or conversational filler outside the <final_answer>...</final_answer> tags.
            Do not add any prefix, suffix, or internal chain-of-thought commentary in your final output.
            Ensure all code fences (```) and XML closing tags (</final_answer>) are properly closed."""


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

        key_manager = KeyManager(provider)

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

            if not turn.tool_calls:
                messages.append({
                    "role": "user",
                    "content": (
                        "You did not call any tools. If you need to inspect files, run tests or commands, use:\n"
                        '<tool_call>{"name": "tool_name", "arguments": {...}}</tool_call>\n'
                        "When you are ready with the final solution, call final answer with the solution as argument."
                    )
                })
                continue

            for tc in turn.tool_calls:
                func = available_tools.get(tc.name)

                sbconfig = SandboxConfig()

                args = tc.arguments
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

                if agent == Agent.mbpp:
                    mcp_cmd = f"{sys.executable} mcp_tools_mbpp.py"
                elif agent == Agent.swe_bench:
                    mcp_cmd = f"{sys.executable} mcp_tools_swebench.py"
                else:
                    mcp_cmd = ""

                if func:
                    sandbox_res = run_in_sandbox(
                        code=code_to_run,
                        config=sbconfig,
                        mcp_command=mcp_cmd
                    )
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

                messages.append(toolcall_log)

                if tc.name == "final_answer":
                    solved = True
                    code = tc.arguments['code']
                    break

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

            if solved:
                break

        if not metric_logs and not solved:
            raise Exception(f"No successful LLM calls were made")
        if not code:
            raise Exception(f"Ran out of iterations (max_iter: {max_iter})")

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
            system_prompt=system_prompt,
            error=None if solved else "No valid <final_answer> produced",
        )

        return solution

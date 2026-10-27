from orchestrator.client import HttpLLMClient, KeyManager, ToolCallError
from model import StepMetrics, SolutionOutput, SandboxConfig
from sandbox import run_in_sandbox
import dataclasses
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


class Orchestrator:

    def __init__(self) -> None:
        self.system_prompt: str = """You are an autonomous Python software engineering agent.
            Your objective is to solve the given programming problem cleanly and correctly.

            ### WORKFLOW RULES:
            1. Tool Usage: Always use your available tools to inspect files, execute scripts, and run tests before finalizing.
            2. Error Handling: If execution fails or an error is raised, inspect the full traceback, diagnose the root cause, and iterate until the code passes.
            3. Dependencies: Strictly use the standard library and explicitly authorized modules. Do not import external packages unless specified.

            ### OUTPUT FORMAT (CRITICAL):
            - When you are ready to deliver your final solution, format your response EXACTLY as follows:
            <final_answer>
            ```python
            # Your complete, corrected code here

            ```
            </final_answer>
            ABSOLUTELY NO text, greetings, explanations, or conversational filler outside the <final_answer>...</final_answer> tags.
            Do not add any prefix, suffix, or internal chain-of-thought commentary in your final output.
            Ensure all code fences (```) and XML closing tags (</final_answer>) are properly closed."""


    def run(self, model_name: str,
            user_prompt: str,
            tools_schema: list,
            available_tools: dict,
            URL: str,
            iter: int = 2,
            ) -> SolutionOutput | None:
        start_time = time.perf_counter()

        provider = URL.removeprefix("https://").split(".")[0].upper()

        cur_key_man = KeyManager(provider)
        api_key = cur_key_man.get_key()

        if not api_key:
            raise cur_key_man.NoAPIKeysProvided

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        metric_logs: list[StepMetrics] = []
        http_cli = HttpLLMClient(URL, api_key, model_name)

        solved = False
        for i in range(iter):
            request_start = time.perf_counter_ns()

            try:
                turn = http_cli.generate(messages, tools_schema)
            except ToolCallError as e:
                messages.append({
                    "role": "tool",
                    "content": (
                        f"Invalid tool call: {e}\n"
                        "Retry using <tool_call> with valid JSON."
                    )
                })
                continue

            request_time = (request_start - time.perf_counter_ns()) / 1000

            # if not turn.tool_calls:
            #     return turn.text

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

            for tc in turn.tool_calls:
                func = available_tools.get(tc.name)

                sbconfig = SandboxConfig()

                args = tc.arguments
                if isinstance(args, str):
                    args = json.loads(args)

                print(f"\nTrying to run: \n'{args}'\n")

                output = run_in_sandbox(code=args['code'],
                                        config=sbconfig,
                                        mcp_command="python3 -m mcp_tools_mbpp") if func else f"Unknown {tc.name} tool"
                toolcall_log = {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": str(output)
                }

                messages.append(toolcall_log)

                print(f"Toolcall log: {toolcall_log}")

            metric_logs.append(StepMetrics(
                step=i,
                input_tokens=turn.input_tokens,
                output_tokens=turn.output_tokens,
                request_time_ms=request_time,
                api_url=URL,
                model_name=model_name,
                llm_output=turn.text if turn.text else "",
            ))


        if not metric_logs:
            logger.error("No successful LLM calls were made")
            return None

        total_time = time.perf_counter() - start_time
        last_output = metric_logs[-1].llm_output
        match = FINAL_ANSWER_RE.search(last_output)
        code = match.group(1).strip() if match else ""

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
            system_prompt=self.system_prompt,
            error=None if solved else "No valid <final_answer> produced",
        )

        with open("output.md", "w") as file:
            file.write(code)

        print("\n"*5)
        print("="*50)
        print(json.dumps(messages, indent=4))
        print("="*50)
        print("\n"*5)

        return solution

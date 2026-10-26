from orchestrator.client import HttpLLMClient, KeyManager
from model import StepMetrics, SolutionOutput, SandboxConfig
from sandbox import run_in_sandbox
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
        self.system_prompt: str = """You are an expert Python coding agent.

        Your task is to solve the given Python programming problem.

        Rules:

        Do not add any text before or after the <final_answer> block.

        Always close both the code block (```) and the </final_answer> tag.

        Use the provided tools to check for files or test the code before giving your final answer.

        If previous tool checks errors, check the traceback and correct the previous errors 
        """

    def run(self, model_name: str,
            user_prompt: str,
            tools_schema: list,
            available_tools: dict,
            URL: str,
            iter: int = 5,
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
            turn = http_cli.generate(messages, tools_schema)
            request_time = (start_time - time.perf_counter_ns()) / 1000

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
                ],
                "tool_calls_internal": turn.tool_calls
            })

            for tc in turn.tool_calls:
                func = available_tools.get(tc.name)

                sbconfig = SandboxConfig()

                output = run_in_sandbox(code=tc.arguments['code'],
                                        config=sbconfig) if func else f"Outil {tc.name} introuvable."

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": str(output)
                })

                print({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": str(output)
                })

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

        return solution

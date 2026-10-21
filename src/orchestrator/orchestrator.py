from orchestrator.client import HttpClient
from orchestrator.model import StepMetrics, SolutionOutput
import logging
import time
import re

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
        When you are ready to give your final solution, you MUST wrap it
         inside <final_answer> tags with a markdown python code block, exactly like this:

        <final_answer>
        ```python
        def example(x: int) -> int:
            return x * 2
        ```
        </final_answer>

        Rules:

        Do not add any text before or after the <final_answer> block.

        Always close both the code block (```) and the </final_answer> tag.
        """

    def run(self, model_name: str, user_prompt: str, URL: str, loops: int = 5) -> SolutionOutput | None:

        start_time = time.perf_counter()

        prompt = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        metric_logs: list[StepMetrics] = []
        http_cli = HttpClient()

        solved = False
        for i in range(loops):
            try:
                response = http_cli.post_request(URL, model_name, prompt)
                if not response:
                    logger.warning("Empty response at step %d", i)
                    continue
                llm_output = response['llm_output']
                response['step'] = i
                metric_logs.append(StepMetrics.model_validate(response))

                if FINAL_ANSWER_RE.search(llm_output):
                    prompt.append({"role": "assistant", "content": llm_output})
                    solved = True
                    break

                prompt.append({"role": "assistant", "content": llm_output})
                if i > 0:
                    prompt.append({"role": "user", "content": FORMAT_ERROR_MSG})

            except HttpClient.HttpClientError as e:
                logger.error("HTTP error: %s", e)
                raise
            except Exception as e:
                logger.error("Unexpected error at step %d: %s", i, e)

            if i < loops - 1:
                time.sleep(2)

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

from orchestrator.client import HttpClient
from orchestrator.model import StepMetrics
import time, re, pydantic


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

    def run(self, model_name: str, user_prompt: str, URL: str, loops: int = 5) -> None:

        prompt = [
            {"role": "system", "content": f"{self.system_prompt}"},
            {"role": "user", "content": """Given the following TreeNode definition:
                class TreeNode:
                    def __init__(self, val=0, left=None, right=None):
                        self.val = val
                        self.left = left
                        self.right = right

                Write a function `search_tree(root: TreeNode | None, x: int) -> bool`
                 that returns True if the value `x` is present in the binary tree, and False otherwise."""}
        ]

        metric_logs: list[StepMetrics] = []

        http_cli = HttpClient()

        i = 0
        while i < loops:
            try:
                response = http_cli.post_request(URL, model_name, prompt)
                if not response:
                    return
                llm_output = response['llm_output']
                response['step'] = i
                metric_logs.append(StepMetrics.model_validate(response))
                if not re.search(r"<final_answer>(.*?)</final_answer>", llm_output, re.DOTALL):
                    if i != 0:
                        prompt.append({"role": "user", "content": "Error: Invalid format. You must wrap your final code solution inside <final_answer>```python ... ```</final_answer> tags. Output only the tagged solution now."})
                else:
                    prompt.append({"role": "assistant", "content": llm_output})
                    break
                prompt.append({"role": "assistant", "content": llm_output})

            except Exception as e:
                print(e)

            i += 1
            time.sleep(2)
        final_answer = metric_logs[-1].model_dump()
        match = re.search(r"<final_answer>(.*?)</final_answer>", final_answer['llm_output'], re.DOTALL)
        code = match.group(1).strip() if match else None
        with open("output.md", "a") as file:
            file.write(code)

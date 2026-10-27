from orchestrator import Orchestrator
from AVAILABLE_TOOLS import AVAILABLE_TOOLS, TOOLS_SCHEMA

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Use the provided tool to run and debug a simple program to find n prime number"
    URL = "https://openrouter.ai/api/v1"

    orch = Orchestrator()

    print(f"Final Answer: {orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)}")

    # try:
    #     orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)
    # except Exception as e:
    #     print(e)

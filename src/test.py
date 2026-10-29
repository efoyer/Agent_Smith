from orchestrator import Orchestrator
from AVAILABLE_TOOLS import AVAILABLE_TOOLS, TOOLS_SCHEMA
import sys


if __name__ == "__main__":
    model = "gemma-4-26b-a4b-it"
    user_prompt = "Create a simple python function to find n prime numbers"
    URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    orch = Orchestrator()

    try:
        Final_Answer = orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL,
                                mcp_command=f"{sys.executable} mcp_tools_mbpp.py", max_iter=20)
    except Exception as e:
        print(e)

from orchestrator import Orchestrator
from AVAILABLE_TOOLS import AVAILABLE_TOOLS, TOOLS_SCHEMA

if __name__ == "__main__":
    model = "gemma-4-26b-a4b-it"
    user_prompt = "Create a simple python function to find n prime numbers"
    URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    orch = Orchestrator()

    Final_Answer = orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL, iter=20)
    
    # try:
    #     Final_Answer = orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL, iter=20)
    # except Exception as e:
    #     print(e)

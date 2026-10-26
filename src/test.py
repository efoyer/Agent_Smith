from orchestrator import Orchestrator

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Run a simple program to find prime numbers in python"
    URL = "https://openrouter.ai/api/v1"

    TOOLS_SCHEMA = [
        {
            "type": "function",
            "function": {
                "name": "python_code",
                "description": "Run the given code in a python sandbox",
                "parameters": {
                    "type": "string",
                    "required": ["code"],
                    "description": "code to be run in the sanbox"
                }
            }
        }
    ]

    def llm_print(s: str):
        print(f"\nLLM Says: {s}\n")
        return(len(s))

    AVAILABLE_TOOLS = {
        "python_code": "python_code"
    }

    orch = Orchestrator()

    print(f"Final Answer: {orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL).solution}")

    # try:
    #     orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)
    # except Exception as e:
    #     print(e)

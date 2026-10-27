from orchestrator import Orchestrator

if __name__ == "__main__":
    model = "gemma-4-26b-a4b-it"
    user_prompt = "Use the 'python_code' tool to run and debug a simple program to find n prime number"
    URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    TOOLS_SCHEMA = [
        {
            "type": "function",
            "function": {
                "name": "python_code",
                "description": "Run the given code in a python sandbox",
                "parameters": {
                    "type": "object",
                    "required": ["code"],
                    "properties": {
                        "code": {
                            "type": "string",
                            "description": "Python code to be run in the sandbox"
                        }
                    }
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

    print(f"Final Answer: {orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)}")

    # try:
    #     orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)
    # except Exception as e:
    #     print(e)

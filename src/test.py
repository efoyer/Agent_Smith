from orchestrator import Orchestrator

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Print a random sentence using the provided tools and"
    URL = "https://openrouter.ai/api/v1"

    TOOLS_SCHEMA = [
        {
            "type": "function",
            "function": {
                "name": "print",
                "description": "prints a string in the terminal",
                "parameters": {
                    "type": "string",
                    "required": ["s"],
                    "description": "String to be printed"
                }
            }
        }
    ]

    def llm_print(s: str):
        print(f"\nLLM Says: {s}\n")
        return(len(s))

    AVAILABLE_TOOLS = {
        "print": llm_print
    }

    orch = Orchestrator()

    orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)

    # try:
    #     orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)
    # except Exception as e:
    #     print(e)

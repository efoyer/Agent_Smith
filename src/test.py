from orchestrator import Orchestrator

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Écris une fonction `est_pair(n: int) -> bool` qui renvoie True si l'entier n est pair, et False sinon."
    URL = "https://openrouter.ai/api/v1/chat/completions"

    TOOLS_SCHEMA = [
        {
            "type": "function",
            "function": {
                "name": "final_answer",
                "description": "Stops the generation loops",
                "parameters": {
                    "type": "object",
                    "required": ["code"],
                    "description": "The code that answer the user prompt"
                }
            }
        }
    ]

    AVAILABLE_TOOLS = {
        "read_file": exit()
    }

    orch = Orchestrator()

    try:
        orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL)
    except Exception as e:
        print(e)

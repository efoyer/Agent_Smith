import shlex
import sys
from orchestrator import Orchestrator

def main() -> None:
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Ecris l'alphabet a l'envers"
    URL = "https://openrouter.ai/api/v1/chat/completions"

    TOOLS_SCHEMA = [
        # {
        #     "type": "function",
        #     "function": {
        #         "name": "final_answer",
        #         "description": "Stops the generation loops",
        #         "parameters": {
        #             "type": "object",
        #             "required": ["code"],
        #             "description": "The code that answer the user prompt"
        #         }
        #     }
        # }
    ]

    AVAILABLE_TOOLS = {
        # "read_file": some_function,  # TODO: add tool implementations
    }

    orch = Orchestrator()

    print(orch.run(model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL,
                   mcp_command=f"{shlex.quote(sys.executable)} mcp_tools_mbpp.py"))

if __name__ == "__main__":
    main()

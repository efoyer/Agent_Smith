import json
import sys
from orchestrator import Orchestrator, Agent
from AVAILABLE_TOOLS import AVAILABLE_TOOLS
import logging
import datetime

def main() -> None:

    log_dir_path = "agent_logs/"
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(f"{log_dir_path}agent_session_{datetime.datetime.now()}.log", mode="a"),  # 'a' pour append, 'w' pour écraser
            logging.StreamHandler(sys.stdout)                  # Pour afficher dans le terminal
        ]
    )

    model = "mistralai/mistral-nemo"
    #openrouter models: nvidia/nemotron-3.5-super-vl:free, mistralai/mistral-nemo, meta-llama/llama-3.1-8b-instruct
    #google models: gemma-4-26b-a4b-it
    #groq models: llama-3.1-8b-instant, openai/gpt-oss-20b

    user_prompt = """\
        Write a function to find the shared elements from the given two lists.

        Your code must pass the following assertions:
        assert similar_elements((3, 4, 5, 6), (5, 7, 4, 10)) == (4, 5)
        assert similar_elements((1, 2, 3, 4), (5, 4, 3, 7)) == (3, 4)
        assert similar_elements((11, 12, 14, 13), (17, 15, 14, 13)) == (13, 14)
        """



    mcp_command = "docker run --rm --init -i agent-smith-mcp:stdio python mcp_tools_mbpp.py"

    # URL = "https://generativelanguage.googleapis.com/v1beta/openai"
    URL = "https://openrouter.ai/api/v1"
    # URL = "https://api.groq.com/openai/v1" 

    with open("tools_definition.json", "r") as f: 
        TOOLS_SCHEMA = json.load(f)

    orch = Orchestrator()

    print(orch.run(Agent.mbpp, model, user_prompt, URL, mcp_command, max_iter=10, max_input_tokens=10000))

if __name__ == "__main__":
    main()

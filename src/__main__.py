import json
import sys
from orchestrator import Orchestrator, Agent
from AVAILABLE_TOOLS import AVAILABLE_TOOLS
import logging
import datetime

def main() -> None:

    log_dir_path = "agent_logs/"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(f"{log_dir_path}agent_session_{datetime.datetime.now()}.log", mode="a"),  # 'a' pour append, 'w' pour écraser
            logging.StreamHandler(sys.stdout)                  # Pour afficher dans le terminal
        ]
    )

    model = "meta-llama/llama-3.1-8b-instruct"
    #openrouter models: nvidia/nemotron-3.5-super-vl:free, mistralai/mistral-nemo, meta-llama/llama-3.1-8b-instruct
    #google models: gemma-4-26b-a4b-it

    user_prompt = "Use the XML <final_answer> tool with just 'hello' as the answer"

    # URL = "https://generativelanguage.googleapis.com/v1beta/openai"

    URL = "https://openrouter.ai/api/v1" 

    with open("tools_definition.json", "r") as f: 
        TOOLS_SCHEMA = json.load(f)

    orch = Orchestrator()

    print(orch.run(Agent.swe_bench, model, user_prompt, TOOLS_SCHEMA, AVAILABLE_TOOLS, URL, max_iter=10))

if __name__ == "__main__":
    main()

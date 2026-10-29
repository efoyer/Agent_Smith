from orchestrator import Orchestrator
from model import SolutionOutput
from AVAILABLE_TOOLS import AVAILABLE_TOOLS, TOOLS_SCHEMA
import json
import logging


# Configure la sortie console (stdout/stderr) et le niveau minimal
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Create a simple python function to find n prime numbers"
    URL = "https://openrouter.ai/api/v1/"

    orch = Orchestrator()

    # Final_Answer = orch.run(model,
    # user_prompt,
    # TOOLS_SCHEMA,
    # AVAILABLE_TOOLS,
    # URL,
    # "python3 -m mcp_tools_swebench",
    # max_iter=20)
    # with open("output.txt", "w+") as f:
    #     f.write(Final_Answer.model_dump_json(indent=2))

    try:
        Final_Answer = orch.run(model,
        user_prompt,
        TOOLS_SCHEMA,
        AVAILABLE_TOOLS,
        URL,
        "python3 -m mcp_tools_swebench",
        max_iter=20)
        with open("output.txt", "w+") as f:
            f.write(Final_Answer.model_dump_json(indent=2))
    except Exception as e:
        print(e)

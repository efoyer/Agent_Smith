from dotenv import load_dotenv
from orchestrator.client import KeyManager, HttpClient
from pydantic import BaseModel
from orchestrator import Orchestrator 
import json

if __name__ == "__main__":
    model = "meta-llama/llama-3.2-3b-instruct"
    user_prompt = "Écris une fonction `est_pair(n: int) -> bool` qui renvoie True si l'entier n est pair, et False sinon."
    URL = "https://openrouter.ai/api/v1/chat/completions"

    httpclient = HttpClient()

    orch = Orchestrator()

    orch.run(model, user_prompt, URL)

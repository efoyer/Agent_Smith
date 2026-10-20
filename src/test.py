import time
from dotenv import load_dotenv
import httpx

from orchestrator.client.key_manager import KeyManager

if __name__ == "__main__":
    load_dotenv()

    key_man = KeyManager("OPENROUTER")
    key = key_man.get_key()

    payload = {
        "model": "meta-llama/llama-3.2-3b-instruct",
        "messages": [
            {"role": "user", "content": "Racine carre de 25 ?"}
        ],
        "temperature": 0.0,
    }

    headers = {
        "Authorization": f"Bearer {key}",
    }

    debut = time.perf_counter()
    response = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=30.0,
    )
    duree_ms = (time.perf_counter() - debut) * 1000

    print(f"Status : {response.status_code}")
    print(f"Latence : {duree_ms:.2f} ms")

    if response.status_code == 200:
        data = response.json()
        print("Réponse :", data["choices"][0]["message"]["content"])
        print("Usage :", data.get("usage"))
    else:
        print("Erreur :", response.text)

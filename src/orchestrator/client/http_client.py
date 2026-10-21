import httpx
import logging
import time
from orchestrator.client import KeyManager

logger = logging.getLogger(__name__)


class HttpClient():

    class HttpClientError(Exception):
        def __init__(self, *args: object) -> None:
            super().__init__(*args)

    def __init__(self) -> None:
        self.provider = None
        self.key_manager = None
        self._client = httpx.Client(timeout=30.0)

    def create_body(self,
                    model_name: str,
                    query: list,
                    key_manager: KeyManager,
                    temperature: float = 0.2):

        if not key_manager:
            raise self.HttpClientError("No API key could be found")
        api_key = key_manager.get_key()
        if not api_key:
            raise self.HttpClientError(f"Could not find valid API keys for this provider ({key_manager.provider})")

        return {
            'header': {"Authorization": f"Bearer {api_key}"},
            'payload': {'model': model_name, 'messages': query, 'temperature': temperature},
            'api_key': api_key
        }

    def post_request(self,
                     URL: str,
                     model_name: str,
                     query: list) -> dict | None:

        cur_request_metric = {
            'model_name': model_name,
            'api_url': URL,
            'retries': 0,
        }

        provider = URL.removeprefix("https://").split(".")[0].upper()

        if self.provider != provider:
            self.provider = provider
            self.key_manager = KeyManager(provider)

        key_m = self.key_manager

        body = self.create_body(model_name, query, key_m)

        debut = time.perf_counter()

        response = self._client.post(
            URL,
            headers=body['header'],
            json=body['payload'],
        )
        cur_request_metric['request_time_ms'] = (time.perf_counter() - debut) * 1000

        if response.status_code == 200:
            data = response.json()
            usage = data.get('usage')

            content = data["choices"][0]["message"].get("content", "")

            cur_request_metric['llm_output'] = content if content else ""
            if usage:
                cur_request_metric['input_tokens'] = usage.get("prompt_tokens", 0)
                cur_request_metric['output_tokens'] = usage.get("completion_tokens", 0)

            return cur_request_metric

        elif response.status_code == 401:
            key_m.cd_key(body['api_key'], 30)
            cur_request_metric['retries'] += 1
            raise self.HttpClientError(response.text)

        logger.warning("API returned status %d: %s", response.status_code, response.text)
        return None

import httpx
import time
from orchestrator.client import KeyManager


class HttpClient():

    class HttpClientError(Exception):
        def __init__(self, *args: object) -> None:
            super().__init__(*args)

    def __init__(self) -> None:
        self.Metrics = {}
        self.provider = None
        self.key_manager = None

    def create_body(self,
                    model_name: str,
                    query: list,
                    key_manager: KeyManager,
                    temperature: float = 0.2):

        api_key = key_manager.get_key()
        if not api_key:
            raise self.HttpClientError(f"Could not find API valid keys for this provider ({key_manager.provider})")

        body = {
            'header': {"Authorization": f"Bearer {api_key}"},
            'payload': {'model': model_name, 'messages': query, 'temperature': temperature},
            'api': api_key
        }

        return body

    def post_request(self,
                     URL: str,
                     model_name: str,
                     query: list) -> dict | None:

        cur_request_metric = {}
        cur_request_metric['model_name'] = model_name
        cur_request_metric['api_url'] = URL

        provider = URL.strip("https://").split(".")[0].upper()

        if self.provider != provider:
            self.provider = provider
            self.key_manager = KeyManager(provider)

        key_m = self.key_manager

        body = self.create_body(model_name, query, key_m)

        debut = time.perf_counter()

        response = httpx.post(
            URL,
            headers=body['header'],
            json=body['payload'],
            timeout=30.0
        )
        cur_request_metric['request_time_ms'] = (time.perf_counter() - debut) * 1000

        if response.status_code == 200:
            data = response.json()
            usage = data.get('usage')

            content = data["choices"][0]["message"].get("content", "")
            tool_calls = data["choices"][0]["message"].get("tool_calls", "")

            cur_request_metric['llm_output'] = content if content else ""
            cur_request_metric['tool_calls'] = tool_calls if tool_calls else ""
            if usage:
                cur_request_metric['input_tokens'] = usage.get("prompt_tokens")
                cur_request_metric['output_tokens'] = usage.get("total_tokens")

            return (cur_request_metric)

        elif response.status_code == 401:
            key_m.cd_key(body['api'], 30)
            cur_request_metric['retries'] += 1
            raise self.HttpClientError(response.text)

        return None

import os
import time
import heapq
import logging
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

class KeyManager():

    class NoAPIKeysProvided(Exception):
        def __init__(self, *args: object) -> None:
            super().__init__(msg=f"AllKeysExhaustedError: All API keys have exceeded their rate limits. Please try again later.")

    class AllKeysExhaustedError(Exception):
        def __init__(self, *args: object) -> None:
            super().__init__(*args)

    def __init__(self, provider: str) -> None:
        self.provider = provider

        load_dotenv()
        api_keys = os.getenv(provider)
        if not api_keys:
            raise self.NoAPIKeysProvided(
                f"No API keys where found for this provider: {self.provider}")
        api_queue = []
        for key in api_keys.split(','):
            api_queue.append((time.time(), key.strip()))

        heapq.heapify(api_queue)
        self.api_queue = api_queue

    def get_key(self) -> str:
        if not self.api_queue:
            raise self.NoAPIKeysProvided
        if self.api_queue[0][0] > time.time():
            raise self.AllKeysExhaustedError()
        return self.api_queue[0][1]

    def cd_key(self, key: str, retry_after: float) -> None:
        i = 0
        for i, (_, k) in enumerate(self.api_queue):
            if k == key:
                if retry_after == -1:
                    if len(self.api_queue) < 2:
                        raise self.AllKeysExhaustedError()
                    self.api_queue.pop(i)
                    break
                self.api_queue[i] = (time.time() + retry_after, key)
                heapq.heapify(self.api_queue)
                logger.info(f"Permutting to the next API key")
                break

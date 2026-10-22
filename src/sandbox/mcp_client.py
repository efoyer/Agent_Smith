from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters
import asyncio
import threading
import shlex
import os

class MCPClient:
    def __init__(self, command: str):
        self.loop = asyncio.new_event_loop()
        self.thread = None
        self.session = None
        self.tools = {}
        self.command = command
        self._stop_event = None
        self._ready_event = asyncio.Event()

    def _start_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def start(self):
        self.thread = threading.Thread(target=self._start_loop, daemon=True)
        self.thread.start()

    async def _connect_async(self):
        command, *args = shlex.split(self.command)
        server_params = StdioServerParameters(command=command, args=args, env=dict(os.environ))
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                self.session = session
                await self.session.initialize()
                response = await self.session.list_tools()
                self._stop_event = asyncio.Event()
                for tool in response.tools:
                    self.tools[tool.name] = self._make_wrapper(tool.name)
                self._ready_event.set()
                await self._stop_event.wait()

    def _make_wrapper(self, tool_name):
        def wrapper(**kwargs):
            coroutine = self.session.call_tool(tool_name, arguments=kwargs)
            ftr = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
            result = ftr.result()
            cont = [item.text for item in result.content]
            res = "\n".join(cont)
            return res
        return wrapper

    def connect(self):
        self.start()
        asyncio.run_coroutine_threadsafe(self._connect_async(), self.loop)
        async def wait_ready():
            await self._ready_event.wait()
        ftr = asyncio.run_coroutine_threadsafe(wait_ready(), self.loop)
        ftr.result()

    def stop(self):
        if self._stop_event:
            self.loop.call_soon_threadsafe(self._stop_event.set)
        self.loop.call_soon_threadsafe(self.loop.stop)
        if self.thread and self.thread.is_alive():
            self.thread.join()
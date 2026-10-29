from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters
import asyncio
import threading
import shlex
import os
import json


def generate_manual(tools):
    sections = [
        "Available tools",
        "Call these functions directly from Python.",
        "Use keyword arguments and print results to observe them.",
    ]

    for tool in tools:
        sections.append(
            f"\nTool: {tool.name}\n"
            f"Description: {tool.description or 'No description provided.'}\n"
            "Parameters (JSON Schema):\n"
            f"{json.dumps(tool.inputSchema, indent=2, ensure_ascii=False)}"
        )

    sections.append(
        "\nSandbox function: final_answer(answer_string)\n"
        "Submit the final solution and terminate the task."
    )

    return "\n".join(sections)


class MCPClient:
    """Bridge between synchronous Python execution and asynchronous MCP servers.

    Runs an asyncio event loop inside a dedicated background daemon thread to manage
    stdio communication with an external Model Context Protocol (MCP) server.
    """
    def __init__(self, command: str):
        """Initializes the MCPClient instance.

        Args:
            command (str): Command line string used to launch the MCP server subprocess
                (e.g., ``python3 -m mcp_tools_swebench``).
        """
        self.loop = asyncio.new_event_loop()
        self.thread = None
        self.session = None
        self.tools = {}
        self.command = command
        self._stop_event = None
        self._ready_event = asyncio.Event()
        self.init_error = None

    def _start_loop(self):
        """Runs the asyncio event loop indefinitely within the dedicated background thread."""
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def start(self):
        """Spawns and starts the background daemon thread running the asyncio loop."""
        self.thread = threading.Thread(target=self._start_loop, daemon=True)
        self.thread.start()

    async def _connect_async(self):
        """Asynchronously establishes the stdio connection with the MCP server.

        Initializes the session, fetches available tools, generates synchronous wrapper
        functions for each tool, and waits until a stop signal is triggered.
        """
        try:
            command, *args = shlex.split(self.command)
            server_params = StdioServerParameters(command=command, args=args, env=dict(os.environ))
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    self.session = session
                    await self.session.initialize()
                    response = await self.session.list_tools()
                    self.manual = generate_manual(response.tools)
                    self._stop_event = asyncio.Event()
                    for tool in response.tools:
                        self.tools[tool.name] = self._make_wrapper(tool.name)
                    self._ready_event.set()
                    await self._stop_event.wait()
        except Exception as e:
            self.init_error = e
        finally:
            self._ready_event.set()

    def _make_wrapper(self, tool_name):
        """Creates a synchronous wrapper function for an asynchronous MCP tool call.

        Args:
            tool_name (str): The name of the target MCP tool to wrap.

        Returns:
            Callable[..., str]: A synchronous closure executing the async tool call
            thread-safely and returning the text result.
        """
        def wrapper(**kwargs):
            coroutine = self.session.call_tool(tool_name, arguments=kwargs)
            ftr = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
            try:
                result = ftr.result(timeout=30.0)
            except TimeoutError as e:
                raise TimeoutError(f"MCP tool '{tool_name}' call timed out after 30 seconds.")
            cont = [
                item.text if hasattr(item, "text") else f"[Content: {type(item).__name__}]"
                for item in result.content
            ]
            res = "\n".join(cont)
            return res
        return wrapper

    def connect(self):
        """Starts the background thread, initiates async connection, and blocks until ready."""
        self.start()
        self._connect_future = asyncio.run_coroutine_threadsafe(self._connect_async(), self.loop)
        async def wait_ready():
            await self._ready_event.wait()
        ftr = asyncio.run_coroutine_threadsafe(wait_ready(), self.loop)
        try:
            ftr.result(timeout=30.0)
        except TimeoutError as e:
            raise TimeoutError("MCP server connection timed out after 30 seconds.")
        if self.init_error:
            raise Exception(f"MCP connection failed: {self.init_error}")

    def stop(self):
        """Thread-safely stops the MCP session, shuts down the event loop, and joins thread."""
        if self._stop_event is not None:
            self.loop.call_soon_threadsafe(self._stop_event.set)
            if self._connect_future:
                try:
                    self._connect_future.result(timeout=5.0)
                except Exception as e:
                    print(f"Error while waiting for MCP connection to finish: {e}")
        self.loop.call_soon_threadsafe(self.loop.stop)
        if self.thread and self.thread.is_alive():
            self.thread.join()

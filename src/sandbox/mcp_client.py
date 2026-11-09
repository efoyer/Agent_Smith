"""Synchronous bridge to the asynchronous MCP SDK, outside the untrusted worker."""

import asyncio
import concurrent.futures
import json
import keyword
import os
import re
import shlex
import threading
from contextlib import AsyncExitStack
from datetime import timedelta
from urllib.parse import urlsplit

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamable_http_client
except ImportError as exc:
    raise ImportError(
        "MCP requires the Python MCP SDK (mcp<2) in the active interpreter. "
        "Run with the project's .venv/bin/python or install the project dependencies. "
        "The local src/mcp directory alone is not the SDK."
    ) from exc

from .security import WHITELIST
from .output import truncate_middle

MAX_TOOL_CHARS = 64_000
MCP_HELPERS = {
    "mcp_list_resources", "mcp_list_resource_templates", "mcp_read_resource",
    "mcp_list_prompts", "mcp_get_prompt",
}


def _error_detail(exc):
    """Preserve the useful transport error hidden in SDK exception groups."""
    nested = getattr(exc, "exceptions", None)
    if nested:
        return "; ".join(_error_detail(item) for item in nested)
    return f"{type(exc).__name__}: {exc}"


class MCPClient:
    """A dedicated asyncio loop, closed in the same task as its transports.

    The command or URL comes from the developer, never from generated code.
    Tools form a separate trust domain and may run tests.
    """

    def __init__(self, command=None, *, url=None, timeout=120.0):
        if bool(command) == bool(url):
            raise ValueError("Provide one MCP command or HTTP URL.")
        if url and (urlsplit(url).scheme not in {"http", "https"} or not urlsplit(url).hostname):
            raise ValueError("MCP HTTP URL must use http:// or https://.")
        self.command = command
        self.url = url
        self.timeout = timeout
        self.tools = {}
        self.loop = None
        self.thread = None
        self.session = None
        self._ready = threading.Event()
        self._stop_event = None
        self._task = None
        self._error = None
        self.capabilities = None

    async def _pages(self, method, field):
        items = []
        cursor = None
        seen = set()
        while True:
            response = await method(cursor=cursor) if cursor else await method()
            items.extend(getattr(response, field))
            cursor = response.nextCursor
            if not cursor:
                return items
            if cursor in seen:
                raise RuntimeError("MCP server repeated a pagination cursor.")
            seen.add(cursor)

    async def _lifecycle(self):
        self.loop = asyncio.get_running_loop()
        self._task = asyncio.current_task()
        self._stop_event = asyncio.Event()
        try:
            async with AsyncExitStack() as stack:
                if self.command:
                    parts = shlex.split(self.command)
                    if not parts:
                        raise ValueError("MCP command is empty.")
                    # TESTBED_PATH configure les serveurs. Les secrets API de
                    # l'agent ne sont pas transmis au serveur stdio
                    env = {key: os.environ[key] for key in
                           ("PATH", "LANG", "LC_ALL", "TESTBED_PATH",
                            "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG",
                            "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "XDG_RUNTIME_DIR")
                           if key in os.environ}
                    params = StdioServerParameters(command=parts[0], args=parts[1:], env=env)
                    streams = await stack.enter_async_context(stdio_client(params))
                else:
                    streams = await stack.enter_async_context(streamable_http_client(self.url))
                self.session = await stack.enter_async_context(
                    ClientSession(streams[0], streams[1], read_timeout_seconds=timedelta(seconds=self.timeout))
                )
                initialized = await self.session.initialize()
                self.capabilities = initialized.capabilities
                discovered = await self._pages(self.session.list_tools, "tools") if self.capabilities.tools else []
                reserved = WHITELIST | MCP_HELPERS | {"final_answer", "sandbox_manual", "getattr", "setattr", "open", "hasattr", "delattr"}
                for tool in discovered:
                    alias = tool.name
                    if not alias.isidentifier() or alias.startswith("_") or keyword.iskeyword(alias) or alias in reserved:
                        alias = "mcp_tool_" + re.sub(r"\W", "_", alias)
                    while alias in reserved or alias in self.tools:
                        alias += "_tool"
                    self.tools[alias] = tool
                self._ready.set()
                await self._stop_event.wait()
        except BaseException as exc:
            self._error = exc
        finally:
            self.session = None
            self._ready.set()

    def connect(self):
        if self.thread is not None:
            raise RuntimeError("MCP client has already been started.")
        def run_loop():
            try:
                asyncio.run(self._lifecycle())
            except BaseException as exc:
                self._error = exc
                self._ready.set()

        self.thread = threading.Thread(target=run_loop, daemon=True)
        self.thread.start()
        if not self._ready.wait(30):
            self.stop()
            raise TimeoutError("MCP connection timed out after 30 seconds.")
        if self._error is not None:
            self.stop()
            raise RuntimeError(f"MCP connection failed: {_error_detail(self._error)}")

    def _submit(self, coroutine):
        if self.session is None or self.loop is None or not self.thread.is_alive():
            coroutine.close()
            raise RuntimeError("MCP session is closed.")
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        try:
            return future.result(timeout=self.timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise TimeoutError(f"MCP request timed out after {self.timeout} seconds.") from None
        except BaseException:
            future.cancel()
            raise

    async def _tool_call(self, alias, args, kwargs):
        tool = self.tools[alias]
        properties = list(tool.inputSchema.get("properties", {}))
        if len(args) > len(properties):
            raise TypeError(f"Too many positional arguments for {alias}.")
        arguments = dict(zip(properties, args))
        if arguments.keys() & kwargs.keys():
            raise TypeError("Duplicate positional and keyword argument.")
        arguments.update(kwargs)
        result = await self.session.call_tool(tool.name, arguments=arguments)
        parts = [item.text if item.type == "text" else f"[MCP content: {item.type}]"
                 for item in result.content]
        text = "\n".join(parts)
        if result.structuredContent is not None:
            text += "\n" + json.dumps(result.structuredContent, ensure_ascii=False)
        text = truncate_middle(text, MAX_TOOL_CHARS,
                               notice="\n[MCP tool output truncated due to size limit]\n")
        if result.isError:
            raise RuntimeError(f"MCP tool '{tool.name}' failed: {text}")
        return text

    async def _helper_call(self, name, args, kwargs):
        # Les signatures explicites ci-dessous conservent les erreurs Python
        # ordinaires en cas d'arguments absents, inconnus ou en double
        async def list_resources():
            if not self.capabilities.resources:
                return []
            return [item.model_dump(mode="json") for item in await self._pages(self.session.list_resources, "resources")]

        async def list_templates():
            if not self.capabilities.resources:
                return []
            return [item.model_dump(mode="json") for item in await self._pages(self.session.list_resource_templates, "resourceTemplates")]

        async def read_resource(uri):
            return (await self.session.read_resource(uri)).model_dump(mode="json")

        async def list_prompts():
            if not self.capabilities.prompts:
                return []
            return [item.model_dump(mode="json") for item in await self._pages(self.session.list_prompts, "prompts")]

        async def get_prompt(name, arguments=None):
            return (await self.session.get_prompt(name, arguments)).model_dump(mode="json")

        handlers = {
            "mcp_list_resources": list_resources,
            "mcp_list_resource_templates": list_templates,
            "mcp_read_resource": read_resource,
            "mcp_list_prompts": list_prompts,
            "mcp_get_prompt": get_prompt,
        }
        result = await handlers[name](*args, **kwargs)
        if len(json.dumps(result, ensure_ascii=True)) > 200_000:
            raise ValueError("MCP resource/prompt response exceeds the size limit.")
        return result

    def dispatch(self, name, args, kwargs):
        # Le worker ne peut demander que les operations découvertes ou exposees
        if name in self.tools:
            return self._submit(self._tool_call(name, args, kwargs))
        if name in MCP_HELPERS:
            return self._submit(self._helper_call(name, args, kwargs))
        raise ValueError(f"Unknown MCP operation '{name}'.")

    def manual(self):
        lines = ["MCP tools (server descriptions and JSON schemas):"]
        for alias, tool in self.tools.items():
            lines.append(f"{alias}(**kwargs) [server name: {tool.name}]: {tool.description or ''}\n"
                         f"Parameters: {json.dumps(tool.inputSchema, ensure_ascii=False)}")
        lines.append(
            "Positional tool arguments follow the schema properties order; prefer keyword arguments.\n"
            "MCP calls have a separate 120s timeout and return text (64000 characters; "
            "on overflow, first 32000 and last 32000 characters plus a truncation marker).\n"
            "mcp_list_resources() -> list; mcp_list_resource_templates() -> list;\n"
            "mcp_read_resource(uri) -> dict; mcp_list_prompts() -> list;\n"
            "mcp_get_prompt(name, arguments=None) -> dict.\n"
            "Resource/prompt responses exceeding 200000 JSON characters raise an explicit error."
        )
        text = "\n".join(lines)
        if len(text) > 128_000:
            raise ValueError("MCP manual exceeds 128000 characters.")
        return text

    def stop(self):
        """Close even a partially initialized connection; repeated calls are safe."""
        if self.thread is None or not self.thread.is_alive():
            return
        if self.loop is not None and self._stop_event is not None:
            try:
                self.loop.call_soon_threadsafe(self._stop_event.set)
                self.thread.join(5)
                if self.thread.is_alive() and self._task is not None:
                    self.loop.call_soon_threadsafe(self._task.cancel)
                    self.thread.join(3)
            except RuntimeError:
                pass

"""Project CLI with a persistent REPL, stdio, or streamable HTTP."""

import argparse
import codeop
import json
import sys
from pathlib import Path

from pydantic import ValidationError
from model import SandboxConfig
from .executor import SandboxSession
from .security import validate_config


def load_config(config_path: str | None) -> SandboxConfig:
    if config_path is None:
        return validate_config(SandboxConfig())
    try:
        return validate_config(json.loads(Path(config_path).read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        raise ValueError(f"Cannot load sandbox configuration: {exc}") from exc


def _display(result):
    for key, stream in (("output", sys.stdout), ("stderr", sys.stderr)):
        if result.get(key):
            text = result[key]
            print(text, end="" if text.endswith("\n") else "\n", file=stream)
    if not result["success"]:
        print(f"Error: {result.get('error')}", file=sys.stderr)
    if "final_answer" in result:
        print(f"[Final Answer] {result['final_answer']}")


def run_cli(session):
    print("=== Python Sandbox REPL ===")
    print("Type 'exit' or 'quit', or press Ctrl+D to exit. End blocks with a blank line.")
    lines = []
    while not session.closed:
        try:
            line = input("... " if lines else ">>> ")
            if not lines and line.strip() in {"exit", "quit"}:
                break
            if not lines and not line.strip():
                continue
            lines.append(line)
            source = "\n".join(lines)
            try:
                complete = codeop.compile_command(source, symbol="exec")
            except (SyntaxError, ValueError, OverflowError):
                complete = True
            if complete is None or (len(lines) > 1 and line.strip()):
                continue
            lines.clear()
            _display(session.run(source))
        except EOFError:
            break
        except KeyboardInterrupt:
            print("\nClosing the sandbox.")
            break


def main():
    parser = argparse.ArgumentParser(description="Execute Python with a restricted sandbox policy.")
    parser.add_argument("config", nargs="?", help="Path to the JSON configuration.")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--mcp-stdio", help="Command launching a trusted MCP server (no shell).")
    transport.add_argument("--mcp-server", help="Streamable HTTP URL of a trusted MCP server.")
    parser.add_argument("--code", help="Execute one Python entry.")
    parser.add_argument("--manual", action="store_true", help="Print the dynamic sandbox manual.")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        with SandboxSession(config, args.mcp_stdio, mcp_server=args.mcp_server) as session:
            if args.manual:
                print(session.manual)
                return
            if args.code is not None:
                source = args.code
            elif not sys.stdin.isatty():
                source = sys.stdin.read()
            else:
                run_cli(session)
                return

            result = session.run(source)
            _display(result)

            if not result["success"]:
                raise SystemExit(1)

    except KeyboardInterrupt:
        print("\nSandbox interrupted.", file=sys.stderr)
        sys.exit(1)
    except (ValueError, RuntimeError, OSError, ImportError) as e:
        parser.exit(1, f"Error: {e}\n")


if __name__ == "__main__":
    main()

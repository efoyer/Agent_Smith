import argparse
import json
import sys
from pathlib import Path
from model import SandboxConfig
from .executor import run_in_sandbox, SandboxSession


def load_config(config_path: str | None) -> SandboxConfig:
    if not config_path:
        return SandboxConfig()
    path = Path(config_path)
    if not path.exists():
        print(f"Error: the configuration file '{config_path}' does not exist.", file=sys.stderr)
        sys.exit(1)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return SandboxConfig(**data)
    except Exception as e:
        print(f"Error while loading the JSON file: {e}", file=sys.stderr)
        sys.exit(1)


def run_cli(config: SandboxConfig, mcp_command: str | None = None):
    session = SandboxSession(config, mcp_command=mcp_command)
    print("=== Python Sandbox REPL ===")
    print("Type 'exit', 'quit', or press Ctrl+D to exit.\n")
    try:
        while True:

            user_input = input(">>> ")
            if user_input.strip() in ("exit", "quit"):
                print("Closing the Sandbox.")
                break

            if not user_input.strip():
                continue

            res = session.run(user_input)

            if res.get("output"):
                print(res["output"], end="" if res["output"].endswith("\n") else "\n")

            if not res["success"] and res.get("error"):
                print(f"[Erreur] {res['error']}", file=sys.stderr)

            if "final_answer" in res:
                print(f"[Final Answer] {res['final_answer']}")

    except (EOFError, KeyboardInterrupt):
        print("\nClosing the Sandbox.")

    finally:
        session.close()

def main():
    parser = argparse.ArgumentParser(description="Secure Python code executor in a sandbox.")
    parser.add_argument("config", nargs="?", type=str, help="Path to a JSON configuration file.")
    parser.add_argument("--mcp-stdio", type=str, help="Command to launch the MCP server in stdio mode.")
    parser.add_argument("--mcp-server", type=str, help="Command to launch the MCP server in HTTP mode.")
    parser.add_argument("--code", type=str, help="Python code to be executed directly.")

    args = parser.parse_args()
    config = load_config(args.config)

    mcp_cmd = args.mcp_stdio or args.mcp_server

    if args.code:
        res = run_in_sandbox(args.code, config, mcp_command=mcp_cmd)
        if res.get("output"):
            print(res["output"])
        if not res["success"]:
            print(f"Error: {res.get('error')}")
            sys.exit(1)
        sys.exit(0)

    run_cli(config, mcp_command=mcp_cmd)

if __name__ == "__main__":
    main()
"""Command-line entry point for SWE-bench tasks."""

import sys

from cli_common import run_agent_cli, solve_swebench


def main():
    return run_agent_cli("swebench", solve_swebench)


if __name__ == "__main__":
    sys.exit(main())

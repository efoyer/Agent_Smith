"""Command-line entry point for MBPP tasks."""

import sys

from cli_common import run_agent_cli, solve_mbpp


def main():
    return run_agent_cli("mbpp", solve_mbpp)


if __name__ == "__main__":
    sys.exit(main())

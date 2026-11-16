
import argparse
import shlex
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
import signal

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from AVAILABLE_TOOLS import AVAILABLE_TOOLS, TOOLS_SCHEMA
from orchestrator import Agent, Orchestrator


def parse_args():
    parser = argparse.ArgumentParser(
        description="Agent Smith CLI"
    )

    parser.add_argument(
        "--task-file",
        required=True,
        help="Chemin vers la tâche JSON"
    )

    parser.add_argument(
        "--output",
        required=True,
        help="Chemin vers le résultat JSON"
    )

    parser.add_argument(
        "--model-name",
        required=True,
        help="Nom du modèle LLM"
    )

    parser.add_argument(
        "--provider-url",
        required=True,
        help="URL du fournisseur LLM"
    )

    args = parser.parse_args()
    if not Path(args.task_file).is_file():
        parser.error(f"Fichier de tâche introuvable : {args.task_file}")
    return args


def run_task(task, model_name, provider_url, agent, command, max_iter, max_input_tokens, max_output_tokens, timeout):
    result = Orchestrator().run(
        agent=agent,
        model_name=model_name,
        user_prompt=(
            task.model_dump_json(indent=2)
            + "\nVerify the solution with the MCP tools before calling final_answer."
            + (" For SWE-bench, run the evaluation with run_tests() and "
               "submit final_answer(get_patch())." if agent == Agent.swe_bench else "")
        ),
        URL=provider_url,
        mcp_command=shlex.join(command),
        config_file_path=str(ROOT / "config.json"),
        max_iter=max_iter,
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
        timeout=timeout
    )
    if result is None:
        raise RuntimeError("The agent returned no result.")
    result.task_id = str(task.task_id) if agent == Agent.mbpp else task.instance_id
    result.benchmark = "mbpp" if agent == Agent.mbpp else "swebench"
    return result


def solve_mbpp(task, model_name, provider_url):
    return run_task(task, model_name, provider_url, Agent.mbpp, [
        sys.executable, str(ROOT / "mcp_tools_mbpp.py"),],
        max_iter=10, max_input_tokens=6000, max_output_tokens=1500,
        timeout=120
    )


def _clean_docker(container):
    cleanup = subprocess.run(
                ["docker", "rm", "-f", container],
                stdout=sys.stderr,
                timeout=20,
            )
    if cleanup.returncode:
        print(
            f"Could not remove container {container}",
            file=sys.stderr,
        )

def _stop_signal(signal_num, ctx):
    raise SystemExit(128 + signal_num)


def solve_swebench(task, model_name, provider_url):
    """Run our MCP server inside the image supplied with the task."""
    container = "agent-smith-" + uuid.uuid4().hex

    def docker(*args, input=None):
        subprocess.run(
            ["docker", *args],
            input=input,
            check=True,
            stdout=sys.stderr,
        )

    def write_container_file(path, content):
        docker(
            "exec", "-i", container,
            "python3", "-c",
            "import pathlib, sys; "
            "pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())",
            path,
            input=content,
        )

    signal.signal(signal.SIGINT, _stop_signal)
    signal.signal(signal.SIGTERM, _stop_signal)

    try:
        docker(
            "create",
            "--name", container,
            "--workdir", "/testbed",
            "--entrypoint", "sleep",
            task.docker_image,
            "infinity",
        )
        docker("start", container)
        docker(
            "exec", container,
            "python3", "-m", "venv",
            "/tmp/agent-smith-mcp",
        )
        python = "/tmp/agent-smith-mcp/bin/python"
        docker(
            "exec", container,
            python, "-m", "pip", "install", "mcp<2", "flake8>=7.4.1"
        )
        write_container_file(
            "/tmp/agent-smith-tools.py",
            (ROOT / "src/mcp_tools_swebench.py").read_bytes(),
        )
        write_container_file(
            "/tmp/agent-smith-eval.sh",
            task.eval_script.encode("utf-8"),
        )
        return run_task(
            task,
            model_name,
            provider_url,
            Agent.swe_bench,
            [
                "docker", "exec", "-i",
                "-e", "TESTBED_PATH=/testbed",
                container,
                python,
                "/tmp/agent-smith-tools.py",
            ],
            max_iter=30,
            max_input_tokens=300000,
            max_output_tokens=10000,
            timeout=900,
        )
    finally:
        _clean_docker(container=container)
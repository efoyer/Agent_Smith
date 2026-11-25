
import argparse
from datetime import datetime
import logging
import os
import shlex
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
import signal
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

TASK_TIMEOUT_SECONDS = {"mbpp": 120, "swebench": 900}
DOCKER_CLEANUP_TIMEOUT_SECONDS = 20
RESULT_WRITE_RESERVE_SECONDS = 2


def _remaining_time(deadline: float, stage: str) -> float:
    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        raise TimeoutError(f"Time budget exhausted before {stage}.")
    return remaining


def parse_args(argv=None):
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

    return parser.parse_args(argv)


def _configure_logging(benchmark: str, model_name: str, task: str):
    """Keep CLI diagnostics available even when the log directory is unwritable."""
    handlers = [logging.StreamHandler(sys.stderr)]
    try:
        log_directory = ROOT / "agent_logs" / benchmark / model_name / task
        log_directory.mkdir(parents=True, exist_ok=True)
        filename = f"agent_session_{datetime.now():%Y-%m-%d_%H-%M-%S_%f}.log"
        handlers.append(logging.FileHandler(log_directory / filename, encoding="utf-8"))
    except OSError as exc:
        print(f"Warning: could not create the session log: {exc}", file=sys.stderr)
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
        force=True,
    )


def run_agent_cli(benchmark, solver, argv=None) -> int:
    try:
        return _run_agent_cli(benchmark, solver, argv)
    except KeyboardInterrupt:
        print("Execution interrupted.", file=sys.stderr)
        return 130


def _run_agent_cli(benchmark, solver, argv=None) -> int:
    """Validate CLI input, report agent failures, and atomically save the result."""
    start_time = time.perf_counter()
    time_limit = TASK_TIMEOUT_SECONDS[benchmark]
    deadline = start_time + time_limit
    args = parse_args(argv)
    if args.model_name is None:
        args.model_name = "baidu/ernie-5.5-flash-preview:free"
    if args.provider_url is None:
        args.provider_url = "https://openrouter.ai/api/v1"
    try:
        from model import MBPPTaskInput, SWEBenchTaskInput, SolutionOutput
    except ImportError as exc:
        print(f"Error: could not load project dependencies: {exc}", file=sys.stderr)
        return 1

    task_model = MBPPTaskInput if benchmark == "mbpp" else SWEBenchTaskInput
    try:
        task = task_model.model_validate_json(
            Path(args.task_file).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Error: cannot load task '{args.task_file}': {exc}", file=sys.stderr)
        return 2

    output = Path(args.output)
    temporary_output = None
    try:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.is_dir():
                raise IsADirectoryError(f"Output path is a directory: {output}")
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=output.parent,
                prefix=f".{output.name}.", suffix=".tmp", delete=False,
            ) as file:
                temporary_output = Path(file.name)
        except (OSError, ValueError) as exc:
            print(f"Error: cannot prepare output '{output}': {exc}", file=sys.stderr)
            return 1

        try:
            result = solver(
                task=task,
                model_name=args.model_name,
                provider_url=args.provider_url,
                deadline=deadline,
            )
            if result is None:
                raise RuntimeError("The agent returned no result.")
        except Exception as exc:
            result = SolutionOutput(
                task_id=str(task.task_id) if benchmark == "mbpp" else task.instance_id,
                benchmark=benchmark,
                success=False,
                solution="",
                iterations=0,
                total_requests=0,
                total_input_tokens=0,
                total_output_tokens=0,
                total_time_seconds=time.perf_counter() - start_time,
                error=(f"Agent execution failed ({type(exc).__name__}): {exc}. "
                       "No agent result was recovered; per-step usage metrics are unavailable."),
            )

        try:
            # The solver's finally block has already completed Docker cleanup.
            result.total_time_seconds = time.perf_counter() - start_time
            if result.total_time_seconds >= time_limit:
                result.success = False
                message = f"Total execution time exceeded the {time_limit}-second limit."
                result.error = f"{result.error}\n{message}" if result.error else message
            temporary_output.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            os.replace(temporary_output, output)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            print(f"Error: cannot write result '{output}': {exc}", file=sys.stderr)
            return 1
        if not result.success:
            print(f"Error: {result.error or 'The agent did not solve the task.'}", file=sys.stderr)
            return 1
        return 0
    finally:
        if temporary_output is not None:
            try:
                temporary_output.unlink(missing_ok=True)
            except OSError as exc:
                print(f"Warning: could not remove temporary output: {exc}", file=sys.stderr)


def run_task(task, model_name, provider_url, agent, command, max_iter, max_input_tokens,
             max_output_tokens, timeout, *, deadline=None):
    from orchestrator import Agent, Orchestrator

    _configure_logging(str(agent), str(model_name), str(task.task_id) if agent == Agent.mbpp else task.instance_id)
    user_prompt = (
        task.model_dump_json(indent=2)
        + "\nVerify the solution with the MCP tools before calling final_answer."
        + (" For SWE-bench, run the evaluation with run_tests() and "
           "submit final_answer(get_patch())." if agent == Agent.swebench else "")
    )
    if deadline is not None:
        timeout = min(timeout, _remaining_time(deadline, "agent execution"))
    result = Orchestrator().run(
        agent=agent,
        model_name=model_name,
        user_prompt=user_prompt,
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


def solve_mbpp(task, model_name, provider_url, *, deadline=None):
    if deadline is None:
        deadline = time.perf_counter() + TASK_TIMEOUT_SECONDS["mbpp"]
    from orchestrator import Agent

    execution_deadline = deadline - RESULT_WRITE_RESERVE_SECONDS
    return run_task(task, model_name, provider_url, Agent.mbpp, [
        sys.executable, str(ROOT / "mcp_tools_mbpp.py"),],
        max_iter=10, max_input_tokens=6000, max_output_tokens=1500,
        timeout=_remaining_time(execution_deadline, "MBPP execution"),
        deadline=execution_deadline,
    )


def _clean_docker(container: str, *, timeout: float = DOCKER_CLEANUP_TIMEOUT_SECONDS) -> bool:
    """Remove a container without masking a task error or shutdown exception."""
    if timeout <= 0:
        print(f"Could not remove container {container}: no cleanup time remains.",
              file=sys.stderr)
        return False
    try:
        cleanup = subprocess.run(
            ["docker", "rm", "-f", container],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        print(f"Could not remove container {container}: Docker timed out after {timeout:g} seconds.",
              file=sys.stderr)
        return False
    except OSError as exc:
        print(f"Could not remove container {container}: {exc}", file=sys.stderr)
        return False

    if cleanup.returncode == 0:
        return True
    if f"No such container: {container}" in cleanup.stderr:
        return True
    detail = cleanup.stderr.strip() or cleanup.stdout.strip() or "No diagnostic output."
    print(f"Could not remove container {container} (exit code {cleanup.returncode}): {detail}",
          file=sys.stderr)
    return False

def _stop_signal(signal_num, ctx):
    raise SystemExit(128 + signal_num)


def solve_swebench(task, model_name, provider_url, *, deadline=None):
    """Run our MCP server inside the image supplied with the task."""
    if deadline is None:
        deadline = time.perf_counter() + TASK_TIMEOUT_SECONDS["swebench"]
    from orchestrator import Agent

    execution_deadline = (
        deadline - DOCKER_CLEANUP_TIMEOUT_SECONDS - RESULT_WRITE_RESERVE_SECONDS
    )
    container = "agent-smith-" + uuid.uuid4().hex

    def docker(*args, input=None):
        subprocess.run(
            ["docker", *args],
            input=input,
            check=True,
            stdout=sys.stderr,
            timeout=_remaining_time(execution_deadline, f"Docker {args[0]}"),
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
            Agent.swebench,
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
            timeout=_remaining_time(execution_deadline, "SWE-bench execution"),
            deadline=execution_deadline,
        )
    finally:
        cleanup_time = min(
            DOCKER_CLEANUP_TIMEOUT_SECONDS,
            max(0, deadline - time.perf_counter() - RESULT_WRITE_RESERVE_SECONDS),
        )
        _clean_docker(container=container, timeout=cleanup_time)

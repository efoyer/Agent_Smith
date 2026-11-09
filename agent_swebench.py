
from pathlib import Path

from cli_common import parse_args, solve_swebench
from model import SWEBenchTaskInput


def main():
    args = parse_args()

    task = SWEBenchTaskInput.model_validate_json(
        Path(args.task_file).read_text(encoding="utf-8")
    )

    result = solve_swebench(
        task=task,
        model_name=args.model_name,
        provider_url=args.provider_url,
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        result.model_dump_json(indent=2),
        encoding="utf-8"
    )


if __name__ == "__main__":
    main()


from pathlib import Path

from cli_common import parse_args, solve_swebench
from model import SWEBenchTaskInput


def main():
    args = parse_args()

    # 1. Charger la tâche
    task = SWEBenchTaskInput.model_validate_json(
        Path(args.task_file).read_text(encoding="utf-8")
    )

    # 2. Exécuter l'agent SWE-bench
    result = solve_swebench(
        task=task,
        model_name=args.model_name,
        provider_url=args.provider_url,
    )

    # 3. Sauvegarder le patch et les métriques
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    output.write_text(
        result.model_dump_json(indent=2),
        encoding="utf-8"
    )


if __name__ == "__main__":
    main()

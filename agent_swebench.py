
from pathlib import Path

from cli_common import parse_args, solve_swebench
from model import SWEBenchTaskInput

import sys
import logging
import datetime

log_dir_path = "agent_logs/"
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(f"{log_dir_path}agent_session_{datetime.datetime.now()}.log", mode="a"),  # 'a' pour append, 'w' pour écraser
        logging.StreamHandler(sys.stdout)                  # Pour afficher dans le terminal
    ]
)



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

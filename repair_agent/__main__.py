"""Command-line runner for individual cases and repeated comparisons."""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from .agent import Settings, run_case
from .inputs import DEFAULT_TASK, KNOWLEDGE_FILES, Case, build_messages, load_knowledge
from .tools import TOOL_RETURNS, TOOL_SCHEMAS
from .tracing import experiment_output, save_run

PROVIDER_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def main(argv: list[str] | None = None) -> int:
    # Read only the current project's file. Keep credentials out of Settings and traces.
    load_dotenv(Path(".env"), override=False, interpolate=False)
    parser = argparse.ArgumentParser(prog="python -m repair_agent", description=__doc__)
    parser.add_argument("cases", type=Path, nargs="+", help="Case JSON files")
    parser.add_argument("--knowledge", choices=[*KNOWLEDGE_FILES, "all"], default="baseline")
    parser.add_argument("--knowledge-dir", type=Path, default=Path("knowledge"))
    parser.add_argument("--task", default=DEFAULT_TASK)
    parser.add_argument(
        "--model",
        default=os.environ.get("REPAIR_MODEL"),
        help="Override REPAIR_MODEL from .env or the shell (provider:model)",
    )
    parser.add_argument("--temperature", type=float, help="Omit to use the provider default")
    parser.add_argument("--max-turns", type=int, default=20, help="Maximum model calls per run")
    parser.add_argument(
        "--repeat", type=int, default=1, help="Runs per case and knowledge configuration"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("runs"),
        help="Replace the previous experiment logs in this directory (default: runs)",
    )
    parser.add_argument("--mlflow", action="store_true", help="Also write local MLflow traces")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Print initial messages and tools without calling a model",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.max_turns < 1:
        parser.error("--repeat and --max-turns must be positive")
    if not args.preview:
        if not args.model:
            parser.error("set REPAIR_MODEL in .env, pass --model provider:model, or use --preview")
        key_name = PROVIDER_KEYS.get(args.model.partition(":")[0])
        if key_name and not os.getenv(key_name, "").strip():
            parser.error(f"set {key_name} in your local .env file or shell, or use --preview")

    # Snapshot all inputs once so an experiment cannot mix versions of a knowledge file.
    configurations = KNOWLEDGE_FILES if args.knowledge == "all" else [args.knowledge]
    try:
        cases = [Case.model_validate_json(path.read_bytes()) for path in args.cases]
        knowledge = {key: load_knowledge(args.knowledge_dir, key) for key in configurations}
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if args.preview:
        prompts = [
            {
                "case_id": case.case_id,
                "knowledge": name,
                "messages": build_messages(case, args.task, text),
            }
            for case in cases
            for name, text in knowledge.items()
        ]
        preview = {"prompts": prompts, "tools": TOOL_SCHEMAS, "returns": TOOL_RETURNS}
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return 0

    effort = os.getenv("REPAIR_EFFORT") if args.model.startswith("anthropic:") else None
    settings = Settings(args.model, args.temperature, args.max_turns, effort)
    failed = False
    try:
        with experiment_output(args.output, args.mlflow) as directory:
            print(f"Replacing experiment logs in {args.output} on completion", flush=True)
            for case in cases:
                for repetition in range(1, args.repeat + 1):
                    for name, text in knowledge.items():
                        run = run_case(
                            case, args.task, name, text, settings, repetition, args.mlflow
                        )
                        save_run(directory, run)
                        print(
                            case.case_id, name, repetition, run["run_id"], run["status"], flush=True
                        )
                        if "error" in run:
                            failed = True
                            print(run["error"])
                        else:
                            print(run["spans"][0]["outputs"]["answer"])
    except ImportError as exc:
        parser.error(f"Install the mlflow extra for --mlflow ({exc})")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

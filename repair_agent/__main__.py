"""Command-line runner for individual cases and repeated comparisons."""

import argparse
import json
import os
from itertools import product
from pathlib import Path

from dotenv import load_dotenv

from .agent import Settings, run_case
from .inputs import DEFAULT_TASK, KNOWLEDGE_FILES, Case, build_messages, load_knowledge
from .tools import TOOL_RETURNS, TOOL_SCHEMAS
from .tracing import experiment_output, save_run

PROVIDER_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def model_settings(args: argparse.Namespace) -> list[Settings]:
    """Resolve the model list once, keeping the legacy single-model format usable."""
    entries = args.model
    if not entries:
        configured = os.getenv("REPAIR_MODELS")
        if configured:
            entries = configured.split(",")
        elif legacy := os.getenv("REPAIR_MODEL"):
            entries = [legacy]
        else:
            return []
    settings = []
    for entry in entries:
        model, marker, level = entry.strip().partition("@")
        provider, _, name = model.partition(":")
        if not provider or not name or any(ch.isspace() for ch in model):
            raise ValueError("Expected provider:model or provider:model@effort in the model list")
        if marker and (
            provider != "anthropic"
            or level not in {"low", "medium", "high", "xhigh", "max", "disabled"}
        ):
            raise ValueError(
                "Use @low, @medium, @high, @xhigh, @max or @disabled only with Anthropic models"
            )
        effort = level or None
        if not marker and provider == "anthropic" and not os.getenv("REPAIR_MODELS"):
            effort = os.getenv("REPAIR_EFFORT") or None
        setting = Settings(model, args.temperature, args.max_turns, effort)
        if setting in settings:
            raise ValueError("Duplicate model and effort. Use --repeat for repetitions.")
        settings.append(setting)
    return settings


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
        action="append",
        help="Override the list with provider:model[@effort]. Repeat for multiple configurations.",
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
    try:
        models = model_settings(args)
    except ValueError as exc:
        parser.error(str(exc))
    if not args.preview:
        if not models:
            parser.error("set REPAIR_MODELS in .env, pass --model provider:model, or use --preview")
        for settings in models:
            key_name = PROVIDER_KEYS.get(settings.model.partition(":")[0])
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
        preview = {
            "models": [{"model": m.model, "effort": m.effort} for m in models],
            "executions": len(prompts) * len(models) * args.repeat,
            "prompts": prompts,
            "tools": TOOL_SCHEMAS,
            "returns": TOOL_RETURNS,
        }
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return 0

    failed = False
    try:
        with experiment_output(args.output, args.mlflow) as directory:
            print(f"Replacing experiment logs in {args.output} on completion", flush=True)
            for case, repetition, settings, (name, text) in product(
                cases, range(1, args.repeat + 1), models, knowledge.items()
            ):
                run = run_case(case, args.task, name, text, settings, repetition, args.mlflow)
                save_run(directory, run)
                print(
                    settings.model,
                    settings.effort or "default",
                    case.case_id,
                    name,
                    repetition,
                    run["run_id"],
                    run["status"],
                    flush=True,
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

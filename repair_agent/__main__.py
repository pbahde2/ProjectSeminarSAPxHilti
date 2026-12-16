"""Command-line runner for individual cases and repeated comparisons."""

import argparse
import json
import os
from itertools import product
from pathlib import Path

from dotenv import load_dotenv

from .agent import Settings, run_case
from .inputs import (
    CONFIGURATIONS,
    DEFAULT_INSTRUCTIONS,
    DEFAULT_TASK,
    KNOWLEDGE_FILES,
    Case,
    build_messages,
    load_knowledge,
    read_prompt,
)
from .scripted import is_scripted
from .tools import DEFAULT_TOOL_SET, TOOL_RETURNS, TOOL_SETS, tool_schemas
from .tracing import Experiment, configure_mlflow

PROVIDER_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
EFFORTS = {"low", "medium", "high", "xhigh", "max", "disabled"}


def parse_models(entries: list[str], temperature=None, max_turns=20) -> list[Settings]:
    settings = []
    for entry in entries:
        model, marker, level = entry.strip().partition("@")
        provider, _, name = model.partition(":")
        if not provider or not name or any(ch.isspace() for ch in model):
            raise ValueError("Expected provider:model or provider:model@effort in the model list")
        if marker and (provider != "anthropic" or level not in EFFORTS):
            raise ValueError(
                "Use @low, @medium, @high, @xhigh, @max or @disabled only with Anthropic models"
            )
        setting = Settings(model, temperature, max_turns, level or None)
        if setting in settings:
            raise ValueError("Duplicate model and effort. Use --repeat for repetitions.")
        settings.append(setting)
    return settings


def configured_models() -> list[str]:
    configured = os.getenv("REPAIR_MODELS")
    if configured:
        return configured.split(",")  # empty entries are rejected by parse_models
    if legacy := os.getenv("REPAIR_MODEL"):
        effort = os.getenv("REPAIR_EFFORT")
        return [f"{legacy}@{effort}" if effort and legacy.startswith("anthropic:") else legacy]
    return []


def missing_keys(models: list[Settings]) -> list[str]:
    missing = []
    for settings in models:
        if is_scripted(settings.model):
            continue
        key_name = PROVIDER_KEYS.get(settings.model.partition(":")[0])
        if key_name and not os.getenv(key_name, "").strip() and key_name not in missing:
            missing.append(key_name)
    return missing


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m repair_agent", description=__doc__)
    parser.add_argument("cases", type=Path, nargs="+", help="Case JSON files")
    parser.add_argument(
        "--knowledge",
        choices=[*CONFIGURATIONS, "all"],
        action="append",
        help="Knowledge configuration. Repeat for several, or use 'all' for the main four.",
    )
    parser.add_argument("--knowledge-dir", type=Path, default=Path("knowledge"))
    parser.add_argument("--task-file", type=Path, default=DEFAULT_TASK)
    parser.add_argument("--task", help="Task text. Overrides --task-file.")
    parser.add_argument(
        "--instructions",
        type=Path,
        default=DEFAULT_INSTRUCTIONS,
        help="Generic agent instructions (system prompt). Use --no-instructions for none.",
    )
    parser.add_argument("--no-instructions", action="store_true")
    parser.add_argument(
        "--model",
        action="append",
        help="provider:model[@effort]. Repeatable. scripted:reference and scripted:noisy "
        "are offline test doubles that produce synthetic runs.",
    )
    parser.add_argument(
        "--tools",
        choices=list(TOOL_SETS),
        default=DEFAULT_TOOL_SET,
        help="core: the seven activities of the subprocess (default). extended: plus three "
        "distractors (update notification, packaging confirmation, outbound delivery note).",
    )
    parser.add_argument("--temperature", type=float, help="Omit to use the provider default")
    parser.add_argument("--max-turns", type=int, default=20, help="Maximum model calls per run")
    parser.add_argument("--repeat", type=int, default=1, help="Runs per case and configuration")
    parser.add_argument("--output", type=Path, default=Path("runs"), help="Experiments root")
    parser.add_argument("--name", help="Short experiment name, added to the directory name")
    parser.add_argument("--mlflow", action="store_true", help="Also write local MLflow traces")
    parser.add_argument(
        "--preview", action="store_true", help="Print prompts and tools without calling a model"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Read only the current project's file. Keep credentials out of Settings and traces.
    load_dotenv(Path(".env"), override=False, interpolate=False)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.max_turns < 1:
        parser.error("--repeat and --max-turns must be positive")
    try:
        models = parse_models(args.model or configured_models(), args.temperature, args.max_turns)
    except ValueError as exc:
        parser.error(str(exc))
    if not args.preview:
        if not models:
            parser.error("set REPAIR_MODELS in .env, pass --model provider:model, or use --preview")
        if missing := missing_keys(models):
            parser.error(
                f"set {', '.join(missing)} in your local .env file or shell, or use --preview"
            )

    selected = args.knowledge or ["baseline"]
    configurations = list(
        dict.fromkeys(c for s in selected for c in (KNOWLEDGE_FILES if s == "all" else [s]))
    )
    # Snapshot all inputs once so an experiment cannot mix versions of a prompt or file.
    try:
        cases = [Case.model_validate_json(path.read_bytes()) for path in args.cases]
        knowledge = {key: load_knowledge(args.knowledge_dir, key) for key in configurations}
        task = args.task or read_prompt(args.task_file)
        instructions = "" if args.no_instructions else read_prompt(args.instructions)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if args.preview:
        prompts = [
            {
                "case_id": case.case_id,
                "knowledge": name,
                "messages": build_messages(case, task, text, instructions),
            }
            for case in cases
            for name, text in knowledge.items()
        ]
        preview = {
            "models": [{"model": m.model, "effort": m.effort} for m in models],
            "executions": len(prompts) * len(models) * args.repeat,
            "prompts": prompts,
            "tool_set": args.tools,
            "tools": tool_schemas(args.tools),
            "returns": {name: TOOL_RETURNS[name] for name in TOOL_SETS[args.tools]},
        }
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return 0

    try:
        if args.mlflow:
            configure_mlflow(args.output)
    except ImportError as exc:
        parser.error(f"Install the mlflow extra for --mlflow ({exc})")
    experiment = Experiment.create(
        args.output,
        {
            "cases": [c.case_id for c in cases],
            # Case data is needed later to check data-flow conformance of tool parameters.
            "case_data": {c.case_id: c.model_dump() for c in cases},
            "knowledge": configurations,
            "models": [{"model": m.model, "effort": m.effort} for m in models],
            "tool_set": args.tools,
            "tools": list(TOOL_SETS[args.tools]),
            "repeat": args.repeat,
            "max_turns": args.max_turns,
            "temperature": args.temperature,
            "task": task,
            "instructions": instructions,
            "knowledge_dir": str(args.knowledge_dir),
            "synthetic": all(is_scripted(m.model) for m in models),
            "runs_planned": len(cases) * len(models) * args.repeat * len(configurations),
        },
        args.name,
    )
    print(f"Experiment {experiment.id} in {experiment.directory}", flush=True)
    failed = False
    status = "finished"
    try:
        for case, repetition, settings, (name, text) in product(
            cases, range(1, args.repeat + 1), models, knowledge.items()
        ):
            run = run_case(
                case,
                task,
                name,
                text,
                settings,
                repetition,
                args.mlflow,
                instructions,
                experiment.id,
                tool_set=args.tools,
            )
            experiment.save_run(run)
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
    except KeyboardInterrupt:
        status = "interrupted"
        raise
    finally:
        if args.mlflow:
            import mlflow

            mlflow.flush_trace_async_logging()
        experiment.finish(status)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

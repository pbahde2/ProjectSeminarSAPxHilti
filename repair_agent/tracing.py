"""Traces per execution, experiment directories and business event logs.

Every invocation of the runner creates its own experiment directory, so earlier experiments
stay available for comparison (one "dataset" per experiment in the UI):

    runs/<experiment_id>/
        experiment.json   settings, prompts, cases and progress
        runs.csv          one row per execution
        events.csv        one row per tool attempt (business event log)
        traces/<run_id>.json   full span trace: agent, LLM turns and tool calls

Rows are appended after each execution, so an interrupted experiment keeps its finished runs.
"""

import csv
import json
import re
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .bpmn import activity_label

CASE_KEYS = (
    "case_id",
    "packaging",
    "order_type",
    "item_count",
    "packaging_required",
    "component_order",
)
RUN_KEYS = ("experiment_id", "run_id", *CASE_KEYS, "knowledge", "repetition", "model", "effort")

EVENT_COLUMNS = [
    *RUN_KEYS,
    "run_status",
    "event_index",
    "activity_id",
    "activity",
    "started_at",
    "finished_at",
    "duration_ms",
    "status",
    "turn",
    "tool_call_id",
    "tool",
    "inputs",
    "outputs",
    "error",
]
RUN_COLUMNS = [
    *RUN_KEYS,
    "temperature",
    "max_turns",
    "status",
    "started_at",
    "finished_at",
    "duration_ms",
    "llm_turns",
    "input_tokens",
    "output_tokens",
    "tool_attempts",
    "tool_errors",
    "rejected_turns",
    "activity_sequence",
    "tool_sequence",
    "error",
]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class Trace:
    """Span recorder for one execution. ``listener`` receives every finished span (live UI)."""

    def __init__(self, metadata: dict, use_mlflow: bool = False, listener=None):
        self.data = {"run_id": uuid4().hex, **metadata, "spans": []}
        self.use_mlflow = use_mlflow
        self.listener = listener

    @contextmanager
    def span(self, kind: str, name: str, inputs: dict | str | None, **attributes):
        entry = {"kind": kind, "name": name, "inputs": inputs, **attributes}
        self.data["spans"].append(entry)
        context = nullcontext()
        if self.use_mlflow:
            import mlflow

            context = mlflow.start_span(name=name, span_type=kind, attributes=attributes)

        with context as mirror:
            if mirror is not None:
                mirror.set_inputs(inputs)
                if kind == "AGENT":
                    self.data["mlflow_trace_id"] = mirror.trace_id
                    mlflow.update_current_trace(
                        tags={k: str(self.data.get(k)) for k in RUN_KEYS if k in self.data}
                    )
            entry["started_at"] = now()
            start = perf_counter()
            try:
                yield entry
                entry["status"] = "ok"
            except Exception as exc:
                entry["status"] = "error"
                entry["error"] = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                entry["duration_ms"] = round((perf_counter() - start) * 1000, 4)
                entry["finished_at"] = now()
                if mirror is not None and "outputs" in entry:
                    mirror.set_outputs(entry["outputs"])
                if self.listener is not None and kind != "AGENT":
                    self.listener(self.data, entry)


def llm_reply(outputs: dict | None) -> dict:
    """Text, reasoning and requested tool calls of a recorded chat model reply."""
    outputs = outputs or {}
    content = outputs.get("content")
    text, thinking = [], []
    if isinstance(content, str):
        text.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                text.append(block)
            elif block.get("type") == "text":
                text.append(block.get("text", ""))
            elif block.get("type") in ("thinking", "reasoning"):
                thinking.append(block.get("thinking") or block.get("reasoning") or "")
    reasoning = (outputs.get("additional_kwargs") or {}).get("reasoning_content")
    if reasoning:
        thinking.append(reasoning)
    calls = [
        {"name": c.get("name"), "args": c.get("args"), "id": c.get("id")}
        for c in (outputs.get("tool_calls") or []) + (outputs.get("invalid_tool_calls") or [])
    ]
    return {
        "text": "\n".join(t for t in text if t).strip(),
        "thinking": "\n".join(t for t in thinking if t).strip(),
        "calls": calls,
        "model": (outputs.get("response_metadata") or {}).get("model_name"),
    }


def business_events(run: dict):
    """Keep every tool attempt, including rejected arguments and unknown names."""
    tools = (s for s in run["spans"] if s["kind"] == "TOOL")
    for index, span in enumerate(tools, start=1):
        activity_id = span.get("activity_id", span["name"])
        yield {
            **{k: run.get(k) for k in RUN_KEYS},
            "run_status": run["status"],
            "event_index": index,
            "activity_id": activity_id,
            "activity": activity_label(activity_id),
            **{
                k: span.get(k)
                for k in (
                    "started_at",
                    "finished_at",
                    "duration_ms",
                    "status",
                    "turn",
                    "tool_call_id",
                )
            },
            "tool": span["name"],
            "inputs": json.dumps(span["inputs"], ensure_ascii=False),
            "outputs": json.dumps(span.get("outputs"), ensure_ascii=False),
            "error": span.get("error", ""),
        }


def run_summary(run: dict, events: list[dict]) -> dict:
    llm = [s for s in run["spans"] if s["kind"] == "LLM"]
    usage = [s.get("usage") or {} for s in llm]
    root = run["spans"][0] if run["spans"] else {}
    ok = [e for e in events if e["status"] == "ok"]
    return {
        **{k: run.get(k) for k in RUN_KEYS},
        "temperature": run.get("temperature"),
        "max_turns": run.get("max_turns"),
        "status": run["status"],
        "started_at": root.get("started_at"),
        "finished_at": root.get("finished_at"),
        "duration_ms": root.get("duration_ms"),
        "llm_turns": len(llm),
        "input_tokens": sum(u.get("input_tokens", 0) for u in usage),
        "output_tokens": sum(u.get("output_tokens", 0) for u in usage),
        "tool_attempts": len(events),
        "tool_errors": len(events) - len(ok),
        "rejected_turns": sum("rejection" in s for s in llm),
        "activity_sequence": json.dumps([e["activity_id"] for e in ok]),
        "tool_sequence": json.dumps([e["tool"] for e in ok]),
        "error": run.get("error", ""),
    }


def _append_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        if stream.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:40]


class Experiment:
    """One experiment directory. Create with :meth:`create`, then call :meth:`save_run`."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.id = self.directory.name

    @classmethod
    def create(cls, root: Path, meta: dict, name: str | None = None) -> "Experiment":
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = f"-{_slug(name)}" if name else ""
        directory = Path(root) / f"{stamp}{suffix}"
        while directory.exists():
            directory = directory.with_name(directory.name + "x")
        (directory / "traces").mkdir(parents=True)
        experiment = cls(directory)
        experiment.write_meta(
            {
                "experiment_id": experiment.id,
                "name": name or experiment.id,
                "schema": "v2",
                "created_at": now(),
                "status": "running",
                "runs_finished": 0,
                **meta,
            }
        )
        return experiment

    @property
    def meta_path(self) -> Path:
        return self.directory / "experiment.json"

    def read_meta(self) -> dict:
        return json.loads(self.meta_path.read_text(encoding="utf-8"))

    def write_meta(self, meta: dict) -> None:
        temporary = self.meta_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(self.meta_path)

    def save_run(self, run: dict) -> dict:
        path = self.directory / "traces" / f"{run['run_id']}.json"
        path.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        events = list(business_events(run))
        _append_csv(self.directory / "events.csv", EVENT_COLUMNS, events)
        summary = run_summary(run, events)
        # Keep runs with zero activities in the experiment denominator.
        _append_csv(self.directory / "runs.csv", RUN_COLUMNS, [summary])
        meta = self.read_meta()
        meta["runs_finished"] = meta.get("runs_finished", 0) + 1
        self.write_meta(meta)
        return summary

    def finish(self, status: str = "finished") -> None:
        meta = self.read_meta()
        meta["status"] = status
        meta["finished_at"] = now()
        self.write_meta(meta)


def configure_mlflow(root: Path) -> None:
    """Local SQLite tracking store shared by all experiments in ``root``."""
    import mlflow

    Path(root).mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(Path(root).resolve() / 'mlflow.db').as_posix()}")
    mlflow.set_experiment("repair-orders")

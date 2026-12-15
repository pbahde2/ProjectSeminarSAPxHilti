"""One local trace per execution, with optional mirroring to MLflow."""

import csv
import json
import re
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

RUN_KEYS = (
    "run_id",
    "case_id",
    "component_order",
    "packaging_required",
    "knowledge",
    "repetition",
    "model",
)
# Earlier event logs lack effort, so keep the original file identification keys.
TRACE_KEYS = (*RUN_KEYS, "effort")


def _previous_files(directory: Path) -> set[Path]:
    """Only replace this runner's logs, even if --output is a shared directory."""
    roster = directory / "runs.csv"
    events = directory / "events.csv"
    database = directory / "mlflow.db"
    files = set()
    for path, required in ((roster, "tool_sequence"), (events, "event_index")):
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {*RUN_KEYS, required}.issubset(reader.fieldnames or ()):
                raise ValueError(f"Refusing to overwrite an unrelated file: {path}")
            files.add(path)
            if path == roster:
                for row in reader:
                    run_id = row["run_id"]
                    if not re.fullmatch(r"[0-9a-f]{32}", run_id or ""):
                        raise ValueError(f"Invalid run ID in {roster}")
                    files.add(directory / f"{run_id}.json")
    if database.exists():
        if database.is_symlink() or not any(
            path.suffix == ".json"
            and path.is_file()
            and "mlflow_trace_id" in json.loads(path.read_bytes())
            for path in files
        ):
            raise ValueError(f"Refusing to overwrite an unrelated database: {database}")
        files.add(database)
    return files


@contextmanager
def experiment_output(directory: Path, use_mlflow: bool):
    """Publish one complete invocation, preserving the previous logs on interruption."""
    directory.mkdir(parents=True, exist_ok=True)
    previous = _previous_files(directory)
    with TemporaryDirectory(dir=directory, prefix=".pending-") as temp:
        pending = Path(temp)
        if use_mlflow:
            import mlflow

            mlflow.set_tracking_uri(f"sqlite:///{pending.resolve() / 'mlflow.db'}")
            mlflow.set_experiment("repair-orders")
        try:
            yield pending
        finally:
            if use_mlflow:
                mlflow.flush_trace_async_logging()
                mlflow.set_tracking_uri(f"sqlite:///{directory.resolve() / 'mlflow.db'}")

        if use_mlflow:
            # Keep the database file in place for readers with an open SQLite connection.
            database = directory / "mlflow.db"
            with (
                closing(sqlite3.connect(pending / "mlflow.db")) as source,
                closing(sqlite3.connect(database)) as destination,
            ):
                source.backup(destination)
            previous.discard(database)
        for path in pending.iterdir():
            if path.name == "mlflow.db":
                continue
            target = directory / path.name
            path.replace(target)
            previous.discard(target)
        for path in previous:
            path.unlink(missing_ok=True)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class Trace:
    def __init__(self, metadata: dict, use_mlflow: bool = False):
        self.data = {"run_id": uuid4().hex, **metadata, "spans": []}
        self.use_mlflow = use_mlflow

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
                    mlflow.update_current_trace(tags={k: str(self.data[k]) for k in TRACE_KEYS})
            entry["started_at"] = _now()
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
                entry["finished_at"] = _now()
                if mirror is not None and "outputs" in entry:
                    mirror.set_outputs(entry["outputs"])


EVENT_COLUMNS = [
    *TRACE_KEYS,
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


def business_events(run: dict):
    """Keep every tool attempt, including rejected arguments and unknown names."""
    tools = (s for s in run["spans"] if s["kind"] == "TOOL")
    for index, span in enumerate(tools, start=1):
        activity_id = span.get("activity_id", span["name"])
        yield {
            **{k: run[k] for k in TRACE_KEYS},
            "run_status": run["status"],
            "event_index": index,
            "activity_id": activity_id,
            "activity": activity_id.replace("_", " ").title().replace("Ams", "AMS"),
            **{
                k: span[k]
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


def _append_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        if stream.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)


def save_run(directory: Path, run: dict) -> None:
    path = directory / f"{run['run_id']}.json"
    path.write_text(json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    events = list(business_events(run))
    _append_csv(directory / "events.csv", EVENT_COLUMNS, events)
    # Keep runs with zero activities in the experiment denominator.
    summary = {
        **{
            k: run[k]
            for k in (
                *RUN_KEYS,
                "packaging",
                "order_type",
                "effort",
                "temperature",
                "max_turns",
                "status",
            )
        },
        "duration_ms": run["spans"][0].get("duration_ms"),
        "tool_attempts": len(events),
        "tool_errors": sum(e["status"] == "error" for e in events),
        "tool_sequence": json.dumps([e["tool"] for e in events if e["status"] == "ok"]),
        "error": run.get("error", ""),
    }
    _append_csv(directory / "runs.csv", list(summary), [summary])

"""Convert the first experiment (v1 tools, 1200 Haiku 5.5 runs) into a browsable dataset.

Source: ``analysis/legacy_v1/conformance_by_run.csv`` (the per-run result of the original
analysis). It holds the sequence of successfully executed activities per run but no timestamps,
no tool arguments and no traces. The converted dataset therefore

* uses synthetic timestamps (one second per activity) that only encode the order,
* has no D1-D3 data-flow checks (no recorded arguments) and no agent-level traces.

Run from the repository root:  python analysis/import_legacy.py
"""

import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "analysis" / "legacy_v1" / "conformance_by_run.csv"
TARGET = ROOT / "datasets" / "v1-haiku-5-5-legacy"

import sys

sys.path.insert(0, str(ROOT))
from repair_agent.bpmn import activity_label
from repair_agent.tracing import EVENT_COLUMNS, RUN_COLUMNS


def main() -> None:
    cases = {
        json.loads(p.read_text(encoding="utf-8"))["case_id"]: json.loads(
            p.read_text(encoding="utf-8")
        )
        for p in (ROOT / "cases" / "v1").glob("*.json")
    }
    with SOURCE.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    TARGET.mkdir(parents=True, exist_ok=True)
    origin = datetime(2026, 12, 1, tzinfo=UTC)
    runs, events = [], []
    for index, row in enumerate(rows):
        activities = [a for a in row["actual_sequence"].split(" > ") if a]
        start = origin + timedelta(minutes=index)
        case = cases[row["case_id"]]
        base = {
            "experiment_id": TARGET.name,
            "run_id": row["run_id"],
            "case_id": row["case_id"],
            "packaging": case["packaging"],
            "order_type": case["order_type"],
            "item_count": 1,
            "packaging_required": row["packaging_required"],
            "component_order": row["component_order"],
            "knowledge": row["knowledge"],
            "repetition": row["repetition"],
            "model": row["model"],
            "effort": row["effort"],
        }
        for n, activity in enumerate(activities, start=1):
            stamp = start + timedelta(seconds=n)
            events.append(
                {
                    **base,
                    "run_status": row["run_status"],
                    "event_index": n,
                    "activity_id": activity,
                    "activity": activity_label(activity),
                    "started_at": stamp.isoformat(),
                    "finished_at": stamp.isoformat(),
                    "duration_ms": "",
                    "status": "ok",
                    "turn": "",
                    "tool_call_id": "",
                    "tool": activity,
                    "inputs": "",
                    "outputs": "",
                    "error": "",
                }
            )
        runs.append(
            {
                **base,
                "status": row["run_status"],
                "started_at": start.isoformat(),
                "finished_at": (start + timedelta(seconds=len(activities) + 1)).isoformat(),
                "duration_ms": "",
                "tool_attempts": len(activities) + int(row["tool_errors"] or 0),
                "tool_errors": row["tool_errors"],
                "activity_sequence": json.dumps(activities),
                "tool_sequence": json.dumps(activities),
            }
        )
    for name, columns, data in (
        ("runs.csv", RUN_COLUMNS, runs),
        ("events.csv", EVENT_COLUMNS, events),
    ):
        with (TARGET / name).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
    meta = {
        "experiment_id": TARGET.name,
        "name": "v1 · Claude Haiku 5.5 · 20 cases × 4 knowledge × 3 efforts × 5 repetitions",
        "description": "Imported from the first experiment of the group (v1 tools without "
        "document references, one item per case). Timestamps are synthetic; no traces, no "
        "tool arguments, so no data-flow checks and no agent-level view.",
        "schema": "v1",
        "status": "finished",
        "synthetic_timestamps": True,
        "created_at": origin.isoformat(),
        "runs_finished": len(runs),
        "runs_planned": len(runs),
        "knowledge": ["baseline", "document", "bpmn", "atoms"],
        "models": sorted(
            ({"model": m, "effort": e} for m, e in {(r["model"], r["effort"]) for r in rows}),
            key=lambda x: x["effort"],
        ),
        "case_data": {},
    }
    (TARGET / "experiment.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(runs)} runs and {len(events)} events to {TARGET}")


if __name__ == "__main__":
    main()

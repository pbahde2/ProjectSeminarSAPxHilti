"""Process mining on agent event logs, modelled on SAP Signavio Process Intelligence views.

* Process Explorer: directly-follows graph with frequency and performance, conformance colouring.
* Variant Explorer: distinct activity sequences with frequency and conformance.
* Conformance: check rates, fitness and deviation categories against the BPMN reference model.
* Model overlay: per BPMN task and gateway statistics (for the bpmn-js diagram).
* Segment comparison: the same metrics side by side for two or more filter sets.

Two abstraction levels: ``business`` (tool activities, as a process owner sees them) and
``agent`` (LLM turns, tool attempts and errors from the traces: how the agent worked).
"""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from itertools import pairwise
from pathlib import Path
from statistics import mean, median

from . import bpmn, checks
from .bpmn import activity_label
from .inputs import ROOT

DATASET_ROOTS = [ROOT / "runs", ROOT / "datasets"]
MODEL_FILE = ROOT / "knowledge" / "model.bpmn"
START, END = "▶ Start", "■ End"
FILTER_FIELDS = (
    "run_id",
    "knowledge",
    "model",
    "effort",
    "case_id",
    "packaging_required",
    "component_order",
    "status",
    "conformant",
    "variant",
    "repetition",
)
INT_FIELDS = (
    "repetition",
    "item_count",
    "llm_turns",
    "input_tokens",
    "output_tokens",
    "tool_attempts",
    "tool_errors",
    "rejected_turns",
)


def _read_csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _ms(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() * 1000, 3)


def variant_id(activities: list[str] | tuple[str, ...]) -> str:
    return hashlib.sha1(" > ".join(activities).encode()).hexdigest()[:8]


@dataclass
class Dataset:
    id: str
    path: Path
    meta: dict
    runs: list[dict]
    events: dict = field(default_factory=dict)  # run_id -> list of events

    @property
    def synthetic_timestamps(self) -> bool:
        return bool(self.meta.get("synthetic_timestamps"))

    def trace(self, run_id: str) -> dict | None:
        path = self.path / "traces" / f"{run_id}.json"
        if not path.is_file() or not run_id.isalnum():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def run(self, run_id: str) -> dict | None:
        return next((r for r in self.runs if r["run_id"] == run_id), None)


def reference_model() -> bpmn.ProcessModel:
    return bpmn.load(MODEL_FILE)


def list_datasets(roots: list[Path] | None = None) -> list[dict]:
    found = []
    for root in roots or DATASET_ROOTS:
        if not root.is_dir():
            continue
        for directory in sorted(root.iterdir(), reverse=True):
            meta_path = directory / "experiment.json"
            if not meta_path.is_file():
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            found.append(
                {
                    "id": directory.name,
                    "name": meta.get("name", directory.name),
                    "root": root.name,
                    "schema": meta.get("schema", "v2"),
                    "status": meta.get("status"),
                    "created_at": meta.get("created_at"),
                    "runs_finished": meta.get("runs_finished"),
                    "runs_planned": meta.get("runs_planned"),
                    "knowledge": meta.get("knowledge", []),
                    "models": meta.get("models", []),
                    # Experiments before the switch registered all ten tools.
                    "tool_set": meta.get("tool_set", "extended"),
                    "synthetic": bool(meta.get("synthetic")),
                    "synthetic_timestamps": bool(meta.get("synthetic_timestamps")),
                    "description": meta.get("description", ""),
                }
            )
    return found


def find_dataset(dataset_id: str, roots: list[Path] | None = None) -> Path:
    for root in roots or DATASET_ROOTS:
        path = root / dataset_id
        if (path / "experiment.json").is_file() and path.resolve().parent == root.resolve():
            return path
    raise KeyError(dataset_id)


def load_dataset(dataset_id: str, roots: list[Path] | None = None) -> Dataset:
    return load_directory(find_dataset(dataset_id, roots))


def load_directory(path: Path) -> Dataset:
    """Load and evaluate one experiment directory (cached until its files change)."""
    path = Path(path)
    stamp = tuple(
        (p.stat().st_mtime, p.stat().st_size) if p.exists() else None
        for p in (path / "runs.csv", path / "events.csv", path / "experiment.json")
    )
    return _load(str(path), stamp)


@cache
def _load(path_text: str, stamp) -> Dataset:
    path = Path(path_text)
    meta = json.loads((path / "experiment.json").read_text(encoding="utf-8"))
    cases = meta.get("case_data", {})
    events = defaultdict(list)
    for event in _read_csv(path / "events.csv"):
        events[event["run_id"]].append(event)
    model = reference_model()
    runs = []
    for row in _read_csv(path / "runs.csv"):
        run = dict(row)
        for key in INT_FIELDS:
            run[key] = int(run[key]) if run.get(key) not in (None, "") else None
        run["duration_ms"] = float(run["duration_ms"]) if run.get("duration_ms") else None
        run["packaging_required"] = checks._flag(run["packaging_required"])
        run["component_order"] = checks._flag(run["component_order"])
        run["effort"] = run.get("effort") or "default"
        attempts = sorted(events.get(run["run_id"], []), key=lambda e: int(e["event_index"]))
        result = checks.evaluate(run, attempts, model, cases.get(run["case_id"]))
        run.update(
            {
                "checks": result["checks"],
                "failed_checks": result["failed_checks"],
                "fitness": result["fitness"],
                "model_fitness": result["model_fitness"],
                "deviations": result["deviations"],
                "expected": result["expected"],
                "activities": result["actual"],
                "conformant": result["checks"]["O1"],
                "variant": variant_id(result["actual"]),
                "synthetic": run["model"].startswith("scripted:"),
                "tokens": (run.get("input_tokens") or 0) + (run.get("output_tokens") or 0),
            }
        )
        runs.append(run)
    return Dataset(path.name, path, meta, runs, dict(events))


# --- Filtering ------------------------------------------------------------------------------


def apply_filters(runs: list[dict], filters: dict | None) -> list[dict]:
    if not filters:
        return runs
    selected = []
    for run in runs:
        keep = True
        for key, allowed in filters.items():
            if key not in FILTER_FIELDS or not allowed:
                continue
            values = {str(v).lower() for v in (allowed if isinstance(allowed, list) else [allowed])}
            if str(run.get(key)).lower() not in values:
                keep = False
                break
        if keep:
            selected.append(run)
    return selected


def filter_options(dataset: Dataset) -> dict:
    options = {}
    for key in FILTER_FIELDS:
        if key == "variant":
            continue
        values = sorted({str(r.get(key)) for r in dataset.runs}, key=_natural)
        options[key] = values
    return options


def _natural(value: str):
    order = {"baseline": 0, "document": 1, "bpmn": 2, "atoms": 3, "bpmn_raw": 4}
    return (order.get(value, 9), value)


# --- KPIs and checks ------------------------------------------------------------------------


def check_rates(runs: list[dict]) -> dict:
    rates = {}
    for key, title in checks.CHECKS.items():
        eligible = [r["checks"][key] for r in runs if r["checks"].get(key) is not None]
        passed = sum(eligible)
        rates[key] = {
            "title": title,
            "passed": passed,
            "applicable": len(eligible),
            "rate": round(100 * passed / len(eligible), 1) if eligible else None,
        }
    return rates


def kpis(runs: list[dict], synthetic_timestamps: bool = False) -> dict:
    if not runs:
        return {"cases": 0}
    durations = [r["duration_ms"] for r in runs if r["duration_ms"] is not None]
    statuses = Counter(r["status"] for r in runs)
    return {
        "cases": len(runs),
        "conformance_rate": round(100 * sum(bool(r["conformant"]) for r in runs) / len(runs), 1),
        "avg_fitness": round(mean(r["fitness"] for r in runs), 3),
        "avg_activities": round(mean(len(r["activities"]) for r in runs), 2),
        "variants": len({r["variant"] for r in runs}),
        "avg_duration_ms": None
        if synthetic_timestamps or not durations
        else round(mean(durations), 1),
        "median_duration_ms": None
        if synthetic_timestamps or not durations
        else round(median(durations), 1),
        "avg_llm_turns": _avg(r.get("llm_turns") for r in runs),
        "avg_tokens": _avg(r.get("tokens") for r in runs if r.get("llm_turns")),
        "runs_with_tool_errors": round(
            100 * sum(bool(r.get("tool_errors")) for r in runs) / len(runs), 1
        ),
        "status": dict(statuses),
        "checks": check_rates(runs),
    }


def _avg(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(mean(values), 2) if values else None


def check_matrix(runs: list[dict]) -> list[dict]:
    """Workbook layout: one row per check, one column per knowledge configuration."""
    configurations = sorted({r["knowledge"] for r in runs}, key=_natural)
    rows = []
    for key, title in checks.CHECKS.items():
        row = {"id": key, "title": title, "values": {}}
        for configuration in configurations:
            subset = [r for r in runs if r["knowledge"] == configuration]
            row["values"][configuration] = check_rates(subset)[key]
        rows.append(row)
    return rows


# --- Event sequences ------------------------------------------------------------------------


def sequences(dataset: Dataset, runs: list[dict], level: str = "business", include_errors=False):
    """Per run: list of (label, start, end, ok, kind). ``agent`` level needs JSON traces."""
    result = {}
    for run in runs:
        steps = []
        if level == "agent":
            trace = dataset.trace(run["run_id"])
            if trace is None:
                continue
            for span in trace["spans"]:
                if span["kind"] == "LLM":
                    calls = span.get("tool_calls")
                    if calls is None:
                        calls = [
                            c.get("name") for c in (span.get("outputs") or {}).get("tool_calls", [])
                        ]
                    if span.get("status") == "error":
                        label = "LLM: error"
                    elif span.get("rejection"):
                        label = "LLM: parallel calls rejected"
                    elif calls:
                        label = "LLM: request tool"
                    else:
                        label = "LLM: final answer"
                    steps.append(
                        (
                            label,
                            _time(span.get("started_at")),
                            _time(span.get("finished_at")),
                            True,
                            "llm",
                        )
                    )
                elif span["kind"] == "TOOL":
                    ok = span.get("status") == "ok"
                    label = activity_label(span.get("activity_id", span["name"]))
                    steps.append(
                        (
                            label if ok else f"Tool error: {label}",
                            _time(span.get("started_at")),
                            _time(span.get("finished_at")),
                            ok,
                            "tool",
                        )
                    )
        else:
            for event in sorted(
                dataset.events.get(run["run_id"], []), key=lambda e: int(e["event_index"])
            ):
                ok = event["status"] == "ok"
                if not ok and not include_errors:
                    continue
                label = event["activity"] or activity_label(event["activity_id"])
                steps.append(
                    (
                        label if ok else f"{label} (failed)",
                        _time(event["started_at"]),
                        _time(event["finished_at"]),
                        ok,
                        "tool",
                    )
                )
        result[run["run_id"]] = steps
    return result


def dfg(dataset: Dataset, runs: list[dict], level: str = "business", include_errors=False) -> dict:
    model = reference_model()
    labels = {activity_label(a) for a in model.activities}
    allowed = set()
    for path in model.paths:
        names = [START, *(activity_label(a) for a in path.activities), END]
        allowed.update(pairwise(names))
    timed = not dataset.synthetic_timestamps
    nodes, edges = {}, {}
    for steps in sequences(dataset, runs, level, include_errors).values():
        trail = [(START, None, None)] + [(s[0], s[1], s[2]) for s in steps] + [(END, None, None)]
        seen_nodes, seen_edges = set(), set()
        for label, start, end in trail:
            node = nodes.setdefault(label, {"id": label, "count": 0, "cases": 0, "durations": []})
            node["count"] += 1
            if label not in seen_nodes:
                node["cases"] += 1
                seen_nodes.add(label)
            if timed and start and end:
                node["durations"].append(_ms(start, end))
        for (a, _, a_end), (b, b_start, _) in pairwise(trail):
            edge = edges.setdefault(
                (a, b), {"source": a, "target": b, "count": 0, "cases": 0, "durations": []}
            )
            edge["count"] += 1
            if (a, b) not in seen_edges:
                edge["cases"] += 1
                seen_edges.add((a, b))
            if timed and a_end and b_start:
                edge["durations"].append(_ms(a_end, b_start))
    for item in [*nodes.values(), *edges.values()]:
        values = [d for d in item.pop("durations") if d is not None]
        item["mean_ms"] = round(mean(values), 2) if values else None
        item["median_ms"] = round(median(values), 2) if values else None
    for node in nodes.values():
        node["in_model"] = node["id"] in labels or node["id"] in (START, END)
        node["kind"] = "event" if node["id"] in (START, END) else "activity"
    for (a, b), edge in edges.items():
        edge["in_model"] = (a, b) in allowed if level == "business" else None
    return {
        "level": level,
        "timed": timed,
        "cases": len(runs),
        "nodes": sorted(nodes.values(), key=lambda n: -n["count"]),
        "edges": sorted(edges.values(), key=lambda e: -e["count"]),
    }


def variants(runs: list[dict], limit: int | None = None) -> list[dict]:
    groups = defaultdict(list)
    for run in runs:
        groups[run["variant"]].append(run)
    result = []
    for vid, members in groups.items():
        durations = [r["duration_ms"] for r in members if r["duration_ms"] is not None]
        result.append(
            {
                "id": vid,
                "activity_ids": members[0]["activities"],
                "activities": [activity_label(a) for a in members[0]["activities"]],
                "count": len(members),
                "share": round(100 * len(members) / len(runs), 1),
                "conformant": sum(bool(r["conformant"]) for r in members),
                "avg_fitness": round(mean(r["fitness"] for r in members), 3),
                "avg_duration_ms": round(mean(durations), 1) if durations else None,
                "knowledge": dict(Counter(r["knowledge"] for r in members)),
                "case_types": dict(
                    Counter(
                        f"{'pack' if r['packaging_required'] else 'no pack'} / "
                        f"{'component' if r['component_order'] else 'standard'}"
                        for r in members
                    )
                ),
            }
        )
    result.sort(key=lambda v: (-v["count"], v["id"]))
    return result[:limit] if limit else result


def deviation_summary(runs: list[dict]) -> list[dict]:
    counter, cases = Counter(), defaultdict(set)
    for run in runs:
        for deviation in run["deviations"]:
            key = (deviation["type"], deviation["label"], deviation.get("before_label", ""))
            counter[key] += 1
            cases[key].add(run["run_id"])
    return [
        {
            "type": kind,
            "activity": label,
            "before": before or None,
            "occurrences": count,
            "cases": len(cases[(kind, label, before)]),
            "share": round(100 * len(cases[(kind, label, before)]) / len(runs), 1) if runs else 0,
        }
        for (kind, label, before), count in counter.most_common()
    ]


def model_overlay(runs: list[dict]) -> dict:
    """Statistics per BPMN element ID, for overlays on the rendered reference model."""
    model = reference_model()
    by_activity = {}
    for element_id, activity in model.tasks.items():
        required = [r for r in runs if activity in r["expected"]]
        executed = [r for r in runs if activity in r["activities"]]
        by_activity[element_id] = {
            "activity": activity,
            "label": activity_label(activity),
            "executions": sum(r["activities"].count(activity) for r in runs),
            "cases": len(executed),
            "required": len(required),
            "skipped": sum(activity not in r["activities"] for r in required),
            "wrong_branch": sum(activity not in r["expected"] for r in executed),
            "repeated": sum(r["activities"].count(activity) > 1 for r in executed),
        }
    rates = check_rates(runs)
    gateways = {
        "packaging_required": {
            "label": "Packaging Material required?",
            "checks": {k: rates[k] for k in ("P1", "P2")},
        },
        "component_order": {
            "label": "Component Order or Bulk Order?",
            "checks": {k: rates[k] for k in ("C1", "C2")},
        },
    }
    extra = Counter(a for r in runs for a in r["activities"] if a not in model.activities)
    return {
        "tasks": by_activity,
        "gateways": gateways,
        "outside_model": [
            {"activity": a, "label": activity_label(a), "executions": c}
            for a, c in extra.most_common()
        ],
    }


def run_rows(runs: list[dict]) -> list[dict]:
    keys = (
        "run_id",
        "case_id",
        "knowledge",
        "model",
        "effort",
        "repetition",
        "status",
        "packaging_required",
        "component_order",
        "item_count",
        "duration_ms",
        "llm_turns",
        "tokens",
        "tool_attempts",
        "tool_errors",
        "fitness",
        "conformant",
        "failed_checks",
        "variant",
        "synthetic",
    )
    return [
        {**{k: r.get(k) for k in keys}, "activities": [activity_label(a) for a in r["activities"]]}
        for r in runs
    ]


def overview(dataset: Dataset, filters: dict | None = None) -> dict:
    runs = apply_filters(dataset.runs, filters)
    return {
        "dataset": {k: dataset.meta.get(k) for k in ("experiment_id", "name", "schema", "status")},
        "synthetic_timestamps": dataset.synthetic_timestamps,
        "kpis": kpis(runs, dataset.synthetic_timestamps),
        "matrix": check_matrix(runs),
        "deviations": deviation_summary(runs),
        "overlay": model_overlay(runs),
    }


def compare(dataset: Dataset, segments: list[dict]) -> list[dict]:
    result = []
    for segment in segments:
        runs = apply_filters(dataset.runs, segment.get("filters"))
        result.append(
            {
                "name": segment.get("name") or json.dumps(segment.get("filters")),
                "filters": segment.get("filters"),
                "kpis": kpis(runs, dataset.synthetic_timestamps),
                "variants": variants(runs, limit=8),
                "deviations": deviation_summary(runs)[:10],
            }
        )
    return result

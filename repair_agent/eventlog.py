"""Export event logs for process mining tools.

* XES 1849-2016 (IEEE) for ProM, pm4py, Disco or Celonis. Business or agent level.
* SAP Signavio Process Intelligence upload package: an event table (case ID, activity, start
  and end timestamp, event attributes) and a case attribute table, both CSV with the
  timestamp format ``yyyy-MM-dd HH:mm:ss.SSS`` that the Signavio data upload accepts.
  ``run_id`` is the case ID: one agent execution is one process instance.
"""

import csv
import io
import json
import zipfile
from xml.sax.saxutils import quoteattr

from .bpmn import activity_label
from .mining import Dataset, _time, sequences

CASE_ATTRIBUTES = (
    ("case_id", "Case Template"),
    ("knowledge", "Knowledge Configuration"),
    ("model", "Model"),
    ("effort", "Effort"),
    ("repetition", "Repetition"),
    ("packaging_required", "Packaging Required"),
    ("component_order", "Component Order"),
    ("item_count", "Item Count"),
    ("status", "Run Status"),
    ("conformant", "Conformant"),
    ("fitness", "Fitness"),
    ("llm_turns", "LLM Turns"),
    ("tokens", "Tokens"),
    ("tool_errors", "Tool Errors"),
    ("duration_ms", "Duration ms"),
)


def _signavio_time(value) -> str:
    return (
        value.strftime("%Y-%m-%d %H:%M:%S.") + f"{value.microsecond // 1000:03d}" if value else ""
    )


def _xes_value(key: str, value) -> str:
    if isinstance(value, bool):
        return f"<boolean key={quoteattr(key)} value={quoteattr(str(value).lower())}/>"
    if isinstance(value, int):
        return f"<int key={quoteattr(key)} value={quoteattr(str(value))}/>"
    if isinstance(value, float):
        return f"<float key={quoteattr(key)} value={quoteattr(str(value))}/>"
    return f"<string key={quoteattr(key)} value={quoteattr('' if value is None else str(value))}/>"


def to_xes(
    dataset: Dataset, runs: list[dict], level: str = "business", include_errors=False
) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<log xes.version="1849-2016" xes.features="nested-attributes" '
            'xmlns="http://www.xes-standard.org/">'
        ),
        '  <extension name="Concept" prefix="concept" uri="http://www.xes-standard.org/concept.xesext"/>',
        '  <extension name="Time" prefix="time" uri="http://www.xes-standard.org/time.xesext"/>',
        '  <extension name="Lifecycle" prefix="lifecycle" uri="http://www.xes-standard.org/lifecycle.xesext"/>',
        '  <global scope="trace"><string key="concept:name" value=""/></global>',
        (
            '  <global scope="event"><string key="concept:name" value=""/>'
            '<date key="time:timestamp" value="1970-01-01T00:00:00.000+00:00"/>'
            '<string key="lifecycle:transition" value="complete"/></global>'
        ),
        '  <classifier name="Activity" keys="concept:name"/>',
        f"  {_xes_value('concept:name', dataset.meta.get('name', dataset.id))}",
        f"  {_xes_value('level', level)}",
    ]
    if dataset.synthetic_timestamps:
        lines.append(f"  {_xes_value('note', 'timestamps are synthetic (ordering only)')}")
    steps_by_run = sequences(dataset, runs, level, include_errors)
    for run in runs:
        steps = steps_by_run.get(run["run_id"])
        if steps is None:
            continue
        lines.append("  <trace>")
        lines.append(f"    {_xes_value('concept:name', run['run_id'])}")
        for key, _ in CASE_ATTRIBUTES:
            lines.append(f"    {_xes_value(key, run.get(key))}")
        for label, start, end, ok, kind in steps:
            lines.append("    <event>")
            lines.append(f"      {_xes_value('concept:name', label)}")
            if end is not None:
                stamp = end.isoformat(timespec="milliseconds")
                lines.append(f'      <date key="time:timestamp" value="{stamp}"/>')
            lines.append(f"      {_xes_value('lifecycle:transition', 'complete')}")
            if start is not None and end is not None:
                lines.append(
                    f"      {_xes_value('start_timestamp', start.isoformat(timespec='milliseconds'))}"
                )
            lines.append(f"      {_xes_value('success', ok)}")
            lines.append(f"      {_xes_value('kind', kind)}")
            lines.append("    </event>")
        lines.append("  </trace>")
    lines.append("</log>")
    return "\n".join(lines) + "\n"


def signavio_tables(dataset: Dataset, runs: list[dict], include_errors=False) -> tuple[str, str]:
    events = io.StringIO()
    writer = csv.writer(events, lineterminator="\n")
    writer.writerow(
        [
            "Case ID",
            "Activity",
            "Start Time",
            "End Time",
            "Tool",
            "Status",
            "Turn",
            "Error",
            "Inputs",
        ]
    )
    for run in runs:
        attempts = sorted(
            dataset.events.get(run["run_id"], []), key=lambda e: int(e["event_index"])
        )
        for event in attempts:
            ok = event["status"] == "ok"
            if not ok and not include_errors:
                continue
            label = event.get("activity") or activity_label(event["activity_id"])
            start, end = _time(event.get("started_at")), _time(event.get("finished_at"))
            writer.writerow(
                [
                    run["run_id"],
                    label if ok else f"{label} (failed)",
                    _signavio_time(start),
                    _signavio_time(end),
                    event.get("tool", ""),
                    event["status"],
                    event.get("turn", ""),
                    event.get("error", ""),
                    event.get("inputs", ""),
                ]
            )
    cases = io.StringIO()
    writer = csv.writer(cases, lineterminator="\n")
    writer.writerow(
        ["Case ID", *(title for _, title in CASE_ATTRIBUTES), "Failed Checks", "Variant"]
    )
    for run in runs:
        writer.writerow(
            [
                run["run_id"],
                *(run.get(key) for key, _ in CASE_ATTRIBUTES),
                " ".join(run["failed_checks"]),
                " > ".join(activity_label(a) for a in run["activities"]),
            ]
        )
    return events.getvalue(), cases.getvalue()


def signavio_zip(dataset: Dataset, runs: list[dict], include_errors=False) -> bytes:
    events, cases = signavio_tables(dataset, runs, include_errors)
    readme = (
        "SAP Signavio Process Intelligence upload\n"
        "========================================\n\n"
        "events.csv  event log: Case ID, Activity, Start Time, End Time (+ event attributes)\n"
        "cases.csv   case attributes, joined on Case ID\n\n"
        "Timestamp format: yyyy-MM-dd HH:mm:ss.SSS (UTC).\n"
        "In Process Intelligence: create a process, upload events.csv as event log, map\n"
        "Case ID / Activity / End Time (optionally Start Time), then upload cases.csv as case\n"
        "attributes. Import knowledge/model.bpmn as the reference model for conformance.\n"
    )
    if dataset.synthetic_timestamps:
        readme += "\nNOTE: this dataset has synthetic timestamps. Use them for ordering only.\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("events.csv", events)
        archive.writestr("cases.csv", cases)
        archive.writestr("README.txt", readme)
        archive.writestr(
            "dataset.json",
            json.dumps({k: v for k, v in dataset.meta.items() if k != "case_data"}, indent=2),
        )
    return buffer.getvalue()


def conformance_csv(runs: list[dict]) -> str:
    from .checks import CHECKS

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "run_id",
            "case_id",
            "knowledge",
            "model",
            "effort",
            "repetition",
            "status",
            "packaging_required",
            "component_order",
            "fitness",
            "model_fitness",
            *CHECKS,
            "failed_checks",
            "expected_sequence",
            "actual_sequence",
            "deviations",
        ]
    )
    for run in runs:
        writer.writerow(
            [
                run["run_id"],
                run["case_id"],
                run["knowledge"],
                run["model"],
                run["effort"],
                run["repetition"],
                run["status"],
                run["packaging_required"],
                run["component_order"],
                run["fitness"],
                run["model_fitness"],
                *("" if run["checks"][k] is None else int(run["checks"][k]) for k in CHECKS),
                " ".join(run["failed_checks"]),
                " > ".join(run["expected"]),
                " > ".join(run["activities"]),
                "; ".join(
                    f"{d['type']}: {d['label']}"
                    + (f" before {d['before_label']}" if d.get("before") else "")
                    for d in run["deviations"]
                ),
            ]
        )
    return buffer.getvalue()

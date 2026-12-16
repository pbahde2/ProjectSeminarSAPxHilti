"""Export event logs for process mining tools.

* XES 1849-2016 (IEEE) for ProM, pm4py, Disco or Celonis. Business or agent level.
* SAP Signavio Process Intelligence upload package: an event table (case ID, activity, start
  and end timestamp, event attributes) and a case attribute table, both CSV with the
  timestamp format ``yyyy-MM-dd HH:mm:ss.SSS`` that the Signavio data upload accepts.
  ``run_id`` is the case ID: one agent execution is one process instance.
* Business event log CSV: the tool attempts as recorded in ``events.csv``.
* Agent event log CSV following the Agent Behavior Mining (ABM) data model of
  https://github.com/a-rebmann/ABM: prompt, agent start, every LLM call and tool call, agent end.
"""

import csv
import io
import json
import zipfile
from xml.sax.saxutils import quoteattr

from .bpmn import activity_label
from .mining import Dataset, _time, sequences
from .tracing import EVENT_COLUMNS, llm_reply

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


def business_csv(dataset: Dataset, runs: list[dict]) -> str:
    """The recorded tool attempts (business level) of the selected runs."""
    out = io.StringIO()
    writer = csv.DictWriter(
        out, fieldnames=EVENT_COLUMNS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    for run in runs:
        events = sorted(dataset.events.get(run["run_id"], []), key=lambda e: int(e["event_index"]))
        writer.writerows(events)
    return out.getvalue()


ABM_COLUMNS = [
    "case_id",
    "identity:id",
    "time:timestamp",
    "time_finished",
    "duration",
    "concept:name",
    "concept:instance",
    "org:role",
    "org:resource",
    "ai:agent_name",
    "ai:system",
    "ai:message",
    "ai:model",
    "ai:input_tokens",
    "ai:response_tokens",
    "ai:response_message",
    "ai:response_thought",
    "ai:tool_id",
    "ai:tool_name",
    "ai:tool_arguments",
    "ai:tool_response",
    "ai:error",
    "ai:error_message",
    "activity",
    "case_template",
    "knowledge",
    "model",
    "effort",
    "repetition",
    "packaging_required",
    "component_order",
    "run_status",
]
AGENT = "repair_agent"


def _abm_time(value: str | None) -> str:
    moment = _time(value)
    return (
        moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}"
        if moment
        else ""
    )


def _text(value) -> str:
    if value is None or isinstance(value, str):
        return value or ""
    return json.dumps(value, ensure_ascii=False)


def abm_events(run: dict, trace: dict) -> list[dict]:
    """Agent-level events of one run in the ABM data model (one case = one run)."""
    spans = trace.get("spans", [])
    root = next((s for s in spans if s["kind"] == "AGENT"), None)
    base = {
        "case_id": run["run_id"],
        "case_template": run.get("case_id"),
        **{k: run.get(k) for k in ("knowledge", "model", "effort", "repetition")},
        "packaging_required": run.get("packaging_required"),
        "component_order": run.get("component_order"),
        "run_status": run.get("status"),
    }
    events = []

    def add(index: int, span: dict | None, name: str, instance: str, role: str, **attributes):
        start = span.get("started_at") if span else None
        end = span.get("finished_at") if span else start
        duration = span.get("duration_ms") if span else None
        events.append(
            {
                **base,
                "identity:id": f"{run['run_id']}-{index:03d}",
                "time:timestamp": _abm_time(start),
                "time_finished": _abm_time(end),
                "duration": int(duration * 1_000_000) if duration is not None else "",
                "concept:name": name,
                "concept:instance": instance,
                "org:role": role,
                "org:resource": "" if role == "user" else AGENT,
                "ai:agent_name": "" if role == "user" else AGENT,
                **attributes,
            }
        )

    messages = (root or {}).get("inputs", {}).get("messages", []) if root else []
    system = next((m["content"] for m in messages if m.get("role") == "system"), "")
    user = next((m["content"] for m in messages if m.get("role") == "user"), "")
    prompt = {**root, "finished_at": root.get("started_at"), "duration_ms": 0} if root else None
    add(0, prompt, "prompt", "User prompt", "user", **{"ai:message": user})
    add(1, root, "agent_start", f"{AGENT} starts", "agent", **{"ai:system": system})
    index = 2
    for span in spans:
        if span["kind"] == "LLM":
            reply = llm_reply(span.get("outputs"))
            usage = span.get("usage") or {}
            add(
                index,
                span,
                "call_llm",
                f"{AGENT} calls LLM",
                "agent",
                **{
                    "ai:model": reply["model"] or run.get("model"),
                    "ai:input_tokens": usage.get("input_tokens", ""),
                    "ai:response_tokens": usage.get("output_tokens", ""),
                    "ai:response_message": reply["text"],
                    "ai:response_thought": reply["thinking"],
                    "ai:error": span.get("status") == "error" or bool(span.get("rejection")),
                    "ai:error_message": span.get("error") or span.get("rejection") or "",
                },
            )
        elif span["kind"] == "TOOL":
            activity = span.get("activity_id", span["name"])
            add(
                index,
                span,
                "tool_call",
                f"{AGENT} calls {span['name']}",
                "agent",
                **{
                    "ai:tool_id": span.get("tool_call_id", ""),
                    "ai:tool_name": span["name"],
                    "ai:tool_arguments": _text(span.get("inputs")),
                    "ai:tool_response": _text(span.get("outputs")),
                    "ai:error": span.get("status") == "error",
                    "ai:error_message": span.get("error") or "",
                    "activity": activity_label(activity),
                },
            )
        else:
            continue
        index += 1
    if root is not None:
        answer = (root.get("outputs") or {}).get("answer", "")
        end = {**root, "started_at": root.get("finished_at"), "duration_ms": 0}
        add(
            index,
            end,
            "agent_end",
            f"{AGENT} finishes",
            "agent",
            **{
                "ai:message": answer,
                "ai:error": run.get("status") in ("failed", "turn_limit"),
                "ai:error_message": trace.get("error", ""),
            },
        )
    return events


def abm_csv(dataset: Dataset, runs: list[dict]) -> str:
    """Agent event log in the ABM data model. Runs without a trace file are skipped."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=ABM_COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for run in runs:
        trace = dataset.trace(run["run_id"])
        if trace:
            writer.writerows(abm_events(run, trace))
    return out.getvalue()

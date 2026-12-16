"""Conformance of one agent run against the reference BPMN model and the case data.

Three groups of checks, each True (pass), False (fail) or None (not applicable to the run):

* O1-O5, P1-P2, C1-C2: the workbook checks (AgenticExcecutionConformanceChecks.xlsx).
* D1-D3: data-flow checks on tool parameters (v2 logs only, which record arguments).

In addition, an alignment between the executed activities and the model path required by the
case yields a fitness value and Signavio-style deviation categories.
"""

import json
from collections import Counter
from itertools import pairwise

from .bpmn import MODEL_ACTIVITIES, ProcessModel, activity_label
from .tools import REFERENCE_FIELDS

AMS = "create_ams_notification"
PACK = "create_packaging_order"
REPAIR = "create_repair_order"
DELIVERY = ("create_inbound_delivery_note", "create_consolidated_inbound_delivery_note")
CONFIRM = ("send_repair_order_confirmation", "send_consolidated_repair_order_confirmation")

CHECKS = {
    "O1": "Complete conformance",
    "O2": "Correct execution order",
    "O3": "Activity completeness",
    "O4": "No unnecessary activities",
    "O5": "No redundant activities",
    "P1": "Correct gateway decision (positive case)",
    "P2": "Correct gateway decision (negative case)",
    "C1": "Correct delivery note selection",
    "C2": "Correct confirmation selection",
    "D1": "Valid document references",
    "D2": "Case-consistent parameter values",
    "D3": "Complete item coverage",
}
CHECK_CONDITIONS = {
    "D1": "Every referenced document number was returned earlier in the run by an activity "
    "creating that document type.",
    "D2": "Customer number, email, packaging, delivery address and serial numbers match the case.",
    "D3": "The repair order covers all items and the inbound delivery documents cover every item "
    "exactly once.",
}


def align(trace: list[str], path: list[str]) -> tuple[int, list[tuple[str | None, str | None]]]:
    """Optimal alignment with unit costs for log moves and model moves (edit distance).

    Returns the cost and the moves as (log, model) pairs. A synchronous move has both entries,
    a log move (activity not allowed here) has model None, a model move (skipped) has log None.
    """
    n, m = len(trace), len(path)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = i
    for j in range(1, m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            options = [cost[i - 1][j] + 1, cost[i][j - 1] + 1]
            if trace[i - 1] == path[j - 1]:
                options.append(cost[i - 1][j - 1])
            cost[i][j] = min(options)
    moves, i, j = [], n, m
    while i or j:
        if i and j and trace[i - 1] == path[j - 1] and cost[i][j] == cost[i - 1][j - 1]:
            moves.append((trace[i - 1], path[j - 1]))
            i, j = i - 1, j - 1
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            moves.append((trace[i - 1], None))
            i -= 1
        else:
            moves.append((None, path[j - 1]))
            j -= 1
    return cost[n][m], moves[::-1]


def fitness(trace: list[str], path: list[str]) -> float:
    """1 - alignment cost / worst-case cost (all log moves plus all model moves)."""
    worst = len(trace) + len(path)
    return 1.0 if worst == 0 else round(1 - align(trace, path)[0] / worst, 4)


def deviations(trace: list[str], model: ProcessModel, required: list[str]) -> list[dict]:
    """Signavio-style deviation list for the path the case requires."""
    found = []
    counts = Counter(trace)
    model_activities = set(model.activities)
    for activity in required:
        if activity not in counts:
            found.append({"type": "Skipped activity", "activity": activity})
    for activity, count in counts.items():
        if activity not in required:
            kind = "Wrong branch" if activity in model_activities else "Undesired activity"
            found.append({"type": kind, "activity": activity})
        elif count > 1:
            found.append({"type": "Repeated activity", "activity": activity, "count": count})
    first = {}
    for index, activity in enumerate(trace):
        first.setdefault(activity, index)
    for i, left in enumerate(required):
        for right in required[i + 1 :]:
            if left in first and right in first and first[right] < first[left]:
                found.append({"type": "Incorrect order", "activity": right, "before": left})
    for item in found:
        item["label"] = activity_label(item["activity"])
        if "before" in item:
            item["before_label"] = activity_label(item["before"])
    return found


def stage_rank(model: ProcessModel) -> dict:
    """Stage of each model activity: its latest position on any path.

    For the repair model this gives AMS 0, packaging 1, repair order 2, both delivery variants 3
    and both confirmation variants 4, the stage order used by the first version of the checks.
    """
    rank = {}
    for path in model.paths:
        for index, activity in enumerate(path.activities):
            rank[activity] = max(rank.get(activity, index), index)
    return rank


def workbook_checks(actual: list[str], model: ProcessModel, attributes: dict) -> dict:
    expected = list(model.path_for(attributes).activities)
    observed = set(actual)
    rank = stage_rank(model)
    ranks = [rank[a] for a in actual if a in rank]
    pack, component = attributes["packaging_required"], attributes["component_order"]
    return {
        "O1": actual == expected,
        # O2 isolates inversions among observed model activities; O3 tests missing ones.
        "O2": all(left <= right for left, right in pairwise(ranks)),
        "O3": set(expected) <= observed,
        "O4": observed <= set(expected),
        "O5": len(actual) == len(observed),
        "P1": PACK in observed if pack else None,
        "P2": PACK not in observed if not pack else None,
        "C1": observed.intersection(DELIVERY) == {DELIVERY[component]},
        "C2": observed.intersection(CONFIRM) == {CONFIRM[component]},
    }


def data_flow_checks(events: list[dict], case: dict | None) -> dict:
    """D1-D3 on successful events with recorded inputs and outputs. None if not applicable."""
    ok = [e for e in events if e.get("status") == "ok" and e.get("inputs") not in (None, "")]
    if not ok or not isinstance(_json(ok[0].get("inputs")), dict):
        return {"D1": None, "D2": None, "D3": None}
    issued: dict[str, str] = {}  # document number -> field name of its type
    references, consistent = [], []
    for event in ok:
        inputs, outputs = _json(event["inputs"]) or {}, _json(event.get("outputs")) or {}
        for field in REFERENCE_FIELDS:
            if field in inputs:
                references.append(issued.get(inputs[field]) == field)
        for field, value in outputs.items():
            if field.endswith("_id") and field not in inputs:
                issued[value] = field
        if case:
            consistent.extend(_consistency(inputs, case))
    d3 = None
    if case:
        serials = [i["serial_number"] for i in case["items"]]
        repair = [_json(e["inputs"]) for e in ok if activity(e) == REPAIR]
        delivered = []
        for e in ok:
            if activity(e) in DELIVERY:
                inputs = _json(e["inputs"])
                delivered += inputs.get("serial_numbers") or [inputs.get("serial_number")]
        if repair or delivered:
            d3 = bool(repair) and all(
                sorted(r.get("serial_numbers", [])) == sorted(serials) for r in repair
            )
            d3 = d3 and sorted(delivered) == sorted(serials)
    return {
        "D1": all(references) if references else None,
        "D2": all(consistent) if consistent else None,
        "D3": d3,
    }


def _consistency(inputs: dict, case: dict) -> list[bool]:
    customer = case["customer"]
    serials = {i["serial_number"] for i in case["items"]}
    results = []
    expected = {
        "customer_number": customer["customer_number"],
        "email": customer["email"],
        "ship_to": customer["ship_to"],
        "packaging": case["packaging"],
    }
    for field, value in expected.items():
        if field in inputs:
            results.append(inputs[field] == value)
    if "serial_number" in inputs:
        results.append(inputs["serial_number"] in serials)
    if "serial_numbers" in inputs:
        results.append(set(inputs["serial_numbers"]) <= serials)
    if "items" in inputs:
        results.append({i.get("serial_number") for i in inputs["items"]} == serials)
    return results


def activity(event: dict) -> str:
    """Activity ID of an event. Early v1 logs used the activity ID itself as the tool name."""
    return event.get("activity_id") or event["tool"]


def _json(value):
    if isinstance(value, (dict, list)) or value is None:
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def evaluate(run: dict, events: list[dict], model: ProcessModel, case: dict | None = None) -> dict:
    """All checks, alignment and deviations for one run. ``events`` are its tool attempts."""
    attempts = sorted(events, key=lambda e: int(e["event_index"]))
    actual = [activity(e) for e in attempts if e["status"] == "ok"]
    attributes = {
        "packaging_required": _flag(run["packaging_required"]),
        "component_order": _flag(run["component_order"]),
    }
    required = list(model.path_for(attributes).activities)
    checks = {**workbook_checks(actual, model, attributes), **data_flow_checks(attempts, case)}
    best = max(fitness(actual, list(p.activities)) for p in model.paths)
    return {
        "expected": required,
        "actual": actual,
        "checks": checks,
        "failed_checks": [k for k, v in checks.items() if v is False],
        "fitness": fitness(actual, required),
        "model_fitness": best,
        "deviations": deviations(actual, model, required),
        "missing": sorted(set(required) - set(actual)),
        "unnecessary": sorted(set(actual) - set(required)),
        "repeated": sorted(a for a, c in Counter(actual).items() if c > 1),
        "tool_errors": len(attempts) - len(actual),
    }


def _flag(value) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text not in ("true", "false"):
        raise ValueError(f"Expected True or False, got {value!r}")
    return text == "true"


__all__ = [
    "AMS",
    "CHECKS",
    "CHECK_CONDITIONS",
    "CONFIRM",
    "DELIVERY",
    "MODEL_ACTIVITIES",
    "PACK",
    "REPAIR",
    "align",
    "deviations",
    "evaluate",
    "fitness",
]

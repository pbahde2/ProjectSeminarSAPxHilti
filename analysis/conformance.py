"""Score the workbook checks against the latest repair experiment, without calling a model."""

import csv
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_LOGS = HERE.parent / "runs"
CONFIGS = ("baseline", "document", "bpmn", "atoms")
META = (
    "run_id",
    "case_id",
    "knowledge",
    "repetition",
    "model",
    "packaging_required",
    "component_order",
)

# Observable activities on the two exclusive branches of knowledge/model.bpmn.
AMS = "create_ams_notification"
PACK = "create_packaging_order"
REPAIR = "create_repair_order"
DELIVERY = ("create_inbound_delivery_note", "create_consolidated_inbound_delivery_note")
CONFIRM = ("send_repair_order_confirmation", "send_consolidated_repair_order_confirmation")
STAGES = ((AMS,), (PACK,), (REPAIR,), DELIVERY, CONFIRM)
RANK = {tool: index for index, stage in enumerate(STAGES) for tool in stage}


def expected_path(packaging_required: bool, component_order: bool) -> list[str]:
    """Translate the two case flags into the BPMN path of observable activities."""
    return (
        [AMS]
        + ([PACK] if packaging_required else [])
        + [REPAIR, DELIVERY[component_order], CONFIRM[component_order]]
    )


def score(actual: list[str], packaging_required: bool, component_order: bool) -> dict:
    """True = pass, False = fail, None = this run is outside the check's denominator."""
    expected = expected_path(packaging_required, component_order)
    observed = set(actual)
    # O2 isolates inversions among observed stages. O3 tests missing activities.
    ranks = [RANK[name] for name in actual if name in RANK]
    return {
        "O1": actual == expected,
        "O2": all(left <= right for left, right in pairwise(ranks)),
        "O3": set(expected) <= observed,
        "O4": observed <= set(expected),
        "O5": len(actual) == len(observed),
        "P1": PACK in observed if packaging_required else None,
        "P2": PACK not in observed if not packaging_required else None,
        "C1": observed.intersection(DELIVERY) == {DELIVERY[component_order]},
        "C2": observed.intersection(CONFIRM) == {CONFIRM[component_order]},
    }


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


# The worksheet labels and section rows are kept separately from the scoring logic.
TEMPLATE = read_csv(HERE / "data" / "workbook_template.csv")
LABELS = dict(zip(CONFIGS, list(TEMPLATE[0])[3:], strict=True))
CHECKS = [row["ID"] for row in TEMPLATE if row["Conformance Check"]]


def flag(value: str) -> bool:
    if value.strip().lower() not in ("true", "false"):
        raise ValueError(f"Expected True or False, got {value!r}")
    return value.strip().lower() == "true"


def evaluate(logs: Path = DEFAULT_LOGS) -> list[dict]:
    """Use events for evidence and the run roster to retain zero-attempt runs."""
    groups = defaultdict(list)
    for event in read_csv(logs / "events.csv"):
        groups[event["run_id"]].append(event)

    roster = logs / "runs.csv"
    if roster.is_file():
        runs = read_csv(roster)
    else:
        # A standalone events.csv cannot tell us about runs with no tool attempts.
        runs = [dict(rows[0], status=rows[0]["run_status"]) for rows in groups.values()]
    if not runs:
        raise ValueError(f"No recorded runs in {logs}")
    ids = [row["run_id"] for row in runs]
    if len(set(ids)) != len(ids) or set(groups).difference(ids):
        raise ValueError("Duplicate run ID in runs.csv or event without a matching run")

    results = []
    for run in runs:
        rid = run["run_id"]
        if run["knowledge"] not in LABELS:
            raise ValueError(f"Unknown knowledge configuration in run {rid}")
        attempts = sorted(groups[rid], key=lambda event: int(event["event_index"]))
        for index, event in enumerate(attempts, start=1):
            if (
                int(event["event_index"]) != index
                or any(event[k] != run[k] for k in META)
                or ("effort" in event and event["effort"] != run.get("effort", ""))
            ):
                raise ValueError(f"Inconsistent event order or metadata in run {rid}")
            if event["status"] not in {"ok", "error"}:
                raise ValueError(f"Unknown event status in run {rid}")
        # Older logs used the activity ID itself as the callable tool name.
        actual = [
            event.get("activity_id") or event["tool"]
            for event in attempts
            if event["status"] == "ok"
        ]
        errors = len(attempts) - len(actual)
        if roster.is_file() and (int(run["tool_attempts"]), int(run["tool_errors"])) != (
            len(attempts),
            errors,
        ):
            raise ValueError(
                f"Run and event counts disagree for {rid}. Check that the experiment finished writing."
            )

        pack, component = flag(run["packaging_required"]), flag(run["component_order"])
        expected = expected_path(pack, component)
        checks = score(actual, pack, component)
        results.append(
            {
                **{key: run[key] for key in META},
                "effort": run.get("effort") or "default",
                "run_status": run["status"],
                "tool_errors": errors,
                "expected_sequence": " > ".join(expected),
                "actual_sequence": " > ".join(actual),
                "missing": ", ".join(sorted(set(expected) - set(actual))),
                "unnecessary": ", ".join(sorted(set(actual) - set(expected))),
                "repeated": ", ".join(tool for tool, count in Counter(actual).items() if count > 1),
                "failed_checks": ", ".join(
                    key for key, passed in checks.items() if passed is False
                ),
                **{
                    key: int(passed) if passed is not None else None
                    for key, passed in checks.items()
                },
            }
        )
    return results


def summarize(results: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return worksheet-shaped percentages and a numeric breakdown of denominators."""
    matrix, counts = [], []
    groups = defaultdict(list)
    for result in results:
        groups[(result["model"], result["effort"])].append(result)
    for (model, effort), group in groups.items():
        for template_row in TEMPLATE:
            row = {"model": model, "effort": effort, **template_row}
            matrix.append(row)
            if not row["Conformance Check"]:
                continue
            check = row["ID"]
            for config, label in LABELS.items():
                eligible = [
                    r[check] for r in group if r["knowledge"] == config and r[check] is not None
                ]
                passed, total = sum(eligible), len(eligible)
                rate = round(100 * passed / total, 2) if total else None
                row[label] = rate
                counts.append(
                    {
                        "model": model,
                        "effort": effort,
                        "ID": check,
                        "knowledge": config,
                        "passed": passed,
                        "applicable": total,
                        "failed": total - passed,
                        "percent": rate,
                    }
                )
    return matrix, counts


def export(
    logs: Path = DEFAULT_LOGS, output: Path = HERE
) -> tuple[list[dict], list[dict], list[dict]]:
    results = evaluate(logs)
    matrix, counts = summarize(results)
    output.mkdir(parents=True, exist_ok=True)
    for filename, rows in (
        ("conformance_percent.csv", matrix),
        ("conformance_counts.csv", counts),
        ("conformance_by_run.csv", results),
    ):
        with (output / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return results, matrix, counts


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "logs",
        nargs="?",
        type=Path,
        default=DEFAULT_LOGS,
        help="Experiment directory (default: runs)",
    )
    args = parser.parse_args()
    results, _, _ = export(args.logs)
    print(f"Scored {len(results)} runs. Wrote three CSVs to {HERE}")

"""Score the workbook checks for one experiment directory, without calling a model.

The scoring itself lives in ``repair_agent.checks`` and derives the required paths from
``knowledge/model.bpmn``. This script writes the worksheet-shaped CSVs used for the workbook
AgenticExcecutionConformanceChecks.xlsx, separated by model and effort.

    python analysis/conformance.py                 # latest experiment in runs/
    python analysis/conformance.py runs/<id>       # a specific experiment
    python analysis/conformance.py datasets/v1-haiku-5-5-legacy
"""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repair_agent import checks, mining
from repair_agent.checks import AMS, CONFIRM, DELIVERY, PACK, REPAIR  # noqa: F401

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


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


# The worksheet labels and section rows are kept separately from the scoring logic.
TEMPLATE = read_csv(HERE / "data" / "workbook_template.csv")
LABELS = dict(zip(CONFIGS, list(TEMPLATE[0])[3:], strict=True))
CHECKS = [row["ID"] for row in TEMPLATE if row["Conformance Check"]]


def expected_path(packaging_required: bool, component_order: bool) -> list[str]:
    """The BPMN path of observable activities for the two case flags."""
    model = mining.reference_model()
    attributes = {"packaging_required": packaging_required, "component_order": component_order}
    return list(model.path_for(attributes).activities)


def latest_experiment(root: Path = ROOT / "runs") -> Path:
    candidates = sorted(p for p in root.glob("*/experiment.json"))
    if not candidates:
        raise FileNotFoundError(f"No experiment found in {root}")
    return candidates[-1].parent


def score(actual: list[str], packaging_required: bool, component_order: bool) -> dict:
    """Workbook checks for one activity sequence. True = pass, False = fail, None = n/a."""
    attributes = {"packaging_required": packaging_required, "component_order": component_order}
    return checks.workbook_checks(actual, mining.reference_model(), attributes)


def _resolve(logs: Path | None) -> Path:
    path = Path(logs) if logs else latest_experiment()
    if (path / "experiment.json").is_file() or (path / "events.csv").is_file():
        return path
    # A root such as runs/ selects its latest experiment.
    return latest_experiment(path)


def _runs(path: Path, groups: dict) -> list[dict]:
    roster = path / "runs.csv"
    if roster.is_file():
        return read_csv(roster)
    # A standalone events.csv cannot tell us about runs with no tool attempts.
    return [dict(rows[0], status=rows[0]["run_status"]) for rows in groups.values()]


def evaluate(logs: Path | None = None) -> list[dict]:
    """Use events for evidence and the run roster to retain zero-attempt runs."""
    path = _resolve(logs)
    meta_file = path / "experiment.json"
    cases = (
        json.loads(meta_file.read_text(encoding="utf-8")).get("case_data", {})
        if meta_file.is_file()
        else {}
    )
    groups = defaultdict(list)
    for event in read_csv(path / "events.csv"):
        groups[event["run_id"]].append(event)
    runs = _runs(path, groups)
    if not runs:
        raise ValueError(f"No recorded runs in {path}")
    ids = [row["run_id"] for row in runs]
    if len(set(ids)) != len(ids) or set(groups).difference(ids):
        raise ValueError("Duplicate run ID in runs.csv or event without a matching run")

    model = mining.reference_model()
    results = []
    for run in runs:
        rid = run["run_id"]
        attempts = sorted(groups[rid], key=lambda event: int(event["event_index"]))
        for index, event in enumerate(attempts, start=1):
            if int(event["event_index"]) != index or any(
                str(event[k]) != str(run[k]) for k in META
            ):
                raise ValueError(f"Inconsistent event order or metadata in run {rid}")
            if event["status"] not in {"ok", "error"}:
                raise ValueError(f"Unknown event status in run {rid}")
        result = checks.evaluate(run, attempts, model, cases.get(run["case_id"]))
        if (path / "runs.csv").is_file() and (
            int(run["tool_attempts"]),
            int(run["tool_errors"]),
        ) != (len(attempts), result["tool_errors"]):
            raise ValueError(
                f"Run and event counts disagree for {rid}. Check that the experiment finished writing."
            )
        results.append(
            {
                **{key: run[key] for key in META},
                "effort": run.get("effort") or "default",
                "run_status": run["status"],
                "tool_errors": result["tool_errors"],
                "fitness": round(result["fitness"], 4),
                "expected_sequence": " > ".join(result["expected"]),
                "actual_sequence": " > ".join(result["actual"]),
                "missing": ", ".join(result["missing"]),
                "unnecessary": ", ".join(result["unnecessary"]),
                "repeated": ", ".join(result["repeated"]),
                "failed_checks": ", ".join(result["failed_checks"]),
                **{
                    key: int(value) if value is not None else None
                    for key, value in result["checks"].items()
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
    labels = dict(LABELS)
    for result in results:
        labels.setdefault(result["knowledge"], result["knowledge"])
    for (model, effort), group in groups.items():
        for template_row in TEMPLATE:
            row = {"model": model, "effort": effort, **template_row}
            matrix.append(row)
            if not row["Conformance Check"]:
                continue
            check = row["ID"]
            for config, label in labels.items():
                eligible = [
                    r[check] for r in group if r["knowledge"] == config and r[check] is not None
                ]
                passed, total = sum(eligible), len(eligible)
                rate = round(100 * passed / total, 2) if total else None
                row[label] = rate
                if config not in CONFIGS and not any(r["knowledge"] == config for r in group):
                    continue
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
    logs: Path | None = None, output: Path = HERE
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


assert set(CHECKS) == set(checks.CHECKS), "workbook_template.csv and repair_agent.checks disagree"

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("logs", nargs="?", type=Path, help="Experiment directory (default: latest)")
    parser.add_argument("--output", type=Path, default=HERE, help="Where to write the CSVs")
    args = parser.parse_args()
    results, _, _ = export(args.logs, args.output)
    print(f"Scored {len(results)} runs. Wrote three CSVs to {args.output}")

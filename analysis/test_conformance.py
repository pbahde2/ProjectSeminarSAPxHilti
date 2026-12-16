"""Exercise the conformance checks without relying on saved experiment logs."""

import csv

import pytest

from analysis import conformance as cf


@pytest.fixture
def logs(tmp_path):
    """Four sample paths per setting with known omissions and order errors."""
    roster, events = [], []
    for i, (pack, component) in enumerate(
        [(False, False), (True, False), (False, True), (True, True)], 1
    ):
        for config in cf.CONFIGS:
            path = [cf.AMS, cf.REPAIR, cf.DELIVERY[component], cf.CONFIRM[component]]
            if pack:
                index = {"baseline": 3 if component else 2, "document": 2}.get(config, 1)
                path.insert(index, cf.PACK)
            if config == "baseline" and not component:
                path.remove(cf.AMS)
                if not pack:
                    path[0], path[1] = path[1], path[0]
            meta = {
                "run_id": f"{config}-{i}",
                "case_id": str(i),
                "knowledge": config,
                "repetition": 1,
                "model": "test",
                "packaging_required": pack,
                "component_order": component,
            }
            roster.append(dict(meta, status="completed", tool_attempts=len(path), tool_errors=0))
            events.extend(
                dict(meta, event_index=n, tool=tool, status="ok", run_status="completed")
                for n, tool in enumerate(path, 1)
            )
    directory = tmp_path / "logs"
    directory.mkdir()
    write_rows(directory / "runs.csv", roster)
    write_rows(directory / "events.csv", events)
    return directory


def test_workbook_results(tmp_path, logs):
    results, matrix, counts = cf.export(logs, tmp_path)
    assert len(results) == 16
    assert len(counts) == 48  # Twelve checks for four configurations.
    assert len(matrix) == 16  # Twelve checks and four section headings.
    assert list(matrix[0]) == ["model", "effort", *cf.TEMPLATE[0]]
    expected = {"O1": [1, 2, 4, 4], "O2": [1, 2, 4, 4], "O3": [2, 4, 4, 4]}
    for check in cf.CHECKS:
        rows = [r for r in counts if r["ID"] == check]
        if check.startswith("D"):
            # Data-flow checks need tool inputs and case data, which these logs lack.
            assert [r["applicable"] for r in rows] == [0] * 4
            continue
        n = 2 if check in ("P1", "P2") else 4
        assert [r["applicable"] for r in rows] == [n] * 4
        assert [r["passed"] for r in rows] == expected.get(check, [n] * 4)


def test_gateway_selection_omissions_and_duplicates():
    base = [cf.AMS, cf.REPAIR, cf.DELIVERY[0], cf.CONFIRM[0]]
    good = cf.score(base, False, False)
    assert good["O1"] and good["P1"] is None and good["P2"]
    missing = cf.score(base, True, False)
    assert missing["O2"] and not missing["O3"] and not missing["P1"]
    assert missing["P2"] is None
    late = cf.score([cf.AMS, cf.REPAIR, cf.PACK, *base[2:]], True, False)
    assert late["P1"] and late["O3"] and not late["O2"] and not late["O1"]
    duplicate = cf.score(base + [cf.CONFIRM[0]], False, False)
    assert duplicate["C2"] and duplicate["O4"] and not duplicate["O5"]
    extra = cf.score([cf.AMS, cf.PACK, *base[1:]], False, False)
    assert not extra["P2"] and not extra["O4"] and extra["O5"]
    mixed = cf.score(base + [cf.DELIVERY[1], cf.CONFIRM[1]], False, False)
    assert not mixed["C1"] and not mixed["C2"] and not mixed["O4"]
    wrong = cf.score(base, False, True)
    assert not wrong["C1"] and not wrong["C2"] and not wrong["O3"]
    assert cf.score([cf.AMS, cf.REPAIR, cf.DELIVERY[1], cf.CONFIRM[1]], False, True)["O1"]


def write_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def test_shuffled_events_repetitions_rejections_and_empty_runs(tmp_path, logs):
    run = cf.read_csv(logs / "runs.csv")[0]
    original = [e for e in cf.read_csv(logs / "events.csv") if e["run_id"] == run["run_id"]]
    failed = dict(original[0], event_index="4", tool=cf.PACK, status="error")
    write_rows(tmp_path / "events.csv", [failed, *reversed(original)])
    [first] = cf.evaluate(tmp_path)
    assert first["actual_sequence"] == " > ".join(e["tool"] for e in original)
    assert first["tool_errors"] == 1 and first["P2"] == 1
    retry = dict(run, run_id="second", repetition="2", tool_attempts="0", status="failed")
    with_error = dict(run, tool_attempts="4", tool_errors="1", status="completed_with_errors")
    write_rows(tmp_path / "runs.csv", [with_error, retry])
    rows = cf.evaluate(tmp_path)
    assert rows[1]["O1"] == rows[1]["O3"] == rows[1]["C1"] == rows[1]["C2"] == 0
    _, counts = cf.summarize(rows)
    assert counts[0]["applicable"] == 2 and counts[1]["percent"] is None
    write_rows(tmp_path / "runs.csv", [run])
    with pytest.raises(ValueError, match="counts disagree"):
        cf.evaluate(tmp_path)


def test_summary_separates_model_and_effort(logs):
    rows = cf.evaluate(logs)
    low = dict(rows[0], effort="low", O1=0)
    high = dict(low, effort="high", O1=1)
    other = dict(low, model="other", O1=1)
    matrix, counts = cf.summarize([low, high, other])
    assert len(matrix) == 48 and len(counts) == 144
    rates = {
        (r["model"], r["effort"]): r["percent"]
        for r in counts
        if r["ID"] == "O1" and r["knowledge"] == "baseline"
    }
    assert rates == {("test", "low"): 0, ("test", "high"): 100, ("other", "low"): 100}

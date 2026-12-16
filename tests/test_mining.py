"""Process mining, conformance and event-log export, without calling a model."""

import csv
import io
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from repair_agent import bpmn, checks, eventlog, mining
from repair_agent.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
MODEL = bpmn.load(ROOT / "knowledge" / "model.bpmn")
AMS, PACK, REPAIR = checks.AMS, checks.PACK, checks.REPAIR
DELIVERY, CONFIRM = checks.DELIVERY, checks.CONFIRM
LEGACY = "v1-haiku-5-5-legacy"


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> mining.Dataset:
    """Reference and noisy scripted runs over all four case types and knowledge settings."""
    root = tmp_path_factory.mktemp("runs")
    cases = [str(ROOT / f"cases/{i:03d}.json") for i in (1, 2, 3, 4)]
    args = [*cases, "--knowledge", "all", "--model", "scripted:reference"]
    assert main([*args, "--model", "scripted:noisy:3", "--repeat", "2", "--output", str(root)]) == 0
    [directory] = root.iterdir()
    return mining.load_directory(directory)


# --- Reference model ------------------------------------------------------------------------


def test_paths_are_derived_from_the_bpmn_model():
    paths = {
        (p.decisions["packaging_required"], p.decisions["component_order"]): p.activities
        for p in MODEL.paths
    }
    assert paths == {
        (pack, component): (
            AMS,
            *([PACK] if pack else []),
            REPAIR,
            DELIVERY[component],
            CONFIRM[component],
        )
        for pack in (False, True)
        for component in (False, True)
    }
    assert (AMS, REPAIR) in MODEL.precedence() and (REPAIR, AMS) not in MODEL.precedence()


def test_prompt_xml_keeps_semantics_and_drops_layout():
    raw = (ROOT / "knowledge" / "model.bpmn").read_text(encoding="utf-8")
    stripped = bpmn.prompt_xml(raw)
    assert bpmn.parse(stripped).paths == MODEL.paths
    assert "BPMNShape" not in stripped and "Bounds" not in stripped
    assert "signavio:" not in stripped and "extensionElements" not in stripped


def test_activity_labels_round_trip():
    for activity, label in bpmn.ACTIVITY_LABELS.items():
        assert bpmn.activity_id(label) == activity
        assert bpmn.activity_label(activity) == label


# --- Alignment and deviations ---------------------------------------------------------------


def test_alignment_fitness_and_deviation_categories():
    required = [AMS, REPAIR, DELIVERY[0], CONFIRM[0]]
    assert checks.fitness(required, required) == 1
    assert 0 < checks.fitness(required[1:], required) < 1
    assert checks.fitness([], required) == 0

    def kinds(trace):
        return {d["type"] for d in checks.deviations(trace, MODEL, required)}

    assert kinds(required) == set()
    assert kinds([AMS, DELIVERY[0], CONFIRM[0]]) == {"Skipped activity"}
    assert "Incorrect order" in kinds([REPAIR, AMS, DELIVERY[0], CONFIRM[0]])
    assert "Wrong branch" in kinds([AMS, REPAIR, DELIVERY[1], CONFIRM[0]])
    assert "Repeated activity" in kinds([*required, CONFIRM[0]])
    assert "Undesired activity" in kinds([*required, "create_outbound_delivery_note"])


def test_data_flow_checks_detect_broken_references():
    case = json.loads((ROOT / "cases/001.json").read_text(encoding="utf-8"))
    serial = case["items"][0]["serial_number"]

    def event(i, activity, inputs, outputs):
        return {
            "event_index": i,
            "activity_id": activity,
            "status": "ok",
            "inputs": json.dumps(inputs),
            "outputs": json.dumps(outputs),
        }

    items = [{k: case["items"][0][k] for k in ("material", "serial_number", "fault")}]
    good = [
        event(
            1,
            AMS,
            {"customer_number": case["customer"]["customer_number"], "items": items},
            {"notification_id": "3000000001"},
        ),
        event(
            2,
            REPAIR,
            {"notification_id": "3000000001", "serial_numbers": [serial]},
            {"repair_order_id": "4000000001", "serial_numbers": [serial]},
        ),
        event(
            3,
            DELIVERY[0],
            {"repair_order_id": "4000000001", "serial_number": serial},
            {"delivery_note_id": "1800000001", "serial_numbers": [serial]},
        ),
    ]
    assert checks.data_flow_checks(good, case) == {"D1": True, "D2": True, "D3": True}
    bad = [
        *good[:2],
        event(
            3,
            DELIVERY[0],
            {"repair_order_id": "3000000001", "serial_number": "X"},
            {"delivery_note_id": "1800000001"},
        ),
    ]
    assert checks.data_flow_checks(bad, case) == {"D1": False, "D2": False, "D3": False}
    assert checks.data_flow_checks(good, None)["D2"] is None


# --- Datasets and mining --------------------------------------------------------------------


def test_legacy_dataset_reproduces_the_group_results():
    """Recomputed checks equal analysis/legacy_v1/conformance_by_run.csv for every run."""
    dataset = mining.load_dataset(LEGACY)
    with (ROOT / "analysis/legacy_v1/conformance_by_run.csv").open(encoding="utf-8") as stream:
        original = {row["run_id"]: row for row in csv.DictReader(stream)}
    assert len(dataset.runs) == len(original) == 1200
    for run in dataset.runs:
        row = original[run["run_id"]]
        for check in ("O1", "O2", "O3", "O4", "O5", "P1", "P2", "C1", "C2"):
            value = run["checks"][check]
            assert (str(int(value)) if value is not None else "") == row[check], (
                run["run_id"],
                check,
            )


def test_filters_kpis_and_comparison(synthetic):
    runs = synthetic.runs
    assert len(runs) == 4 * 4 * 2 * 2
    reference = mining.apply_filters(runs, {"model": ["scripted:reference"]})
    assert len(reference) == 32 and all(r["conformant"] for r in reference)
    assert mining.kpis(reference)["conformance_rate"] == 100
    noisy = mining.apply_filters(runs, {"model": ["scripted:noisy:3"], "conformant": ["false"]})
    assert noisy and not any(r["conformant"] for r in noisy)
    segments = mining.compare(
        synthetic,
        [
            {"name": "ref", "filters": {"model": ["scripted:reference"]}},
            {"name": "noisy", "filters": {"model": ["scripted:noisy:3"]}},
        ],
    )
    assert segments[0]["kpis"]["conformance_rate"] > segments[1]["kpis"]["conformance_rate"]
    options = mining.filter_options(synthetic)
    assert set(options["knowledge"]) == {"baseline", "document", "bpmn", "atoms"}


def test_dfg_variants_and_overlay(synthetic):
    reference = mining.apply_filters(synthetic.runs, {"model": ["scripted:reference"]})
    graph = mining.dfg(synthetic, reference)
    assert all(edge["in_model"] for edge in graph["edges"])
    start = next(n for n in graph["nodes"] if n["kind"] == "event" and n["id"].endswith("Start"))
    assert start["count"] == len(reference)
    variants = mining.variants(reference)
    assert len(variants) == 4 and sum(v["count"] for v in variants) == len(reference)
    agent = mining.dfg(synthetic, reference, level="agent")
    assert any("LLM" in node["id"] for node in agent["nodes"])
    noisy = mining.dfg(synthetic, synthetic.runs)
    assert any(not edge["in_model"] for edge in noisy["edges"])
    overlay = mining.model_overlay(reference)
    assert overlay["tasks"] and all(t["skipped"] == 0 for t in overlay["tasks"].values())


# --- Event-log exports ----------------------------------------------------------------------


def test_xes_export_is_well_formed(synthetic):
    runs = synthetic.runs[:6]
    root = ElementTree.fromstring(eventlog.to_xes(synthetic, runs))
    traces = root.findall("{*}trace")
    assert len(traces) == 6
    keys = {e.get("key") for e in traces[0].iter() if e.get("key")}
    assert {"concept:name", "time:timestamp", "lifecycle:transition"} <= keys


def test_signavio_upload_package(synthetic):
    archive = zipfile.ZipFile(io.BytesIO(eventlog.signavio_zip(synthetic, synthetic.runs)))
    assert {"events.csv", "cases.csv"} <= set(archive.namelist())
    events = list(csv.DictReader(io.StringIO(archive.read("events.csv").decode("utf-8"))))
    cases = list(csv.DictReader(io.StringIO(archive.read("cases.csv").decode("utf-8"))))
    assert {e["Case ID"] for e in events} <= {c["Case ID"] for c in cases}
    assert {e["Activity"] for e in events} <= set(bpmn.ACTIVITY_LABELS.values())
    timestamp = events[0]["Start Time"]
    assert len(timestamp) == len("2026-01-01 00:00:00.000") and timestamp[10] == " "


def test_conformance_csv_has_one_row_per_run(synthetic):
    rows = list(csv.DictReader(io.StringIO(eventlog.conformance_csv(synthetic.runs))))
    assert len(rows) == len(synthetic.runs)
    assert {"O1", "D1", "fitness"} <= set(rows[0])


# --- API ------------------------------------------------------------------------------------


def test_api_runs_a_scripted_experiment_and_never_exposes_keys(monkeypatch, tmp_path):
    testclient = pytest.importorskip("fastapi.testclient")
    from repair_agent import api

    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-value-123")
    monkeypatch.setattr(mining, "DATASET_ROOTS", [tmp_path])
    monkeypatch.setattr(api, "RUNS_ROOT", tmp_path, raising=False)
    client = testclient.TestClient(api.app)
    config = client.get("/api/config")
    assert config.status_code == 200 and "secret-value-123" not in config.text
    listed = client.get("/api/tools").json()
    assert len(listed) == 10 and sum(t["core"] for t in listed) == 7
    assert config.json()["default_tool_set"] == "core"

    session = client.post("/api/sap/sessions").json()
    case = client.get("/api/cases").json()[0]
    ok = client.post(
        f"/api/sap/sessions/{session['id']}/call",
        json={
            "tool": "register_ams_notification",
            "args": {
                "customer_number": case["customer"]["customer_number"],
                "items": case["items"],
            },
        },
    ).json()
    assert ok["ok"] is True
    bad = client.post(f"/api/sap/sessions/{session['id']}/call", json={"tool": "x", "args": {}})
    assert bad.json()["ok"] is False


def test_business_and_abm_agent_logs(synthetic):
    runs = synthetic.runs
    business = list(csv.DictReader(io.StringIO(eventlog.business_csv(synthetic, runs))))
    assert len(business) == sum(len(synthetic.events.get(r["run_id"], [])) for r in runs)

    text = eventlog.abm_csv(synthetic, runs)
    rows = list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0]) == eventlog.ABM_COLUMNS
    for run in runs:
        own = [row for row in rows if row["case_id"] == run["run_id"]]
        names = [row["concept:name"] for row in own]
        assert names[:2] == ["prompt", "agent_start"] and names[-1] == "agent_end"
        tools = [row for row in own if row["concept:name"] == "tool_call"]
        assert len(tools) == len(synthetic.events.get(run["run_id"], []))
        assert all(row["ai:tool_name"] and row["activity"] for row in tools)
        assert names.count("call_llm") == run["llm_turns"]
        assert {row["knowledge"] for row in own} == {run["knowledge"]}
        assert all(int(row["duration"]) >= 0 for row in own if row["duration"])


def test_api_replays_a_recorded_run(monkeypatch, synthetic):
    testclient = pytest.importorskip("fastapi.testclient")
    from repair_agent import api

    monkeypatch.setattr(mining, "DATASET_ROOTS", [synthetic.path.parent])
    client = testclient.TestClient(api.app)
    files = client.get("/api/config").json()["files"]
    assert files["knowledge"]["baseline"] is None and "\\" not in files["knowledge"]["atoms"]

    preview = client.post("/api/preview", json={"case_id": "REPAIR-001", "knowledge": "atoms"})
    body = preview.json()
    assert body["knowledge"] and body["knowledge"] in body["messages"][0]["content"]

    run = next(r for r in synthetic.runs if r["knowledge"] == "atoms")
    rows = client.post(
        f"/api/datasets/{synthetic.id}/runs", json={"filters": {"run_id": [run["run_id"]]}}
    ).json()
    assert [r["run_id"] for r in rows] == [run["run_id"]] and "tool_attempts" in rows[0]

    detail = client.get(f"/api/datasets/{synthetic.id}/runs/{run['run_id']}").json()
    assert detail["messages"] and detail["documents"]
    llm = [s for s in detail["steps"] if s["span"] == "LLM"]
    tool = [s for s in detail["steps"] if s["span"] == "TOOL"]
    assert len(llm) == run["llm_turns"] and all(s["activity"] for s in tool)
    assert [c["name"] for s in llm for c in s["calls"]] == [s["name"] for s in tool]

    export = client.get(
        f"/api/datasets/{synthetic.id}/export/abm",
        params={"filters": json.dumps({"run_id": [run["run_id"]]})},
    )
    assert run["run_id"][:8] in export.headers["content-disposition"]
    exported = list(csv.DictReader(io.StringIO(export.text)))
    assert {row["case_id"] for row in exported} == {run["run_id"]}

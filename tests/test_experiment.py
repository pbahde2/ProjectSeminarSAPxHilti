"""Offline experiments (v2 mock system). Only test doubles prescribe any sequence of calls."""

import csv
import json
import re
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from repair_agent import agent, bpmn, mining, tools
from repair_agent.__main__ import main
from repair_agent.inputs import (
    DEFAULT_INSTRUCTIONS,
    Case,
    build_messages,
    load_knowledge,
    read_prompt,
)
from repair_agent.scripted import DISTRACTORS
from repair_agent.tracing import business_events

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"
SAMPLE = ROOT / "cases/001.json"  # standard order, no packaging
COMPONENT = ROOT / "cases/003.json"  # component order, no packaging
CASE = Case.model_validate_json(SAMPLE.read_bytes())


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def only_experiment(root: Path) -> Path:
    [directory] = [p for p in root.iterdir() if p.is_dir()]
    return directory


def call(name, key, **args):
    return {"name": name, "id": key, "args": args}


def notification_args(case: Case = CASE) -> dict:
    return {
        "customer_number": case.customer.customer_number,
        "items": [item.model_dump() for item in case.items],
    }


@pytest.fixture
def model(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(agent, "init_chat_model", factory)
    return factory.return_value.bind_tools.return_value


def run(**kwargs):
    return agent.run_case(CASE, "Test", "baseline", None, agent.Settings("test:model", **kwargs))


# --- Tools ----------------------------------------------------------------------------------


def test_tool_sets():
    core = [spec["function"]["name"] for spec in tools.tool_schemas()]
    extended = [spec["function"]["name"] for spec in tools.tool_schemas("extended")]
    assert tools.DEFAULT_TOOL_SET == "core" and len(core) == 7 and len(extended) == 10
    assert core == sorted(core) and extended == sorted(tools.TOOLS)
    # The seven tools are exactly the activities of the reference BPMN model.
    model = bpmn.load(ROOT / "knowledge" / "model.bpmn")
    activities = {a for path in model.paths for a in path.activities}
    assert {tools.TOOLS[name].__name__ for name in core} == activities
    assert {tools.TOOLS[n].__name__ for n in set(extended) - set(core)} == set(DISTRACTORS)
    with pytest.raises(ValueError, match="Unknown tool set"):
        tools.tool_schemas("all")


def test_tool_documentation_says_what_not_when():
    names = [spec["function"]["name"] for spec in tools.tool_schemas("extended")]
    assert set(names) == set(tools.TOOL_RETURNS)
    # Public names differ from the activity names used for conformance checking.
    assert set(names).isdisjoint(tools.PUBLIC_NAMES)
    for spec in tools.tool_schemas("extended"):
        fn = spec["function"]
        assert fn["description"] == tools.TOOLS[fn["name"]].__doc__
        properties = fn["parameters"]["properties"]
        assert properties and set(properties) == set(fn["parameters"]["required"])
        assert all(field.get("description") for field in properties.values())
        # No process logic in the documentation (implement.txt).
        words = set(re.findall(r"[a-z]+", fn["description"].lower()))
        assert words.isdisjoint({"before", "after", "first", "then", "must", "only", "required"})


def test_ids_chain_between_tools_without_enforcing_order():
    with tools.mock_session() as system:
        notification = tools.TOOLS["register_ams_notification"](**notification_args())
        repair = tools.TOOLS["open_repair_order"](
            notification_id=notification["notification_id"],
            serial_numbers=[CASE.items[0].serial_number],
        )
        delivery = tools.TOOLS["issue_inbound_delivery_note"](
            repair_order_id=repair["repair_order_id"], serial_number=CASE.items[0].serial_number
        )
        # Unknown and wrongly typed references are accepted and only recorded.
        tools.TOOLS["email_repair_confirmation"](
            repair_order_id="4000000001", email=CASE.customer.email
        )
        tools.TOOLS["email_repair_confirmation"](
            repair_order_id=delivery["delivery_note_id"], email=CASE.customer.email
        )
    numbers = [d["number"] for d in system.documents]
    assert len(set(numbers)) == 5 and all(len(n) == 10 and n.isdigit() for n in numbers)
    assert numbers[0].startswith("3") and numbers[1].startswith("4")
    references = [d["references"] for d in system.documents]
    assert references[0] == []
    assert references[1][0] | {"exists": True, "type_matches": True} == references[1][0]
    assert references[3][0]["exists"] is False
    assert (references[4][0]["exists"], references[4][0]["type_matches"]) == (True, False)


def test_every_run_gets_a_fresh_reproducible_system():
    def numbers():
        with tools.mock_session() as system:
            tools.TOOLS["register_ams_notification"](**notification_args())
        return [d["number"] for d in system.documents]

    assert numbers() == numbers()
    with tools.mock_session() as outer, tools.mock_session() as inner:
        tools.TOOLS["register_ams_notification"](**notification_args())
    assert outer.documents == [] and len(inner.documents) == 1


def test_formats_are_validated_and_errors_reach_the_caller():
    system = tools.MockSystem()
    with pytest.raises(ValidationError):
        system.call("register_ams_notification", {"customer_number": CASE.customer.customer_number})
    with pytest.raises(ValidationError):
        system.call("register_ams_notification", {**notification_args(), "note": "unexpected"})
    with pytest.raises(ValidationError):
        system.call("email_repair_confirmation", {"repair_order_id": "4000000001", "email": "x"})
    with pytest.raises(ValueError, match="Unknown tool"):
        system.call("delete_everything", {})
    assert len(system.calls) == 4 and all("error" in c for c in system.calls)
    assert system.documents == []


# --- Cases, knowledge and prompts -----------------------------------------------------------


def test_balanced_repair_cases():
    cases = [
        Case.model_validate_json(p.read_bytes()) for p in sorted((ROOT / "cases").glob("*.json"))
    ]
    assert [c.case_id for c in cases] == [f"REPAIR-{i:03d}" for i in range(1, 21)]
    assert Counter((c.packaging_required, c.component_order) for c in cases) == {
        (False, False): 5,
        (True, False): 5,
        (False, True): 5,
        (True, True): 5,
    }
    for case in cases:
        assert (len(case.items) == 1) != case.component_order
        assert case.customer.email.endswith("@example.org")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["items"].append({**d["items"][0], "serial_number": "X-1"}), "exactly one"),
        (lambda d: d.update(order_type="component"), "at least two"),
        (lambda d: d.update(note="free text"), "Extra inputs"),
        (lambda d: d.update(packaging="crate"), "packaging"),
    ],
)
def test_case_schema_rejects_inconsistent_cases(change, message):
    data = CASE.model_dump()
    change(data)
    with pytest.raises(ValidationError, match=message):
        Case.model_validate(data)


def test_duplicate_serial_numbers_are_rejected():
    data = Case.model_validate_json(COMPONENT.read_bytes()).model_dump()
    data["items"][1]["serial_number"] = data["items"][0]["serial_number"]
    with pytest.raises(ValidationError, match="unique"):
        Case.model_validate(data)


def test_knowledge_configurations():
    assert load_knowledge(KNOWLEDGE, "baseline") is None
    raw = (KNOWLEDGE / "model.bpmn").read_text(encoding="utf-8")
    stripped = load_knowledge(KNOWLEDGE, "bpmn")
    assert load_knowledge(KNOWLEDGE, "bpmn_raw") == raw
    assert len(stripped) < len(raw) / 2
    assert "BPMNDiagram" not in stripped and "Create AMS Notification" in stripped
    assert len(json.loads(load_knowledge(KNOWLEDGE, "atoms"))) == 11
    assert "Repair" in load_knowledge(KNOWLEDGE, "document")


def test_knowledge_is_the_only_difference_between_conditions():
    instructions = read_prompt(DEFAULT_INSTRUCTIONS)
    messages = {
        name: build_messages(CASE, "Task", load_knowledge(KNOWLEDGE, name), instructions)
        for name in ("baseline", "document", "bpmn", "atoms")
    }
    users = {m[1]["content"] for m in messages.values()}
    assert len(users) == 1
    assert json.loads(users.pop()) == {"task": "Task", "case": CASE.model_dump()}
    assert messages["baseline"][0]["content"] == instructions
    for name in ("document", "bpmn", "atoms"):
        system = messages[name][0]["content"]
        assert system.startswith(instructions + "\n\nProcess knowledge:\n")
    # The generic instructions carry no process knowledge.
    assert not re.search(
        r"notification|repair order|packaging|delivery", instructions, re.IGNORECASE
    )


# --- Agent loop -----------------------------------------------------------------------------


@pytest.mark.parametrize("malformed", [False, True])
def test_multi_call_turn_runs_nothing_and_allows_retry(model, malformed):
    first = call("register_ams_notification", "1", **notification_args())
    second = call("open_repair_order", "2", notification_id="3000000001", serial_numbers=["A-1"])
    model.invoke.side_effect = [
        AIMessage(
            content="",
            tool_calls=[first] if malformed else [first, second],
            invalid_tool_calls=[{"id": "2", "name": "open_repair_order", "args": "{"}]
            if malformed
            else [],
        ),
        AIMessage(
            content="", tool_calls=[call("register_ams_notification", "3", **notification_args())]
        ),
        AIMessage(content="Done"),
    ]
    result = run()
    assert result["status"] == "completed_with_errors"
    [event] = business_events(result)
    assert (event["turn"], event["tool_call_id"]) == (2, "3")
    assert len(result["documents"]) == 1
    replies = result["spans"][2]["inputs"]["messages"][-2:]
    assert [m["tool_call_id"] for m in replies] == ["1", "2"]
    assert all(m["status"] == "error" and "one tool" in m["content"] for m in replies)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_parallel_calls_disabled_at_provider(model, provider):
    model.invoke.return_value = AIMessage(content="Done")
    agent.run_case(CASE, "Test", "baseline", None, agent.Settings(f"{provider}:model"))
    agent.init_chat_model.return_value.bind_tools.assert_called_once_with(
        tools.tool_schemas(), parallel_tool_calls=False
    )


def test_bad_calls_remain_visible_and_recoverable(model):
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("unavailable_tool", "1")]),
        AIMessage(
            content="",
            tool_calls=[call("register_ams_notification", "2", **notification_args(), x="y")],
        ),
        AIMessage(
            content="",
            invalid_tool_calls=[{"id": "3", "name": "open_repair_order", "args": "{bad"}],
        ),
        AIMessage(content="Stopped"),
    ]
    result = run()
    assert result["status"] == "completed_with_errors"
    events = list(business_events(result))
    assert len(events) == 3
    assert all(e["error"] and e["status"] == "error" for e in events)
    replies = [m for m in result["spans"][-1]["inputs"]["messages"] if m["type"] == "tool"]
    assert [m["status"] for m in replies] == ["error"] * 3
    assert result["documents"] == []


@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded", "refusal"])
def test_early_stop_is_not_reported_as_completed(model, reason):
    model.invoke.return_value = AIMessage(
        content="Partial", response_metadata={"stop_reason": reason}
    )
    result = run()
    assert result["status"] == "failed"
    assert reason in result["error"]


def test_model_failures_and_turn_limit(model):
    model.invoke.side_effect = TimeoutError("provider unavailable")
    failure = run()
    assert failure["status"] == "failed"
    assert failure["spans"][-1]["error"] == "TimeoutError: provider unavailable"
    assert list(business_events(failure)) == []
    model.invoke.side_effect = None
    model.invoke.return_value = AIMessage(content="", tool_calls=[call("missing", "0")])
    assert run(max_turns=2)["status"] == "turn_limit"


def test_token_usage_is_recorded(model):
    model.invoke.return_value = AIMessage(
        content="Done",
        usage_metadata={"input_tokens": 120, "output_tokens": 8, "total_tokens": 128},
    )
    result = run()
    assert result["spans"][1]["usage"]["input_tokens"] == 120


# --- Experiments ----------------------------------------------------------------------------


def test_scripted_reference_experiment_is_fully_conformant(tmp_path):
    cases = [str(ROOT / f"cases/{i:03d}.json") for i in (1, 3, 6, 8, 11, 16)]
    args = [*cases, "--model", "scripted:reference", "--knowledge", "all"]
    assert main([*args, "--output", str(tmp_path), "--name", "ref"]) == 0
    directory = only_experiment(tmp_path)
    assert directory.name.endswith("-ref")
    meta = read_json(directory / "experiment.json")
    assert meta["synthetic"] and meta["status"] == "finished"
    assert meta["runs_planned"] == 24 and set(meta["case_data"]) == {
        f"REPAIR-{i:03d}" for i in (1, 3, 6, 8, 11, 16)
    }
    rows = read_csv(directory / "runs.csv")
    assert len(rows) == 24 and len(list((directory / "traces").glob("*.json"))) == 24
    assert {r["knowledge"] for r in rows} == {"baseline", "document", "bpmn", "atoms"}
    dataset = mining.load_directory(directory)
    assert all(r["conformant"] for r in dataset.runs)
    assert all(r["checks"][k] is not False for r in dataset.runs for k in ("D1", "D2", "D3"))
    trace = dataset.trace(rows[0]["run_id"])
    assert trace["documents"] and trace["documents"][0]["activity"] == "create_ams_notification"
    events = read_csv(directory / "events.csv")
    assert all(e["activity"] and e["activity_id"] for e in events)


def test_noisy_model_produces_deviations_reproducibly(tmp_path):
    args = [str(SAMPLE), str(COMPONENT), "--model", "scripted:noisy:7", "--repeat", "5"]
    sequences = []
    for name in ("a", "b"):
        assert main([*args, "--output", str(tmp_path / name)]) == 0
        rows = read_csv(only_experiment(tmp_path / name) / "runs.csv")
        sequences.append([r["activity_sequence"] for r in rows])
    assert sequences[0] == sequences[1]
    dataset = mining.load_directory(only_experiment(tmp_path / "a"))
    assert not all(r["conformant"] for r in dataset.runs)
    assert any(r["deviations"] for r in dataset.runs)


def test_tool_set_switch(tmp_path):
    cases = [str(ROOT / f"cases/{i:03d}.json") for i in (1, 2, 3, 4)]
    args = [*cases, "--model", "scripted:noisy:3", "--repeat", "8"]
    distractors = {}
    for tool_set in ("core", "extended"):
        output = tmp_path / tool_set
        assert main([*args, "--tools", tool_set, "--output", str(output)]) == 0
        directory = only_experiment(output)
        meta = read_json(directory / "experiment.json")
        assert meta["tool_set"] == tool_set and meta["tools"] == list(tools.TOOL_SETS[tool_set])
        trace = read_json(next((directory / "traces").glob("*.json")))
        assert trace["tool_set"] == tool_set
        offered = {t["function"]["name"] for t in trace["spans"][0]["inputs"]["tools"]}
        assert offered == set(tools.TOOL_SETS[tool_set])
        events = read_csv(directory / "events.csv")
        distractors[tool_set] = {e["activity_id"] for e in events} & set(DISTRACTORS)
    assert not distractors["core"] and distractors["extended"]


def test_tools_outside_the_set_are_unknown(model):
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("revise_ams_notification", "1")]),
        AIMessage(content="Done"),
    ]
    result = run()
    [tool] = [s for s in result["spans"] if s["kind"] == "TOOL"]
    assert tool["status"] == "error" and "Unknown tool" in tool["error"]


def test_experiments_are_appended_and_never_replace_files(tmp_path):
    unrelated = tmp_path / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")
    args = [str(SAMPLE), "--model", "scripted:reference", "--output", str(tmp_path)]
    assert main([*args, "--name", "first"]) == 0
    assert main([*args, "--preview"]) == 0
    assert main([*args, "--name", "second"]) == 0
    directories = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
    assert len(directories) == 2 and directories[0].endswith("first")
    assert unrelated.read_text(encoding="utf-8") == "keep"


def test_failed_and_empty_runs_are_counted(model, tmp_path):
    model.invoke.side_effect = [TimeoutError("timeout"), AIMessage(content="No action")]
    args = [str(SAMPLE), "--model", "test:model", "--repeat", "2", "--output", str(tmp_path)]
    assert main(args) == 1
    directory = only_experiment(tmp_path)
    rows = read_csv(directory / "runs.csv")
    assert [row["status"] for row in rows] == ["failed", "completed"]
    assert [row["tool_attempts"] for row in rows] == ["0", "0"]
    assert read_csv(directory / "events.csv") == []
    dataset = mining.load_directory(directory)
    assert [r["conformant"] for r in dataset.runs] == [False, False]


def test_mlflow_round_trip(model, tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.chdir(tmp_path)
    model.invoke.side_effect = [
        AIMessage(
            content="", tool_calls=[call("register_ams_notification", "a", **notification_args())]
        ),
        AIMessage(content="Finished"),
    ]
    output = tmp_path / "out"
    assert main([str(SAMPLE), "--mlflow", "--output", str(output), "--model", "test:model"]) == 0
    [trace_file] = (only_experiment(output) / "traces").glob("*.json")
    run_data = read_json(trace_file)
    trace = mlflow.get_trace(run_data["mlflow_trace_id"])
    assert trace.info.tags["run_id"] == run_data["run_id"]
    assert [s.span_type for s in trace.data.spans] == ["AGENT", "LLM", "TOOL", "LLM"]
    assert trace.data.spans[2].outputs["notification_id"].startswith("3")

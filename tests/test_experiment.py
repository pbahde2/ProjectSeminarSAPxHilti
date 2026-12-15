"""Offline experiments. Only test doubles prescribe any sequence of calls."""

import csv
import json
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from pypdf import PdfReader, PdfWriter

from analysis import conformance
from repair_agent import agent, tools
from repair_agent.__main__ import main
from repair_agent.inputs import INSTRUCTIONS, Case, load_knowledge
from repair_agent.tracing import business_events

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "cases/001.json"
CASE = Case.model_validate_json(SAMPLE.read_bytes())
ADDITIONAL_ACTIVITIES = {
    "update_ams_notification",
    "send_packaging_order_confirmation",
    "create_replacement_order",
    "create_outbound_delivery_note",
    "create_return_order",
    "send_repair_status_update",
    "close_repair_order",
}


def example_args(name):
    schema = next(s["function"] for s in tools.TOOL_SCHEMAS if s["function"]["name"] == name)
    return {field: getattr(CASE, field) for field in schema["parameters"]["required"]}


def call(name, key, **args):
    if not args and name in tools.TOOLS:
        args = example_args(name)
    return {"name": name, "id": key, "args": args}


@pytest.fixture
def model(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(agent, "init_chat_model", factory)
    return factory.return_value.bind_tools.return_value


def run(**kwargs):
    return agent.run_case(CASE, "Test", "baseline", None, agent.Settings("test:model", **kwargs))


def test_direct_functions_and_documentation():
    names = [spec["function"]["name"] for spec in tools.TOOL_SCHEMAS]
    assert len(names) == len(tools.TOOLS) == 10
    activities = set(conformance.RANK) | {
        "send_packaging_order_confirmation",
        "create_outbound_delivery_note",
        "update_ams_notification",
    }
    assert set(names) == set(tools.TOOL_RETURNS)
    assert names == sorted(tools.TOOLS)
    assert {fn.__name__ for fn in tools.TOOLS.values()} == activities
    assert set(names).isdisjoint(activities)
    for spec in tools.TOOL_SCHEMAS:
        fn = spec["function"]
        tool = tools.TOOLS[fn["name"]]
        assert fn["description"] == tool.__doc__
        properties = fn["parameters"]["properties"]
        assert properties and set(properties) == set(fn["parameters"]["required"])
        assert all(field["description"] for field in properties.values())
        assert fn["parameters"]["additionalProperties"] is False
        args = example_args(fn["name"])
        result = tool(**args)
        assert set(result) == set(tools.TOOL_RETURNS[fn["name"]]["required"])
        assert result["status"] in {"created", "sent", "updated", "closed"}
        assert all(field in fn["description"] for field in result)
        assert any(result.get(key) == value for key, value in args.items())
        with pytest.raises(ValidationError):
            tool()
        with pytest.raises(ValidationError):
            tool(**{**args, next(iter(args)): " "})
        with pytest.raises(ValidationError):
            tool(**args, customer_id="unexpected")
    args = example_args("register_ams_notification")
    assert (
        tools.create_ams_notification(**args)["notification_id"]
        != tools.create_ams_notification(**args)["notification_id"]
    )


def test_balanced_repair_cases():
    files = sorted((ROOT / "cases").glob("*.json"))
    cases = [Case.model_validate_json(path.read_bytes()) for path in files]
    assert [c.case_id for c in cases] == [f"REPAIR-{i:03d}" for i in range(1, 21)]
    assert len({c.item for c in cases}) == 10
    assert Counter((c.packaging != "none", c.order_type == "component") for c in cases) == {
        (False, False): 5,
        (True, False): 5,
        (False, True): 5,
        (True, True): 5,
    }


def test_case_rejects_multiple_items():
    with pytest.raises(ValidationError, match="Extra inputs"):
        Case.model_validate({**json.loads(SAMPLE.read_text()), "items": ["a", "b"]})


def test_knowledge_replacement(tmp_path):
    assert load_knowledge(tmp_path, "baseline") is None
    for text in ("first version", "changed version"):
        (tmp_path / "atoms.json").write_text(text)
        assert load_knowledge(tmp_path, "atoms") == text


@pytest.mark.parametrize("field", ["packaging", "order_type"])
def test_case_categories_are_required(field):
    data = CASE.model_dump()
    del data[field]
    with pytest.raises(ValidationError, match="Field required"):
        Case.model_validate(data)
    data[field] = "unknown"
    with pytest.raises(ValidationError):
        Case.model_validate(data)


def test_fixed_atoms_take_precedence_without_reshuffling(tmp_path):
    original = [{"title": "first"}, {"title": "second"}]
    (tmp_path / "atoms.json").write_text(json.dumps(original))
    assert json.loads(load_knowledge(tmp_path, "atoms")) == original
    shuffled = original[::-1]
    (tmp_path / "atoms_shuffled.json").write_text(json.dumps(shuffled))
    for _ in range(2):
        assert json.loads(load_knowledge(tmp_path, "atoms")) == shuffled


def test_case_schema_rejects_notes_and_invalid_email():
    with pytest.raises(ValidationError) as exc:
        Case.model_validate({**CASE.model_dump(), "notes": "Example", "email": "invalid"})
    assert {e["loc"] for e in exc.value.errors()} == {("notes",), ("email",)}


def test_case_flags_are_visible_in_every_condition(capsys):
    files = sorted((ROOT / "cases").glob("*.json"))
    assert (
        main(
            [
                *map(str, files),
                "--knowledge-dir",
                str(ROOT / "knowledge"),
                "--knowledge",
                "all",
                "--preview",
            ]
        )
        == 0
    )
    preview = json.loads(capsys.readouterr().out)
    assert len(preview["prompts"]) == len(files) * 4
    assert preview["tools"] == tools.TOOL_SCHEMAS
    assert preview["returns"] == tools.TOOL_RETURNS
    for path in files:
        raw = json.loads(path.read_text())
        prompts = [p for p in preview["prompts"] if p["case_id"] == raw["case_id"]]
        assert {p["knowledge"] for p in prompts} == {"baseline", "document", "bpmn", "atoms"}
        for prompt in prompts:
            assert json.loads(prompt["messages"][1]["content"])["case"] == raw


@pytest.mark.parametrize("number", [1, 2, 3, 4])
def test_public_tool_names_score_as_process_activities(number, model, tmp_path):
    case = ROOT / f"cases/{number:03d}.json"
    names = ["register_ams_notification"]
    if number in (2, 4):
        names.append("order_packaging_material")
    names.append("open_repair_order")
    if number in (3, 4):
        names.extend(["issue_combined_inbound_delivery_note", "email_combined_repair_confirmation"])
    else:
        names.extend(["issue_inbound_delivery_note", "email_repair_confirmation"])
    model.invoke.side_effect = [
        *(AIMessage(content="", tool_calls=[call(name, str(i))]) for i, name in enumerate(names)),
        AIMessage(content="Finished"),
    ]
    assert main([str(case), "--model", "test:model", "--output", str(tmp_path)]) == 0
    events = conformance.read_csv(tmp_path / "events.csv")
    assert [row["tool"] for row in events] == names
    assert [row["activity_id"] for row in events] == conformance.expected_path(
        number in (2, 4), number in (3, 4)
    )
    [result] = conformance.evaluate(tmp_path)
    assert result["O1"] == 1 and not result["failed_checks"]


def test_enabled_extras_are_logged_and_scored_as_unnecessary(model, tmp_path):
    extras = [
        "email_packaging_confirmation",
        "issue_outbound_delivery_note",
        "revise_ams_notification",
    ]
    model.invoke.side_effect = [
        *(AIMessage(content="", tool_calls=[call(name, str(i))]) for i, name in enumerate(extras)),
        AIMessage(content="Finished"),
    ]
    assert main([str(SAMPLE), "--model", "test:model", "--output", str(tmp_path)]) == 0
    [result] = conformance.evaluate(tmp_path)
    assert result["tool_errors"] == 0
    assert set(result["unnecessary"].split(", ")) == {tools.TOOLS[name].__name__ for name in extras}
    assert not result["O4"]


def test_disabled_tools_are_rejected(model):
    disabled = [
        "email_repair_status_update",
        "finalize_repair_order",
        "open_replacement_order",
        "open_return_order",
    ]
    model.invoke.side_effect = [
        *(
            AIMessage(content="", tool_calls=[call(name, str(i))])
            for i, name in enumerate(disabled)
        ),
        AIMessage(content="Finished"),
    ]
    events = list(business_events(run()))
    assert [event["tool"] for event in events] == disabled
    assert all(event["status"] == "error" and "Unknown tool" in event["error"] for event in events)


def test_historical_extra_activities_are_scored_as_unnecessary():
    expected = conformance.expected_path(False, False)
    for name in ADDITIONAL_ACTIVITIES:
        checks = conformance.score([*expected, name], False, False)
        assert not checks["O1"] and not checks["O4"]


def test_document_pdf_precedes_markdown_and_reaches_preview(tmp_path, capsys):
    (tmp_path / "document.md").write_text("Legacy document", encoding="utf-8")
    assert load_knowledge(tmp_path, "document") == "Legacy document"
    pdf = tmp_path / "Dokument.pdf"
    pdf.write_bytes((ROOT / "knowledge" / pdf.name).read_bytes())
    pages = [page.extract_text(extraction_mode="layout").strip() for page in PdfReader(pdf).pages]
    expected = "\n\n".join(page for page in pages if page)
    assert expected
    assert (
        main(
            [str(SAMPLE), "--knowledge-dir", str(tmp_path), "--knowledge", "document", "--preview"]
        )
        == 0
    )
    [prompt] = json.loads(capsys.readouterr().out)["prompts"]
    assert prompt["messages"][0]["content"] == f"{INSTRUCTIONS}\n\nProcess knowledge:\n{expected}"
    assert load_knowledge(tmp_path, "baseline") is None


def test_unreadable_pdf_does_not_silently_use_markdown(tmp_path):
    (tmp_path / "document.md").write_text("Legacy document", encoding="utf-8")
    pdf = tmp_path / "Dokument.pdf"
    pdf.write_bytes(b"invalid pdf")
    with pytest.raises(ValueError, match="Could not read"):
        load_knowledge(tmp_path, "document")
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(pdf)
    with pytest.raises(ValueError, match="no extractable text"):
        load_knowledge(tmp_path, "document")
    writer.encrypt("test")
    writer.write(pdf)
    with pytest.raises(ValueError, match="encrypted"):
        load_knowledge(tmp_path, "document")


def test_comparison_isolation_and_export(tmp_path, monkeypatch):
    factories = []

    def make_model(name, **options):
        assert (name, options) == ("test:model", {"temperature": 0.1})
        instance = Mock()
        factories.append(instance)
        instance.bind_tools.return_value.invoke.side_effect = [
            AIMessage(content="", tool_calls=[call("email_repair_confirmation", "c1")]),
            AIMessage(content="", tool_calls=[call("email_repair_confirmation", "c2")]),
            AIMessage(content="Done"),
        ]
        return instance

    monkeypatch.setattr(agent, "init_chat_model", make_model)
    assert (
        main(
            [
                str(SAMPLE),
                "--model",
                "test:model",
                "--temperature",
                "0.1",
                "--knowledge-dir",
                str(ROOT / "knowledge"),
                "--knowledge",
                "all",
                "--repeat",
                "2",
                "--task",
                "Custom task",
                "--output",
                str(tmp_path),
            ]
        )
        == 0
    )
    runs = [json.loads(p.read_text()) for p in tmp_path.glob("*.json")]
    assert len({r["run_id"] for r in runs}) == len(factories) == 8
    assert {r["repetition"] for r in runs} == {1, 2}
    for instance, trace in zip(factories, runs, strict=True):
        instance.bind_tools.assert_called_once_with(tools.TOOL_SCHEMAS)
        assert trace["status"] == "completed"
        assert [s["kind"] for s in trace["spans"]] == ["AGENT", "LLM", "TOOL", "LLM", "TOOL", "LLM"]
        system, user = trace["spans"][1]["inputs"]["messages"]
        text = load_knowledge(ROOT / "knowledge", trace["knowledge"])
        assert system["content"] == INSTRUCTIONS + (
            f"\n\nProcess knowledge:\n{text}" if text else ""
        )
        assert json.loads(user["content"]) == {"case": CASE.model_dump(), "task": "Custom task"}
    with (tmp_path / "events.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 16
    assert [row["event_index"] for row in rows] == ["1", "2"] * 8
    assert all(row["tool"] == "email_repair_confirmation" for row in rows)
    assert all(row["activity"] == "Send Repair Order Confirmation" for row in rows)
    assert all(
        json.loads(row["inputs"]) == example_args("email_repair_confirmation") for row in rows
    )
    with (tmp_path / "runs.csv").open(newline="") as stream:
        assert all(
            json.loads(row["tool_sequence"]) == ["email_repair_confirmation"] * 2
            for row in csv.DictReader(stream)
        )
    assert {row["run_id"] for row in rows} == {r["run_id"] for r in runs}
    ids = [json.loads(row["outputs"])["confirmation_id"] for row in rows]
    assert ids[0] != ids[1] and ids == ids[:2] * 8


def test_no_activity_and_failed_runs_are_counted(model, tmp_path):
    model.invoke.side_effect = [TimeoutError("timeout"), AIMessage(content="No action")]
    assert (
        main([str(SAMPLE), "--model", "test:model", "--repeat", "2", "--output", str(tmp_path)])
        == 1
    )
    with (tmp_path / "runs.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["status"] for row in rows] == ["failed", "completed"]
    assert [row["tool_attempts"] for row in rows] == ["0", "0"]
    assert all(json.loads(row["tool_sequence"]) == [] for row in rows)
    with (tmp_path / "events.csv").open(newline="") as stream:
        assert not list(csv.DictReader(stream))


def test_only_latest_experiment_remains(model, tmp_path):
    args = [str(SAMPLE), "--model", "test:model", "--output", str(tmp_path)]
    note = tmp_path / "notes.json"
    note.write_text("{}")
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("register_ams_notification", "c1")]),
        AIMessage(content="Done"),
        AIMessage(content="Done"),
        AIMessage(content="Done"),
    ]
    assert main([*args, "--repeat", "2"]) == 0
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert len(conformance.evaluate(tmp_path)) == 2
    assert main([*args, "--preview"]) == 0
    with pytest.raises(SystemExit):
        main([*args, "--repeat", "0"])
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    assert main(args) == 0
    [latest] = conformance.evaluate(tmp_path)
    trace = latest["run_id"] + ".json"
    assert trace not in before
    assert latest["actual_sequence"] == ""
    assert "batch_id" not in latest
    assert {p.name for p in tmp_path.iterdir()} == {note.name, trace, "events.csv", "runs.csv"}
    assert note.read_text() == "{}"


def test_interrupted_comparison_preserves_previous_experiment(model, tmp_path):
    args = [str(SAMPLE), "--model", "test:model", "--output", str(tmp_path)]
    model.invoke.side_effect = [
        AIMessage(content="Done"),
        AIMessage(content="Done"),
        KeyboardInterrupt(),
    ]
    assert main(args) == 0
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(KeyboardInterrupt):
        main([*args, "--repeat", "2"])
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize("filename", ["events.csv", "runs.csv", "mlflow.db"])
def test_unrelated_files_are_not_replaced(model, tmp_path, filename):
    unrelated = tmp_path / filename
    unrelated.write_text("unrelated")
    with pytest.raises(SystemExit):
        main([str(SAMPLE), "--model", "test:model", "--output", str(tmp_path)])
    assert unrelated.read_text() == "unrelated"
    model.invoke.assert_not_called()


def test_component_case_has_one_conversation_and_no_prescribed_path(model, tmp_path):
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("issue_inbound_delivery_note", "a")]),
        AIMessage(content="", tool_calls=[call("unavailable_tool", "b")]),
        AIMessage(content="", tool_calls=[call("order_packaging_material", "c")]),
        AIMessage(content="Finished"),
    ]
    case = ROOT / "cases/003.json"
    assert main([str(case), "--model", "test:model", "--output", str(tmp_path)]) == 0
    [path] = tmp_path.glob("*.json")
    result = json.loads(path.read_text())
    assert result["component_order"] and not result["packaging_required"]
    assert result["status"] == "completed_with_errors"
    assert model.invoke.call_count == 4
    visible = json.loads(result["spans"][1]["inputs"]["messages"][1]["content"])["case"]
    assert visible["order_type"] == "component"
    assert visible["packaging"] == "none"
    assert visible["item"] == "led head"
    assert "delivery_note_id" in json.loads(result["spans"][3]["inputs"]["messages"][-1]["content"])
    with (tmp_path / "runs.csv").open(newline="") as stream:
        [row] = csv.DictReader(stream)
    assert row["component_order"] == "True" and row["packaging_required"] == "False"
    assert json.loads(row["tool_sequence"]) == [
        "issue_inbound_delivery_note",
        "order_packaging_material",
    ]
    assert (row["tool_attempts"], row["tool_errors"]) == ("3", "1")
    assert [event["status"] for event in business_events(result)] == ["ok", "error", "ok"]


def test_every_tool_takes_one_simple_case_value():
    for path in (ROOT / "cases").glob("*.json"):
        case = Case.model_validate_json(path.read_bytes())
        for spec in tools.TOOL_SCHEMAS:
            fn = spec["function"]
            [field] = fn["parameters"]["required"]
            assert field in {"email", "item", "packaging", "fault"}
            value = getattr(case, field)
            result = tools.TOOLS[fn["name"]](**{field: value})
            assert result[field] == value


@pytest.mark.parametrize("malformed", [False, True])
def test_multi_call_turn_runs_nothing_and_allows_retry(model, malformed):
    first = call("register_ams_notification", "1")
    second = call("open_repair_order", "2")
    model.invoke.side_effect = [
        AIMessage(
            content="",
            tool_calls=[first] if malformed else [first, second],
            invalid_tool_calls=[{"id": "2", "name": "open_repair_order", "args": "{"}]
            if malformed
            else [],
        ),
        AIMessage(content="", tool_calls=[call("register_ams_notification", "3")]),
        AIMessage(content="Done"),
    ]
    result = run()
    assert result["status"] == "completed_with_errors"
    [event] = business_events(result)
    assert (event["turn"], event["tool_call_id"]) == (2, "3")
    replies = result["spans"][2]["inputs"]["messages"][-2:]
    assert [m["tool_call_id"] for m in replies] == ["1", "2"]
    assert all(m["status"] == "error" and "one tool" in m["content"] for m in replies)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_parallel_calls_disabled_at_provider(model, provider):
    model.invoke.return_value = AIMessage(content="Done")
    agent.run_case(CASE, "Test", "baseline", None, agent.Settings(f"{provider}:model"))
    agent.init_chat_model.return_value.bind_tools.assert_called_once_with(
        tools.TOOL_SCHEMAS, parallel_tool_calls=False
    )


def test_bad_calls_remain_visible_and_recoverable(model):
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("unavailable_tool", "1")]),
        AIMessage(content="", tool_calls=[call("register_ams_notification", "2", unexpected="x")]),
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
    assert json.loads(events[2]["inputs"]) == "{bad"
    replies = [m for m in result["spans"][-1]["inputs"]["messages"] if m["type"] == "tool"]
    assert [m["status"] for m in replies] == ["error"] * 3


@pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded", "refusal"])
def test_claude_early_stop_is_not_reported_as_completed(model, reason):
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


def test_mlflow_round_trip(model, tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.chdir(tmp_path)
    model.invoke.side_effect = [
        AIMessage(content="", tool_calls=[call("order_packaging_material", "a")]),
        AIMessage(content="Finished"),
    ]
    assert main([str(SAMPLE), "--mlflow", "--output", str(tmp_path), "--model", "test:model"]) == 0
    [path] = tmp_path.glob("*.json")
    run_data = json.loads(path.read_text())
    trace = mlflow.get_trace(run_data["mlflow_trace_id"])
    assert trace.info.tags["run_id"] == run_data["run_id"]
    assert [s.span_type for s in trace.data.spans] == ["AGENT", "LLM", "TOOL", "LLM"]
    assert trace.data.spans[2].outputs["packaging_order_id"].startswith("PKG-")

    model.invoke.side_effect = [AIMessage(content="Done"), AIMessage(content="Done")]
    args = [str(SAMPLE), "--output", str(tmp_path), "--model", "test:model"]
    assert main([*args, "--mlflow"]) == 0
    [latest] = tmp_path.glob("*.json")
    latest_id = json.loads(latest.read_text())["mlflow_trace_id"]
    assert mlflow.get_trace(latest_id) is not None
    assert mlflow.get_trace(run_data["mlflow_trace_id"]) is None
    assert main(args) == 0
    assert not (tmp_path / "mlflow.db").exists()

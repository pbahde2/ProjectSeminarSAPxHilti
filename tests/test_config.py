"""Use temporary credentials and a fake provider. Never read a developer's .env."""

import json
import os
from pathlib import Path
from unittest.mock import call, patch
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage

from repair_agent.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = str(ROOT / "cases/001.json")


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with patch.dict(os.environ), patch("repair_agent.agent.init_chat_model") as factory:
        for key in (
            "REPAIR_MODELS",
            "REPAIR_MODEL",
            "REPAIR_EFFORT",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "PYTHON_DOTENV_DISABLED",
        ):
            os.environ.pop(key, None)
        factory.return_value.bind_tools.return_value.invoke.return_value = AIMessage(content="Done")
        yield factory


def test_local_configuration_and_precedence(provider):
    key = uuid4().hex
    Path(".env").write_text(f"REPAIR_MODEL=openai:from-file\nOPENAI_API_KEY={key}\n")
    assert main([SAMPLE]) == 0
    provider.assert_called_once_with("openai:from-file")
    assert os.environ["OPENAI_API_KEY"] == key
    os.environ.update(REPAIR_MODEL="test:from-shell", OPENAI_API_KEY="shell-value")
    assert main([SAMPLE]) == 0
    provider.assert_called_with("test:from-shell")
    assert os.environ["OPENAI_API_KEY"] == "shell-value"
    assert main([SAMPLE, "--model", "test:from-cli"]) == 0
    provider.assert_called_with("test:from-cli")


def test_template_and_provider_switching(provider, capsys):
    Path(".env").write_bytes((ROOT / ".env.example").read_bytes())
    assert main([SAMPLE, "--preview"]) == 0
    with pytest.raises(SystemExit) as exc:
        main([SAMPLE])
    assert exc.value.code == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    provider.assert_not_called()
    assert not Path("runs").exists()
    os.environ["ANTHROPIC_API_KEY"] = uuid4().hex
    assert main([SAMPLE]) == 0
    assert provider.call_args_list == [
        call("anthropic:claude-haiku-5-5", output_config={"effort": "high"}),
        call("anthropic:claude-haiku-5-5", output_config={"effort": "low"}),
        call("anthropic:claude-haiku-5-5", thinking={"type": "disabled"}),
    ]
    openai = [SAMPLE, "--model", "openai:gpt-4.1-mini"]
    with pytest.raises(SystemExit):
        main(openai)
    assert "OPENAI_API_KEY" in capsys.readouterr().err
    os.environ["OPENAI_API_KEY"] = uuid4().hex
    assert main(openai) == 0
    provider.assert_called_with("openai:gpt-4.1-mini")
    assert main([SAMPLE, "--model", "ollama:local"]) == 0


@pytest.mark.parametrize("name", ["anthropic", "openai"])
@pytest.mark.parametrize("stage", ["init", "invoke"])
def test_api_key_stays_out_of_errors_and_logs(provider, capsys, stage, name):
    key = uuid4().hex
    Path(".env").write_text(f"REPAIR_MODEL={name}:example\n{name.upper()}_API_KEY={key}\n")
    failing_call = (
        provider if stage == "init" else provider.return_value.bind_tools.return_value.invoke
    )
    failing_call.side_effect = ValueError(f"Bad credential {key}")
    assert main([SAMPLE]) == 1
    output = capsys.readouterr()
    assert "Credentials redacted" in output.out
    assert key not in output.out + output.err
    [experiment] = Path("runs").iterdir()
    logs = [path for path in experiment.rglob("*") if path.is_file()]
    # experiment.json, runs.csv, events.csv and one trace
    assert len(logs) == 4
    assert all(key not in path.read_text(encoding="utf-8") for path in logs)


def test_model_list_preview_and_override(provider, capsys):
    os.environ["REPAIR_MODELS"] = "anthropic:a@low, anthropic:a@high, anthropic:b@low"
    args = [
        SAMPLE,
        "--knowledge",
        "all",
        "--knowledge-dir",
        str(ROOT / "knowledge"),
        "--repeat",
        "2",
        "--preview",
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["executions"] == 24
    assert main([*args, "--model", "anthropic:a@medium"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["executions"] == 8
    assert preview["models"] == [{"model": "anthropic:a", "effort": "medium"}]
    provider.assert_not_called()


@pytest.mark.parametrize(
    "spec",
    [
        "anthropic:a@low,anthropic:a@low",
        "anthropic:a@bad",
        "anthropic:a@low,openai:b",
        "anthropic:a@low,",
    ],
)
def test_invalid_list_or_missing_key_stops_before_execution(provider, spec):
    os.environ.update(REPAIR_MODELS=spec, ANTHROPIC_API_KEY="dummy")
    with pytest.raises(SystemExit):
        main([SAMPLE])
    provider.assert_not_called()
    assert not Path("runs").exists()

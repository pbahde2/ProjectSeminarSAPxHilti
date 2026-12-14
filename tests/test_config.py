"""Use temporary credentials and a fake provider. Never read a developer's .env."""

import os
from pathlib import Path
from unittest.mock import patch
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
    provider.assert_called_once_with("anthropic:claude-haiku-5-5", output_config={"effort": "low"})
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
    logs = list(Path("runs").iterdir())
    assert len(logs) == 3
    assert all(key not in path.read_text() for path in logs)

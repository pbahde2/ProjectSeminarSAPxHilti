"""Provider-independent, sequential tool calling with no business routing."""

import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from uuid import uuid4

from langchain.chat_models import init_chat_model
from langchain_core.messages import ToolMessage, convert_to_messages

from .inputs import Case, build_messages
from .scripted import ScriptedChatModel, is_scripted
from .tools import DEFAULT_TOOL_SET, mock_session, tool_schemas, toolbox
from .tracing import Trace


@dataclass(frozen=True)
class Settings:
    model: str
    temperature: float | None = None
    max_turns: int = 20
    effort: str | None = None


class TurnLimit(Exception):
    """The model did not finish within the configured number of turns."""


@contextmanager
def _protect_provider_errors():
    """Prevent SDK errors echoing a configured API key into the console or trace."""
    try:
        yield
    except Exception as exc:
        message = str(exc)
        if any(
            value and value in message
            for name, value in os.environ.items()
            if name.endswith(("_API_KEY", "_API_TOKEN", "_ACCESS_TOKEN"))
        ):
            raise RuntimeError(
                f"{type(exc).__name__} from the model provider. Credentials redacted."
            ) from None
        raise


def _call_tool(call: dict, turn: int, trace: Trace, tools: dict) -> ToolMessage:
    name = call.get("name") or "unknown"
    call_id = call.get("id") or uuid4().hex
    args = call.get("args")
    try:
        with trace.span("TOOL", name, args, turn=turn, tool_call_id=call_id) as span:
            tool = tools.get(name)
            if tool is not None:
                span["activity_id"] = tool.__name__
            if call.get("type") == "invalid_tool_call" or not isinstance(args, dict):
                raise ValueError(f"Invalid tool arguments: {call.get('error') or args}")
            if tool is None:
                raise ValueError(f"Unknown tool: {name}")
            output = tool(**args)
            span["outputs"] = output
    except ValueError as exc:
        # Return malformed arguments and schema errors to the model for recovery.
        return ToolMessage(
            content=json.dumps({"error": str(exc)}), name=name, tool_call_id=call_id, status="error"
        )
    return ToolMessage(content=json.dumps(output), name=name, tool_call_id=call_id)


def _execute(settings: Settings, initial: list[dict], trace: Trace, tool_set: str) -> str:
    tools, schemas = toolbox(tool_set), tool_schemas(tool_set)
    options = {} if settings.temperature is None else {"temperature": settings.temperature}
    if settings.effort == "disabled":
        options["thinking"] = {"type": "disabled"}
    elif settings.effort:
        options["output_config"] = {"effort": settings.effort}
    binding = {}
    if settings.model.startswith(("anthropic:", "openai:")):
        binding["parallel_tool_calls"] = False
    with _protect_provider_errors():
        if is_scripted(settings.model):
            meta = trace.data
            salt = f"{meta.get('case_id')}|{meta.get('knowledge')}|{meta.get('repetition')}"
            model = ScriptedChatModel.from_name(settings.model, salt).bind_tools(schemas)
        else:
            model = init_chat_model(settings.model, **options).bind_tools(schemas, **binding)
    history = convert_to_messages(initial)
    for turn in range(1, settings.max_turns + 1):
        inputs = {"messages": [m.model_dump(mode="json") for m in history]}
        with trace.span("LLM", settings.model, inputs, turn=turn) as span:
            with _protect_provider_errors():
                reply = model.invoke(history)
            span["outputs"] = reply.model_dump(mode="json")
            if reply.usage_metadata:
                span["usage"] = dict(reply.usage_metadata)
            span["tool_calls"] = [
                c.get("name") for c in reply.tool_calls + reply.invalid_tool_calls
            ]
            reason = reply.response_metadata.get("finish_reason") or reply.response_metadata.get(
                "stop_reason"
            )
            if reason in {
                "length",
                "content_filter",
                "max_tokens",
                "model_context_window_exceeded",
                "refusal",
            }:
                raise RuntimeError(f"Model stopped early: {reason}")

        calls = reply.tool_calls + reply.invalid_tool_calls
        if not calls:
            return reply.text
        history.append(reply)
        if len(calls) > 1:
            # Answer every call ID so the provider can accept a corrected next turn.
            error = "No tools ran. Request at most one tool per turn."
            span["rejection"] = error
            for call in calls:
                history.append(
                    ToolMessage(
                        content=json.dumps({"error": error}),
                        tool_call_id=call.get("id") or uuid4().hex,
                        status="error",
                    )
                )
            continue
        history.append(_call_tool(calls[0], turn, trace, tools))
    raise TurnLimit(f"Reached {settings.max_turns} model turns")


def run_case(
    case: Case,
    task: str,
    configuration: str,
    knowledge: str | None,
    settings: Settings,
    repetition: int = 1,
    use_mlflow: bool = False,
    instructions: str = "",
    experiment_id: str | None = None,
    listener=None,
    tool_set: str = DEFAULT_TOOL_SET,
) -> dict:
    """Start a fresh conversation and mock system. Preserve traces even on failure."""
    trace = Trace(
        {
            "experiment_id": experiment_id,
            **case.attributes(),
            "knowledge": configuration,
            "repetition": repetition,
            "synthetic": is_scripted(settings.model),
            **asdict(settings),
            "tool_set": tool_set,
        },
        use_mlflow,
        listener,
    )
    run = trace.data
    messages = build_messages(case, task, knowledge, instructions)
    system = None
    try:
        with (
            mock_session() as system,
            trace.span(
                "AGENT", "repair_agent", {"messages": messages, "tools": tool_schemas(tool_set)}
            ) as root,
        ):
            root["outputs"] = {"answer": _execute(settings, messages, trace, tool_set)}
    except Exception as exc:  # noqa: BLE001 - preserve failures across provider SDKs
        run["status"] = "turn_limit" if isinstance(exc, TurnLimit) else "failed"
        run["error"] = f"{type(exc).__name__}: {exc}"
    else:
        errors = any(s["status"] == "error" or "rejection" in s for s in run["spans"])
        run["status"] = "completed_with_errors" if errors else "completed"
    # Document register of the simulated system, for the Mock S/4HANA view.
    run["documents"] = system.documents if system is not None else []
    return run

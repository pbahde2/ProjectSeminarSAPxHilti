"""Offline test double for the language model. SYNTHETIC DATA, never experiment results.

``scripted:reference`` follows the reference BPMN path for the case and passes correct values.
``scripted:noisy`` (optionally ``scripted:noisy:<seed>``) starts from the same path and injects
random deviations (skipped, swapped, inserted or wrong-branch activities and wrong document
numbers). Both let the agent loop, tracing, event logs, mining views and UI be exercised without
an API key. The model names make these runs easy to identify and filter out.

This module knows the process. That is acceptable only because it is a test double that
replaces the language model. The real agent, the tools and the prompts stay process-agnostic.
"""

import json
from random import Random
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from . import bpmn
from .inputs import ROOT, Case

MODEL_FILE = ROOT / "knowledge" / "model.bpmn"
DISTRACTORS = (
    "update_ams_notification",
    "send_packaging_order_confirmation",
    "create_outbound_delivery_note",
)
SWAP_BRANCH = {
    "create_inbound_delivery_note": "create_consolidated_inbound_delivery_note",
    "create_consolidated_inbound_delivery_note": "create_inbound_delivery_note",
    "send_repair_order_confirmation": "send_consolidated_repair_order_confirmation",
    "send_consolidated_repair_order_confirmation": "send_repair_order_confirmation",
}


def is_scripted(model: str) -> bool:
    return model.startswith("scripted:")


def reference_plan(case: Case) -> list[str]:
    model = bpmn.load(MODEL_FILE)
    return list(model.path_for(case.attributes()).activities)


def noisy_plan(plan: list[str], random: Random, distractors=DISTRACTORS) -> list[str]:
    plan = list(plan)
    if random.random() < 0.2 and len(plan) > 2:
        plan.pop(random.randrange(1, len(plan)))
    if random.random() < 0.2 and len(plan) > 2:
        i = random.randrange(len(plan) - 1)
        plan[i], plan[i + 1] = plan[i + 1], plan[i]
    if random.random() < 0.15:
        plan = [SWAP_BRANCH.get(a, a) for a in plan]
    # Draw even without distractors, so a seed gives the same other deviations in both tool sets.
    if random.random() < 0.15 and distractors:
        plan.insert(random.randrange(1, len(plan) + 1), random.choice(distractors))
    if random.random() < 0.1:
        if "create_packaging_order" in plan:
            plan.remove("create_packaging_order")
        else:
            plan.insert(1, "create_packaging_order")
    if random.random() < 0.05:
        plan.append(plan[-1])
    return plan


def arguments(activity: str, case: Case, documents: dict, wrong_reference: bool) -> dict:
    serials = [item.serial_number for item in case.items]

    def ref(key: str) -> str:
        return "1000000001" if wrong_reference else documents.get(key, "unknown")

    match activity:
        case "create_ams_notification":
            return {
                "customer_number": case.customer.customer_number,
                "items": [item.model_dump() for item in case.items],
            }
        case "create_packaging_order":
            return {
                "notification_id": ref("notification_id"),
                "packaging": case.packaging,
                "ship_to": case.customer.ship_to,
            }
        case "create_repair_order":
            return {"notification_id": ref("notification_id"), "serial_numbers": serials}
        case "create_inbound_delivery_note" | "create_outbound_delivery_note":
            return {"repair_order_id": ref("repair_order_id"), "serial_number": serials[0]}
        case "create_consolidated_inbound_delivery_note":
            return {"repair_order_id": ref("repair_order_id"), "serial_numbers": serials}
        case "send_repair_order_confirmation" | "send_consolidated_repair_order_confirmation":
            return {"repair_order_id": ref("repair_order_id"), "email": case.customer.email}
        case "update_ams_notification":
            return {
                "notification_id": ref("notification_id"),
                "serial_number": serials[0],
                "fault": case.items[0].fault,
            }
        case "send_packaging_order_confirmation":
            return {"packaging_order_id": ref("packaging_order_id"), "email": case.customer.email}
    raise ValueError(activity)


class ScriptedChatModel(BaseChatModel):
    """Deterministic or seeded-random tool-calling policy that mimics a chat model."""

    policy: str = "reference"
    seed: int | None = None
    # Distinguishes runs (case, knowledge, repetition) so that a fixed seed does not give
    # every run the same plan, while the experiment as a whole stays reproducible.
    salt: str = ""
    plan: list[str] | None = None
    random: Any = None
    # Public tool names bound by the agent. None means all registered tools.
    available: frozenset[str] | None = None

    @classmethod
    def from_name(cls, model: str, salt: str = "") -> "ScriptedChatModel":
        _, _, spec = model.partition(":")
        policy, _, seed = spec.partition(":")
        if policy not in ("reference", "noisy"):
            raise ValueError("Use scripted:reference or scripted:noisy[:seed]")
        return cls(policy=policy, seed=int(seed) if seed else None, salt=salt)

    @property
    def _llm_type(self) -> str:
        return f"scripted-{self.policy}"

    def bind_tools(self, tools, **kwargs):
        names = frozenset(t["function"]["name"] for t in tools)
        return self.model_copy(update={"available": names})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        from .tools import PUBLIC_NAMES

        user = next(m for m in messages if isinstance(m, HumanMessage))
        case = Case.model_validate(json.loads(user.content)["case"])
        if self.random is None:
            self.random = Random(None if self.seed is None else f"{self.seed}|{self.salt}")
        if self.plan is None:
            plan = reference_plan(case)
            distractors = [
                a
                for a in DISTRACTORS
                if self.available is None or PUBLIC_NAMES[a] in self.available
            ]
            self.plan = (
                noisy_plan(plan, self.random, distractors) if self.policy == "noisy" else plan
            )
        documents, done = {}, 0
        for message in messages:
            if isinstance(message, ToolMessage):
                done += 1
                try:
                    documents.update(json.loads(message.content))
                except (TypeError, ValueError):
                    pass
        if done >= len(self.plan):
            text = f"Finished {done} activities for {case.case_id}. [synthetic scripted run]"
            reply = AIMessage(content=text, response_metadata={"finish_reason": "stop"})
        else:
            activity = self.plan[done]
            wrong = self.policy == "noisy" and done > 0 and self.random.random() < 0.08
            reply = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": PUBLIC_NAMES[activity],
                        "args": arguments(activity, case, documents, wrong),
                        "id": f"call_{done + 1}",
                        "type": "tool_call",
                    }
                ],
                response_metadata={"finish_reason": "tool_calls"},
            )
        return ChatResult(generations=[ChatGeneration(message=reply)])

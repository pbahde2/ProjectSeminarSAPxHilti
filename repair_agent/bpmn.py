"""Read the reference BPMN model: prompt-ready XML, activity labels and allowed paths.

The conformance analysis derives the expected behaviour from ``knowledge/model.bpmn`` instead
of a hand-written sequence, so that a corrected model export changes the evaluation as well.
"""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"
DI_NS = "http://www.omg.org/spec/BPMN/20100524/DI"
_Q = f"{{{BPMN_NS}}}"
TASK_TAGS = {"task", "serviceTask", "userTask", "manualTask", "scriptTask", "sendTask"}
GATEWAY_TAGS = {"exclusiveGateway", "inclusiveGateway", "parallelGateway", "eventBasedGateway"}

# Activity ID (= mock function name) -> business activity label as written in the BPMN model.
# The labels are used in the event logs so that a log uploaded to a process mining tool
# matches the model element names. Extra tools that are not part of the model are listed too.
MODEL_ACTIVITIES = {
    "create_ams_notification": "Create AMS Notification",
    "create_packaging_order": "Create Packaging Order",
    "create_repair_order": "Create Repair Order",
    "create_inbound_delivery_note": "Create Inbound Delivery Note",
    "create_consolidated_inbound_delivery_note": "Create Consolidated Inbound Delivery (Note)",
    "send_repair_order_confirmation": "Send Repair Order Confirmation (AMS1 Email)",
    "send_consolidated_repair_order_confirmation": (
        "Send Consolidated Repair Order Confirmation (AMS1 Email)"
    ),
}
EXTRA_ACTIVITIES = {
    "update_ams_notification": "Update AMS Notification",
    "send_packaging_order_confirmation": "Send Packaging Order Confirmation",
    "create_outbound_delivery_note": "Create Outbound Delivery Note",
    "create_replacement_order": "Create Replacement Order",
    "create_return_order": "Create Return Order",
    "send_repair_status_update": "Send Repair Status Update",
    "close_repair_order": "Close Repair Order",
}
ACTIVITY_LABELS = {**MODEL_ACTIVITIES, **EXTRA_ACTIVITIES}

# Gateway question -> boolean case attribute that answers it ("yes" = True).
GATEWAY_ATTRIBUTES = {
    "packaging material required?": "packaging_required",
    "component order or bulk order?": "component_order",
}


def clean(text: str | None) -> str:
    """Collapse the line breaks Signavio stores in element names."""
    return re.sub(r"\s+", " ", text or "").strip()


def _key(label: str) -> str:
    return re.sub(r"\s*\([^)]*\)", "", clean(label)).lower()


_BY_KEY = {_key(label): activity for activity, label in ACTIVITY_LABELS.items()}


def activity_id(label: str) -> str | None:
    """Map a BPMN task name such as 'Create Consolidated Inbound Delivery (Note)' to its ID."""
    return _BY_KEY.get(_key(label))


def activity_label(activity: str) -> str:
    return ACTIVITY_LABELS.get(activity, activity.replace("_", " ").title().replace("Ams", "AMS"))


@dataclass(frozen=True)
class ModelPath:
    """One start-to-end path through the model and the gateway answers that select it."""

    activities: tuple[str, ...]
    decisions: dict = field(hash=False, compare=False)

    def matches(self, attributes: dict) -> bool:
        return all(attributes.get(key) == value for key, value in self.decisions.items())


@dataclass(frozen=True)
class ProcessModel:
    name: str
    tasks: dict  # BPMN element ID -> activity ID
    paths: tuple[ModelPath, ...]
    xml: str

    @property
    def activities(self) -> list[str]:
        return list(dict.fromkeys(a for p in self.paths for a in p.activities))

    def path_for(self, attributes: dict) -> ModelPath:
        matching = [p for p in self.paths if p.matches(attributes)]
        if len(matching) != 1:
            raise ValueError(f"Case attributes {attributes} select {len(matching)} model paths")
        return matching[0]

    def precedence(self) -> set[tuple[str, str]]:
        """Pairs (a, b) where a occurs before b on some path: the model's ordering relation."""
        pairs = set()
        for path in self.paths:
            for i, left in enumerate(path.activities):
                pairs.update((left, right) for right in path.activities[i + 1 :])
        return pairs


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(xml: str) -> ProcessModel:
    root = ET.fromstring(xml)
    process = root.find(f".//{_Q}process")
    if process is None:
        raise ValueError("No BPMN process element found")
    nodes, outgoing, incoming = {}, {}, {}
    for element in process.iter():
        tag = _local(element.tag)
        if tag == "sequenceFlow":
            flow = (element.get("targetRef"), clean(element.get("name")).lower())
            outgoing.setdefault(element.get("sourceRef"), []).append(flow)
            incoming.setdefault(element.get("targetRef"), []).append(element.get("sourceRef"))
        elif tag in TASK_TAGS or tag in GATEWAY_TAGS or tag.endswith("Event"):
            nodes[element.get("id")] = (tag, clean(element.get("name")))

    tasks = {}
    for node_id, (tag, name) in nodes.items():
        if tag in TASK_TAGS:
            activity = activity_id(name)
            if activity is None:
                raise ValueError(f"BPMN task {name!r} has no matching mock activity")
            tasks[node_id] = activity

    sources = [n for n in nodes if n not in incoming]
    if not sources:
        raise ValueError("The BPMN process has no start node")
    paths = []

    def walk(node: str, trail: list[str], decisions: dict, seen: set[str]):
        if node in seen:
            raise ValueError("Loops are not supported in the reference model")
        tag, name = nodes[node]
        if node in tasks:
            trail = [*trail, tasks[node]]
        branches = outgoing.get(node, [])
        if not branches:
            paths.append(ModelPath(tuple(trail), decisions))
            return
        if tag == "parallelGateway" or (tag == "inclusiveGateway" and len(branches) > 1):
            raise ValueError("Only exclusive branching is supported in the reference model")
        attribute = GATEWAY_ATTRIBUTES.get(name.lower()) if len(branches) > 1 else None
        for target, label in branches:
            choice = dict(decisions)
            if attribute is not None:
                if label not in ("yes", "no"):
                    raise ValueError(f"Gateway {name!r} needs yes/no labels, found {label!r}")
                choice[attribute] = label == "yes"
            elif len(branches) > 1:
                raise ValueError(f"Gateway {name!r} is not mapped to a case attribute")
            walk(target, trail, choice, seen | {node})

    for source in sources:
        walk(source, [], {}, set())
    name = clean(process.get("name")) or clean(
        (root.find(f".//{_Q}participant") or process).get("name")
    )
    return ProcessModel(name, tasks, tuple(paths), xml)


@cache
def _load(path: str, mtime: float) -> ProcessModel:
    return parse(Path(path).read_text(encoding="utf-8"))


def load(path: Path) -> ProcessModel:
    path = Path(path)
    return _load(str(path.resolve()), path.stat().st_mtime)


# Attributes whose value is the BPMN default or a tool-specific technical value.
_DEFAULT_ATTRIBUTES = {
    "completionQuantity": {"1"},
    "startQuantity": {"1"},
    "isForCompensation": {"false"},
    "isClosed": {"false"},
    "processType": {"None"},
    "implementation": {"##WebService", "##unspecified"},
}


def prompt_xml(xml: str) -> str:
    """Keep the process semantics of a tool export and drop layout and vendor metadata.

    Removes diagram interchange (coordinates), ``extensionElements`` and non-BPMN attributes such
    as Signavio colours. Names, documentation, gateways, flow labels, lanes, annotations and
    associations are kept unchanged apart from collapsing line breaks inside names.
    """
    ET.register_namespace("", BPMN_NS)
    root = ET.fromstring(xml)

    def prune(element: ET.Element):
        for child in list(element):
            tag = child.tag
            if tag.startswith(f"{{{DI_NS}}}") or _local(tag) == "extensionElements":
                element.remove(child)
                continue
            if not tag.startswith(_Q):
                element.remove(child)
                continue
            prune(child)
        for attribute in list(element.attrib):
            if attribute.startswith("{") or (
                attribute in _DEFAULT_ATTRIBUTES
                and element.get(attribute) in _DEFAULT_ATTRIBUTES[attribute]
            ):
                del element.attrib[attribute]
            elif attribute == "name":
                element.set("name", clean(element.get("name")))
        if element.text and not element.text.strip():
            element.text = None

    prune(root)
    for attribute in ("exporter", "exporterVersion", "expressionLanguage", "typeLanguage"):
        root.attrib.pop(attribute, None)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=False) + "\n"

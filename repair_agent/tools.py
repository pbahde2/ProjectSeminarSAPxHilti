"""Mock SAP S/4HANA activities with no order state and no business rule validation.

Each function simulates one business activity. Arguments are validated for type and format
only. Referenced document numbers are *recorded*, never checked: a call that references an
unknown or wrong document still succeeds, so that incorrect parameters stay observable in the
logs. The current :class:`MockSystem` keeps a document register for inspection in the UI.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from random import Random
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, validate_call
from typing_extensions import TypedDict

from .bpmn import activity_label
from .inputs import Email

Text = Annotated[str, Field(strict=True, min_length=1, pattern=r"\S")]
DocumentNumber = Annotated[Text, Field(description="Document number returned by the system.")]
NotificationId = Annotated[Text, Field(description="Number of the AMS notification.")]
RepairOrderId = Annotated[Text, Field(description="Number of the repair order.")]
PackagingOrderId = Annotated[Text, Field(description="Number of the packaging order.")]
SerialNumber = Annotated[Text, Field(description="Serial number of a repair item.")]
SerialNumbers = Annotated[
    list[SerialNumber], Field(min_length=1, description="Serial numbers of the repair items.")
]
CustomerNumber = Annotated[Text, Field(description="Customer number.")]
CustomerEmail = Annotated[Email, Field(description="Customer email address.")]
Packaging = Annotated[Text, Field(description="Requested packaging material.")]
ShipTo = Annotated[Text, Field(description="Delivery address.")]
Fault = Annotated[Text, Field(description="Reported fault.")]

# Fields that hold a reference to another document. Used for the document register.
REFERENCE_FIELDS = ("notification_id", "repair_order_id", "packaging_order_id", "delivery_note_id")

# SAP-style number ranges per document type (no prefixes, as in S/4HANA).
NUMBER_RANGES = {
    "notification_id": 3000000000,
    "revision_id": 3100000000,
    "packaging_order_id": 4500000000,
    "repair_order_id": 4000000000,
    "delivery_note_id": 1800000000,
    "confirmation_id": 7000000000,
    "replacement_order_id": 4100000000,
    "return_order_id": 6000000000,
    "message_id": 7100000000,
    "closure_id": 4200000000,
}


class ItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    material: Annotated[Text, Field(description="Material description of the item.")]
    serial_number: SerialNumber
    fault: Fault


NotificationItems = Annotated[
    list[ItemInput], Field(min_length=1, description="Items the customer reports for repair.")
]


class MockSystem:
    """Document register of one simulated system instance (one agent run or UI session)."""

    def __init__(self, seed: int | None = 0):
        self.random = Random(seed)
        self.documents: list[dict] = []
        self.calls: list[dict] = []

    def number(self, key: str) -> str:
        return str(NUMBER_RANGES[key] + self.random.randrange(1, 100_000_000))

    def known(self, number: str) -> dict | None:
        return next((d for d in self.documents if d["number"] == number), None)

    def record(self, activity: str, key: str, number: str, inputs: dict, result: dict) -> None:
        references = []
        for field in REFERENCE_FIELDS:
            if field in inputs:
                target = self.known(inputs[field])
                references.append(
                    {
                        "field": field,
                        "number": inputs[field],
                        # Recorded for analysis only. The call has already succeeded.
                        "exists": target is not None,
                        "target_type": target["number_field"] if target else None,
                        "type_matches": bool(target and target["number_field"] == field),
                    }
                )
        self.documents.append(
            {
                "number": number,
                "number_field": key,
                "activity": activity,
                "label": activity_label(activity),
                "created_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "inputs": inputs,
                "result": result,
                "references": references,
            }
        )

    def call(self, name: str, args: dict) -> dict:
        """Execute a public tool name with keyword arguments, as an agent or the UI would."""
        tool = TOOLS.get(name)
        entry = {"tool": name, "args": args, "at": datetime.now(UTC).isoformat()}
        self.calls.append(entry)
        if tool is None:
            entry["error"] = f"Unknown tool: {name}"
            raise ValueError(entry["error"])
        with mock_session(self):
            try:
                entry["result"] = tool(**args)
            except ValidationError as exc:
                entry["error"] = str(exc)
                raise
        return entry["result"]


_system: ContextVar[MockSystem | None] = ContextVar("mock_system", default=None)


@contextmanager
def mock_session(system: MockSystem | None = None):
    """Use a fresh, reproducible system for one execution unless one is given."""
    current = system or MockSystem()
    token = _system.set(current)
    try:
        yield current
    finally:
        _system.reset(token)


def _create(activity: str, key: str, inputs: dict, **extra) -> dict:
    system = _system.get() or MockSystem(seed=None)
    number = system.number(key)
    status = extra.pop("status", "created")
    result = {key: number, "status": status, **extra}
    system.record(activity, key, number, inputs, result)
    return result


# --- Return schemas -------------------------------------------------------------------------


class Notification(TypedDict):
    notification_id: DocumentNumber
    status: Literal["created"]
    customer_number: CustomerNumber
    item_count: int


class Revision(TypedDict):
    revision_id: DocumentNumber
    status: Literal["updated"]
    notification_id: NotificationId


class PackagingOrder(TypedDict):
    packaging_order_id: DocumentNumber
    status: Literal["created"]
    packaging: Packaging


class Confirmation(TypedDict):
    confirmation_id: DocumentNumber
    status: Literal["sent"]
    email: CustomerEmail


class RepairOrder(TypedDict):
    repair_order_id: DocumentNumber
    status: Literal["created"]
    serial_numbers: SerialNumbers


class DeliveryNote(TypedDict):
    delivery_note_id: DocumentNumber
    status: Literal["created"]
    serial_numbers: SerialNumbers


class ReplacementOrder(TypedDict):
    replacement_order_id: DocumentNumber
    status: Literal["created"]


class ReturnOrder(TypedDict):
    return_order_id: DocumentNumber
    status: Literal["created"]


# --- Activities -----------------------------------------------------------------------------


@validate_call(validate_return=True)
def create_ams_notification(
    customer_number: CustomerNumber, items: NotificationItems
) -> Notification:
    """Create an AMS service notification in SAP S/4HANA that records a customer's repair request with the reported items and faults. Returns notification_id, status 'created', customer_number and item_count."""
    inputs = {"customer_number": customer_number, "items": [i.model_dump() for i in items]}
    return _create(
        "create_ams_notification",
        "notification_id",
        inputs,
        customer_number=customer_number,
        item_count=len(items),
    )


@validate_call(validate_return=True)
def update_ams_notification(
    notification_id: NotificationId, serial_number: SerialNumber, fault: Fault
) -> Revision:
    """Change the fault description of an item on an existing AMS notification. Returns revision_id, status 'updated' and notification_id."""
    inputs = {"notification_id": notification_id, "serial_number": serial_number, "fault": fault}
    return _create(
        "update_ams_notification",
        "revision_id",
        inputs,
        status="updated",
        notification_id=notification_id,
    )


@validate_call(validate_return=True)
def create_packaging_order(
    notification_id: NotificationId, packaging: Packaging, ship_to: ShipTo
) -> PackagingOrder:
    """Create an order that ships packaging material to a delivery address, with reference to an AMS notification. Returns packaging_order_id, status 'created' and packaging."""
    inputs = {"notification_id": notification_id, "packaging": packaging, "ship_to": ship_to}
    return _create("create_packaging_order", "packaging_order_id", inputs, packaging=packaging)


@validate_call(validate_return=True)
def send_packaging_order_confirmation(
    packaging_order_id: PackagingOrderId, email: CustomerEmail
) -> Confirmation:
    """Email the customer a confirmation of a packaging order. Returns confirmation_id, status 'sent' and email."""
    inputs = {"packaging_order_id": packaging_order_id, "email": email}
    return _create(
        "send_packaging_order_confirmation", "confirmation_id", inputs, status="sent", email=email
    )


@validate_call(validate_return=True)
def create_repair_order(
    notification_id: NotificationId, serial_numbers: SerialNumbers
) -> RepairOrder:
    """Create a repair order in SAP S/4HANA for items of an AMS notification. Returns repair_order_id, status 'created' and serial_numbers."""
    inputs = {"notification_id": notification_id, "serial_numbers": serial_numbers}
    return _create("create_repair_order", "repair_order_id", inputs, serial_numbers=serial_numbers)


@validate_call(validate_return=True)
def create_inbound_delivery_note(
    repair_order_id: RepairOrderId, serial_number: SerialNumber
) -> DeliveryNote:
    """Create an inbound delivery note that announces the shipment of one item to the repair center for a repair order. Returns delivery_note_id, status 'created' and serial_numbers."""
    inputs = {"repair_order_id": repair_order_id, "serial_number": serial_number}
    return _create(
        "create_inbound_delivery_note", "delivery_note_id", inputs, serial_numbers=[serial_number]
    )


@validate_call(validate_return=True)
def create_consolidated_inbound_delivery_note(
    repair_order_id: RepairOrderId, serial_numbers: SerialNumbers
) -> DeliveryNote:
    """Create a single consolidated inbound delivery note that announces one shared shipment of several items to the repair center for a repair order. Returns delivery_note_id, status 'created' and serial_numbers."""
    inputs = {"repair_order_id": repair_order_id, "serial_numbers": serial_numbers}
    return _create(
        "create_consolidated_inbound_delivery_note",
        "delivery_note_id",
        inputs,
        serial_numbers=serial_numbers,
    )


@validate_call(validate_return=True)
def create_outbound_delivery_note(
    repair_order_id: RepairOrderId, serial_number: SerialNumber
) -> DeliveryNote:
    """Create an outbound delivery note for shipping an item from the repair center back to the customer. Returns delivery_note_id, status 'created' and serial_numbers."""
    inputs = {"repair_order_id": repair_order_id, "serial_number": serial_number}
    return _create(
        "create_outbound_delivery_note", "delivery_note_id", inputs, serial_numbers=[serial_number]
    )


@validate_call(validate_return=True)
def send_repair_order_confirmation(
    repair_order_id: RepairOrderId, email: CustomerEmail
) -> Confirmation:
    """Email the customer a repair order confirmation (AMS1 email) for a repair order. Returns confirmation_id, status 'sent' and email."""
    inputs = {"repair_order_id": repair_order_id, "email": email}
    return _create(
        "send_repair_order_confirmation", "confirmation_id", inputs, status="sent", email=email
    )


@validate_call(validate_return=True)
def send_consolidated_repair_order_confirmation(
    repair_order_id: RepairOrderId, email: CustomerEmail
) -> Confirmation:
    """Email the customer one consolidated repair order confirmation (AMS1 email) that covers several items of a repair order. Returns confirmation_id, status 'sent' and email."""
    inputs = {"repair_order_id": repair_order_id, "email": email}
    return _create(
        "send_consolidated_repair_order_confirmation",
        "confirmation_id",
        inputs,
        status="sent",
        email=email,
    )


# Further distractors from the first version, kept available but not registered.
@validate_call(validate_return=True)
def create_replacement_order(
    customer_number: CustomerNumber, serial_number: SerialNumber
) -> ReplacementOrder:
    """Create an order that sends a replacement item to the customer. Returns replacement_order_id and status 'created'."""
    inputs = {"customer_number": customer_number, "serial_number": serial_number}
    return _create("create_replacement_order", "replacement_order_id", inputs)


@validate_call(validate_return=True)
def create_return_order(
    customer_number: CustomerNumber, serial_number: SerialNumber
) -> ReturnOrder:
    """Create a merchandise return order. Returns return_order_id and status 'created'."""
    inputs = {"customer_number": customer_number, "serial_number": serial_number}
    return _create("create_return_order", "return_order_id", inputs)


# Only the public names are callable. Function names identify activities in the logs.
# Public names are close synonyms, so that the business vocabulary of the knowledge
# sources cannot be matched to tools by string identity alone.
TOOLS = {
    "email_combined_repair_confirmation": send_consolidated_repair_order_confirmation,
    "email_packaging_confirmation": send_packaging_order_confirmation,
    "email_repair_confirmation": send_repair_order_confirmation,
    "issue_combined_inbound_delivery_note": create_consolidated_inbound_delivery_note,
    "issue_inbound_delivery_note": create_inbound_delivery_note,
    "issue_outbound_delivery_note": create_outbound_delivery_note,
    "open_repair_order": create_repair_order,
    # "open_replacement_order": create_replacement_order,
    # "open_return_order": create_return_order,
    "order_packaging_material": create_packaging_order,
    "register_ams_notification": create_ams_notification,
    "revise_ams_notification": update_ams_notification,
}
PUBLIC_NAMES = {fn.__name__: name for name, fn in TOOLS.items()}

# The seven activities of the BPMN subprocess (task specification, section 4).
CORE_TOOLS = (
    "email_combined_repair_confirmation",
    "email_repair_confirmation",
    "issue_combined_inbound_delivery_note",
    "issue_inbound_delivery_note",
    "open_repair_order",
    "order_packaging_material",
    "register_ams_notification",
)
# "extended" adds three plausible activities that are not part of the subprocess
# (distractors): update notification, packaging confirmation, outbound delivery note.
TOOL_SETS = {"core": CORE_TOOLS, "extended": tuple(sorted(TOOLS))}
DEFAULT_TOOL_SET = "core"


def toolbox(tool_set: str = DEFAULT_TOOL_SET) -> dict:
    """The callable tools of one tool set, by public name."""
    if tool_set not in TOOL_SETS:
        raise ValueError(f"Unknown tool set {tool_set!r}. Use one of {', '.join(TOOL_SETS)}.")
    return {name: TOOLS[name] for name in TOOL_SETS[tool_set]}


def tool_schemas(tool_set: str = DEFAULT_TOOL_SET) -> list[dict]:
    """Function-calling schemas sent to the model: name, docstring and input schema."""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": fn.__doc__,
                "parameters": TypeAdapter(fn).json_schema(),
            },
        }
        for name, fn in sorted(toolbox(tool_set).items())
    ]


# Keep output schemas separate from the provider's function-calling format.
TOOL_RETURNS = {
    name: TypeAdapter(fn.__annotations__["return"]).json_schema()
    for name, fn in sorted(TOOLS.items())
}

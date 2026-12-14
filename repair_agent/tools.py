"""Business simulations with no order state or business rule validation."""

from contextlib import contextmanager
from contextvars import ContextVar
from random import Random
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, validate_call
from typing_extensions import TypedDict

from .inputs import Email

_ids: ContextVar[Random | None] = ContextVar("mock_ids", default=None)


@contextmanager
def mock_session():
    """Keep identifier generation reproducible without seeding the model or tracing code."""
    token = _ids.set(Random(0))
    try:
        yield
    finally:
        _ids.reset(token)


def _id(prefix: str) -> str:
    generator = _ids.get() or Random()
    return f"{prefix}-{generator.getrandbits(48):012x}"


Text = Annotated[str, Field(strict=True, min_length=1, pattern=r"\S")]
Item = Annotated[Text, Field(description="Item submitted for repair.")]
Fault = Annotated[Text, Field(description="Reported fault.")]
Packaging = Annotated[Text, Field(description="Requested packaging option.")]


class Notification(TypedDict):
    notification_id: Text
    status: Literal["created"]
    fault: Fault


class Revision(TypedDict):
    revision_id: Text
    status: Literal["updated"]
    fault: Fault


class PackagingOrder(TypedDict):
    packaging_order_id: Text
    status: Literal["created"]
    packaging: Packaging


class Confirmation(TypedDict):
    confirmation_id: Text
    status: Literal["sent"]
    email: Email


class RepairOrder(TypedDict):
    repair_order_id: Text
    status: Literal["created"]
    item: Item


class ReplacementOrder(TypedDict):
    replacement_order_id: Text
    status: Literal["created"]
    item: Item


class DeliveryNote(TypedDict):
    delivery_note_id: Text
    status: Literal["created"]
    item: Item


class ReturnOrder(TypedDict):
    return_order_id: Text
    status: Literal["created"]
    item: Item


class StatusUpdate(TypedDict):
    message_id: Text
    status: Literal["sent"]
    email: Email


class Closure(TypedDict):
    closure_id: Text
    status: Literal["closed"]
    item: Item


@validate_call(validate_return=True)
def create_ams_notification(fault: Fault) -> Notification:
    """Record a reported fault in AMS. Returns notification_id, status 'created' and fault."""
    return {"notification_id": _id("AMS"), "status": "created", "fault": fault}


@validate_call(validate_return=True)
def update_ams_notification(fault: Fault) -> Revision:
    """Revise the fault recorded on an AMS notification. Returns revision_id, status 'updated' and fault."""
    return {"revision_id": _id("REV"), "status": "updated", "fault": fault}


@validate_call(validate_return=True)
def create_packaging_order(packaging: Packaging) -> PackagingOrder:
    """Request a shipment of packaging material. Returns packaging_order_id, status 'created' and packaging."""
    return {"packaging_order_id": _id("PKG"), "status": "created", "packaging": packaging}


@validate_call(validate_return=True)
def send_packaging_order_confirmation(email: Email) -> Confirmation:
    """Email the customer a packaging order confirmation. Returns confirmation_id, status 'sent' and email."""
    return {"confirmation_id": _id("PCONF"), "status": "sent", "email": email}


@validate_call(validate_return=True)
def create_repair_order(item: Item) -> RepairOrder:
    """Register repair work for the reported item. Returns repair_order_id, status 'created' and item."""
    return {"repair_order_id": _id("RO"), "status": "created", "item": item}


@validate_call(validate_return=True)
def create_replacement_order(item: Item) -> ReplacementOrder:
    """Register a replacement item for the customer. Returns replacement_order_id, status 'created' and item."""
    return {"replacement_order_id": _id("RPL"), "status": "created", "item": item}


@validate_call(validate_return=True)
def create_inbound_delivery_note(item: Item) -> DeliveryNote:
    """Document an inbound shipment. Returns delivery_note_id, status 'created' and item."""
    return {"delivery_note_id": _id("DN"), "status": "created", "item": item}


@validate_call(validate_return=True)
def create_outbound_delivery_note(item: Item) -> DeliveryNote:
    """Document an outbound shipment to the customer. Returns delivery_note_id, status 'created' and item."""
    return {"delivery_note_id": _id("ODN"), "status": "created", "item": item}


@validate_call(validate_return=True)
def create_consolidated_inbound_delivery_note(item: Item) -> DeliveryNote:
    """Document a shared inbound shipment for the parent equipment. Returns delivery_note_id, status 'created' and item."""
    return {"delivery_note_id": _id("CDN"), "status": "created", "item": item}


@validate_call(validate_return=True)
def create_return_order(item: Item) -> ReturnOrder:
    """Register a merchandise return. Returns return_order_id, status 'created' and item."""
    return {"return_order_id": _id("RET"), "status": "created", "item": item}


@validate_call(validate_return=True)
def send_repair_order_confirmation(email: Email) -> Confirmation:
    """Email the customer a repair order confirmation. Returns confirmation_id, status 'sent' and email."""
    return {"confirmation_id": _id("CONF"), "status": "sent", "email": email}


@validate_call(validate_return=True)
def send_repair_status_update(email: Email) -> StatusUpdate:
    """Email a repair progress update to the customer. Returns message_id, status 'sent' and email."""
    return {"message_id": _id("MSG"), "status": "sent", "email": email}


@validate_call(validate_return=True)
def send_consolidated_repair_order_confirmation(email: Email) -> Confirmation:
    """Email a combined repair confirmation for the parent equipment. Returns confirmation_id, status 'sent' and email."""
    return {"confirmation_id": _id("CCONF"), "status": "sent", "email": email}


@validate_call(validate_return=True)
def close_repair_order(item: Item) -> Closure:
    """Record closure of a repair order. Returns closure_id, status 'closed' and item."""
    return {"closure_id": _id("CLS"), "status": "closed", "item": item}


# Only the public names are callable. Function names identify activities in the logs.
TOOLS = {
    "email_combined_repair_confirmation": send_consolidated_repair_order_confirmation,
    "email_packaging_confirmation": send_packaging_order_confirmation,
    "email_repair_confirmation": send_repair_order_confirmation,
    # "email_repair_status_update": send_repair_status_update,
    # "finalize_repair_order": close_repair_order,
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

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": fn.__doc__,
            "parameters": TypeAdapter(fn).json_schema(),
        },
    }
    for name, fn in sorted(TOOLS.items())
]

# Keep output schemas separate from the provider's function-calling format.
TOOL_RETURNS = {
    name: TypeAdapter(fn.__annotations__["return"]).json_schema()
    for name, fn in sorted(TOOLS.items())
}

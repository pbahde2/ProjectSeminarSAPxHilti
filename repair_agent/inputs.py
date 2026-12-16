"""Case data, prompt files and replaceable process knowledge for the system prompt."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from . import bpmn

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "prompts"

# Knowledge configuration -> file in the knowledge directory. "all" runs the first four.
KNOWLEDGE_FILES = {
    "baseline": None,
    "document": "Dokument.pdf",
    "bpmn": "model.bpmn",
    "atoms": "atoms.json",
}
# Optional variants that are not part of "all".
KNOWLEDGE_VARIANTS = {"bpmn_raw": "model.bpmn"}
CONFIGURATIONS = {**KNOWLEDGE_FILES, **KNOWLEDGE_VARIANTS}

DEFAULT_INSTRUCTIONS = PROMPTS / "instructions.txt"
DEFAULT_TASK = PROMPTS / "task.txt"

Email = Annotated[
    str, Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", description="Customer email address.")
]
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Customer(_Strict):
    customer_number: Text
    name: Text
    email: Email
    ship_to: Text


class RepairItem(_Strict):
    material: Text
    serial_number: Text
    fault: Text


class Case(_Strict):
    """One repair request with all the business values the tools need.

    A standard order contains exactly one tool. A component order contains two or more
    components that are sent in together.
    """

    case_id: Text
    customer: Customer
    packaging: Literal["none", "standard_box", "padded_box", "large_box", "long_box"]
    order_type: Literal["standard", "component"]
    items: list[RepairItem] = Field(min_length=1)

    @model_validator(mode="after")
    def _items_match_order_type(self):
        if self.order_type == "standard" and len(self.items) != 1:
            raise ValueError("A standard order has exactly one item")
        if self.order_type == "component" and len(self.items) < 2:
            raise ValueError("A component order has at least two items")
        if len({i.serial_number for i in self.items}) != len(self.items):
            raise ValueError("Serial numbers must be unique within a case")
        return self

    @property
    def packaging_required(self) -> bool:
        return self.packaging != "none"

    @property
    def component_order(self) -> bool:
        return self.order_type == "component"

    def attributes(self) -> dict:
        """Case attributes recorded with every run (the model only sees the case JSON)."""
        return {
            "case_id": self.case_id,
            "packaging": self.packaging,
            "order_type": self.order_type,
            "item_count": len(self.items),
            "packaging_required": self.packaging_required,
            "component_order": self.component_order,
        }


def read_prompt(path: Path | None) -> str:
    """A missing argument means an empty prompt part (the original 'no instructions' setup)."""
    if path is None:
        return ""
    return Path(path).read_text(encoding="utf-8").strip()


def _read_pdf(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise ValueError(f"{path} is encrypted. Provide an unlocked PDF.")
            # Preserve the column alignment of tables when converting pages to text.
            pages = [page.extract_text(extraction_mode="layout").strip() for page in reader.pages]
    except PyPdfError as exc:
        raise ValueError(f"Could not read {path} as a PDF: {exc}") from exc
    if not any(pages):
        raise ValueError(
            f"{path} has no extractable text. Provide a searchable PDF or run OCR first."
        )
    return "\n\n".join(page for page in pages if page)


def load_knowledge(directory: Path, configuration: str) -> str | None:
    filename = CONFIGURATIONS[configuration]
    if filename is None:
        return None
    path = Path(directory) / filename
    if (
        configuration == "document"
        and not path.exists()
        and (path.with_name("document.md")).is_file()
    ):
        path = path.with_name("document.md")
    if path.suffix.lower() == ".pdf":
        return _read_pdf(path)
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        raise ValueError(f"{path} is empty")
    if configuration == "bpmn":
        # Layout coordinates and vendor metadata are noise for a language model.
        return bpmn.prompt_xml(content)
    return content


def build_messages(
    case: Case, task: str, knowledge: str | None, instructions: str = ""
) -> list[dict]:
    parts = [instructions] if instructions else []
    if knowledge is not None:
        parts.append(f"Process knowledge:\n{knowledge}")
    return [
        {"role": "system", "content": "\n\n".join(parts)},
        {
            "role": "user",
            "content": json.dumps({"task": task, "case": case.model_dump()}, ensure_ascii=False),
        },
    ]

"""Case data and replaceable process knowledge for the system prompt."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PyPdfError

KNOWLEDGE_FILES = {
    "baseline": None,
    "document": "Dokument.pdf",
    "bpmn": "model.bpmn",
    "atoms": "atoms_shuffled.json",
}

INSTRUCTIONS = (
    ""
    # "Execute the repair order document creation process for the provided case. "
    # "The process starts with the AMS Notification Saved event and ends with the Documents Created event."
    # "Use the provided case information and any available process knowledge to determine the required activities and their execution order. All activities must be carried out exclusively using the "
    # "provided tools, which simulate the SAP system. Use case fields as tool arguments. "
    # "Complete all required activities before terminating the process execution."
)

DEFAULT_TASK = "Handle the repair request described in this case."


Email = Annotated[
    str, Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", description="Customer email address.")
]


class Case(BaseModel):
    """One repair request with all the values needed by the tools."""

    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1
    )

    case_id: str
    item: str
    fault: str
    email: Email
    packaging: Literal["none", "standard_box", "padded_box", "large_box", "long_box"]
    order_type: Literal["standard", "component"]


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
    filename = KNOWLEDGE_FILES[configuration]
    if filename is None:
        return None
    path = directory / filename
    if configuration == "atoms" and not path.exists():
        path = directory / "atoms.json"
    if configuration == "document" and not path.exists() and (directory / "document.md").is_file():
        path = directory / "document.md"
    if path.suffix.lower() == ".pdf":
        return _read_pdf(path)
    content = path.read_text(encoding="utf-8")
    if not content.strip():
        raise ValueError(f"{path} is empty")
    return content


def build_messages(case: Case, task: str, knowledge: str | None) -> list[dict]:
    system = INSTRUCTIONS
    if knowledge is not None:
        system += f"\n\nProcess knowledge:\n{knowledge}"
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": json.dumps({"task": task, "case": case.model_dump()}, ensure_ascii=False),
        },
    ]

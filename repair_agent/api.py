"""HTTP API for the web UI: mock S/4HANA, experiment runner, traces and process mining.

Start with ``python -m repair_agent.server``. Binds to localhost only. API keys are read from
the local .env file by the runner and are never sent to the browser.
"""

import json
import os
import threading
import time
from dataclasses import dataclass, field
from itertools import product
from typing import Annotated
from uuid import uuid4

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import eventlog, mining
from .__main__ import PROVIDER_KEYS, configured_models, missing_keys, parse_models
from .agent import run_case
from .bpmn import activity_label
from .inputs import (
    CONFIGURATIONS,
    DEFAULT_INSTRUCTIONS,
    DEFAULT_TASK,
    KNOWLEDGE_FILES,
    ROOT,
    Case,
    build_messages,
    load_knowledge,
    read_prompt,
)
from .scripted import is_scripted
from .tools import TOOL_RETURNS, TOOL_SCHEMAS, TOOLS, MockSystem
from .tracing import Experiment

CASES_DIR = ROOT / "cases"
KNOWLEDGE_DIR = ROOT / "knowledge"
RUNS_DIR = ROOT / "runs"
FRONTEND = ROOT / "frontend" / "dist"
SCRIPTED = ["scripted:reference", "scripted:noisy"]

app = FastAPI(title="Repair Order Lab", version="2.0")


# --- Static data ----------------------------------------------------------------------------


def load_cases() -> dict[str, Case]:
    cases = {}
    for path in sorted(CASES_DIR.glob("*.json")):
        case = Case.model_validate_json(path.read_bytes())
        cases[case.case_id] = case
    return cases


@app.get("/api/config")
def config():
    return {
        "knowledge": list(CONFIGURATIONS),
        "main_knowledge": list(KNOWLEDGE_FILES),
        "models": configured_models(),
        "scripted_models": SCRIPTED,
        "keys": {p: bool(os.getenv(k, "").strip()) for p, k in PROVIDER_KEYS.items()},
        "task": read_prompt(DEFAULT_TASK),
        "instructions": read_prompt(DEFAULT_INSTRUCTIONS),
    }


@app.get("/api/cases")
def cases():
    return [{**case.model_dump(), **case.attributes()} for case in load_cases().values()]


@app.get("/api/tools")
def tools():
    return [
        {
            "name": spec["function"]["name"],
            "activity_id": TOOLS[spec["function"]["name"]].__name__,
            "activity": activity_label(TOOLS[spec["function"]["name"]].__name__),
            "description": spec["function"]["description"],
            "parameters": spec["function"]["parameters"],
            "returns": TOOL_RETURNS[spec["function"]["name"]],
        }
        for spec in TOOL_SCHEMAS
    ]


@app.get("/api/knowledge/{configuration}", response_class=PlainTextResponse)
def knowledge(configuration: str):
    if configuration not in CONFIGURATIONS:
        raise HTTPException(404, "Unknown knowledge configuration")
    return load_knowledge(KNOWLEDGE_DIR, configuration) or "(no process knowledge)"


class PreviewRequest(BaseModel):
    case_id: str
    knowledge: str = "baseline"
    instructions: bool = True


@app.post("/api/preview")
def preview(request: PreviewRequest):
    case = load_cases().get(request.case_id)
    if case is None or request.knowledge not in CONFIGURATIONS:
        raise HTTPException(404, "Unknown case or knowledge configuration")
    instructions = read_prompt(DEFAULT_INSTRUCTIONS) if request.instructions else ""
    text = load_knowledge(KNOWLEDGE_DIR, request.knowledge)
    return {"messages": build_messages(case, read_prompt(DEFAULT_TASK), text, instructions)}


@app.get("/api/bpmn", response_class=PlainTextResponse)
def reference_bpmn():
    return (KNOWLEDGE_DIR / "model.bpmn").read_text(encoding="utf-8")


# --- Mock S/4HANA (manual sessions) ---------------------------------------------------------

SESSIONS: dict[str, MockSystem] = {}


@app.post("/api/sap/sessions")
def new_session():
    session_id = uuid4().hex[:12]
    SESSIONS[session_id] = MockSystem(seed=None)
    return {"id": session_id}


def _session(session_id: str) -> MockSystem:
    if session_id not in SESSIONS:
        raise HTTPException(404, "Unknown session")
    return SESSIONS[session_id]


@app.get("/api/sap/sessions/{session_id}")
def session_state(session_id: str):
    system = _session(session_id)
    return {"id": session_id, "documents": system.documents, "calls": system.calls}


class ToolCall(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


@app.post("/api/sap/sessions/{session_id}/call")
def session_call(session_id: str, call: ToolCall):
    system = _session(session_id)
    try:
        return {"ok": True, "result": system.call(call.tool, call.args)}
    except (ValidationError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


# --- Experiment runner ----------------------------------------------------------------------


@dataclass
class Job:
    id: str
    experiment: Experiment
    total: int
    done: int = 0
    status: str = "running"
    events: list = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)

    def emit(self, kind: str, **data):
        self.events.append({"seq": len(self.events), "kind": kind, "at": time.time(), **data})


JOBS: dict[str, Job] = {}


class ExperimentRequest(BaseModel):
    cases: list[str]
    knowledge: list[str] = ["baseline"]
    models: list[str]
    repeat: int = Field(1, ge=1, le=50)
    max_turns: int = Field(20, ge=1, le=60)
    temperature: float | None = None
    instructions: bool = True
    name: str | None = None


def _run_job(job: Job, cases, models, knowledge, repeat, task, instructions):
    def listener(run, span):
        data = {
            "run_id": run["run_id"],
            "span": span["kind"],
            "name": span["name"],
            "status": span.get("status"),
            "duration_ms": span.get("duration_ms"),
        }
        if span["kind"] == "TOOL":
            data.update(
                activity=activity_label(span.get("activity_id", span["name"])),
                inputs=span.get("inputs"),
                outputs=span.get("outputs"),
                error=span.get("error"),
            )
        else:
            data.update(tool_calls=span.get("tool_calls"), rejection=span.get("rejection"))
        job.emit("span", **data)

    try:
        for case, repetition, settings, (name, text) in product(
            cases, range(1, repeat + 1), models, knowledge.items()
        ):
            if job.stop.is_set():
                job.status = "stopped"
                break
            job.emit(
                "run_started",
                case_id=case.case_id,
                knowledge=name,
                model=settings.model,
                effort=settings.effort,
                repetition=repetition,
            )
            run = run_case(
                case,
                task,
                name,
                text,
                settings,
                repetition,
                False,
                instructions,
                job.experiment.id,
                listener,
            )
            summary = job.experiment.save_run(run)
            job.done += 1
            job.emit(
                "run_finished",
                run_id=run["run_id"],
                status=run["status"],
                error=run.get("error"),
                activities=json.loads(summary["activity_sequence"]),
                done=job.done,
                total=job.total,
            )
        else:
            job.status = "finished"
    except Exception as exc:  # noqa: BLE001 - report any failure to the UI
        job.status = "failed"
        job.emit("job_failed", error=f"{type(exc).__name__}: {exc}")
    job.experiment.finish(job.status)
    job.emit("job_finished", status=job.status)


@app.post("/api/experiments")
def start_experiment(request: ExperimentRequest):
    available = load_cases()
    unknown = [c for c in request.cases if c not in available]
    bad = [k for k in request.knowledge if k not in CONFIGURATIONS]
    if unknown or bad or not request.cases or not request.knowledge:
        raise HTTPException(400, f"Unknown or empty cases/knowledge: {unknown + bad}")
    try:
        models = parse_models(request.models, request.temperature, request.max_turns)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not models:
        raise HTTPException(400, "Select at least one model")
    if missing := missing_keys(models):
        raise HTTPException(
            400,
            f"No API key for {', '.join(missing)}. Add it to the local .env file and restart, "
            "or use a scripted test model.",
        )
    selected = [available[c] for c in request.cases]
    knowledge = {k: load_knowledge(KNOWLEDGE_DIR, k) for k in request.knowledge}
    task = read_prompt(DEFAULT_TASK)
    instructions = read_prompt(DEFAULT_INSTRUCTIONS) if request.instructions else ""
    total = len(selected) * len(models) * request.repeat * len(knowledge)
    experiment = Experiment.create(
        RUNS_DIR,
        {
            "cases": request.cases,
            "case_data": {c.case_id: c.model_dump() for c in selected},
            "knowledge": request.knowledge,
            "models": [{"model": m.model, "effort": m.effort} for m in models],
            "repeat": request.repeat,
            "max_turns": request.max_turns,
            "temperature": request.temperature,
            "task": task,
            "instructions": instructions,
            "knowledge_dir": str(KNOWLEDGE_DIR),
            "synthetic": all(is_scripted(m.model) for m in models),
            "runs_planned": total,
            "started_from": "ui",
        },
        request.name,
    )
    job = Job(uuid4().hex[:12], experiment, total)
    JOBS[job.id] = job
    job.emit("job_started", experiment_id=experiment.id, total=total)
    threading.Thread(
        target=_run_job,
        args=(job, selected, models, knowledge, request.repeat, task, instructions),
        daemon=True,
    ).start()
    return {"job_id": job.id, "experiment_id": experiment.id, "total": total}


def _job(job_id: str) -> Job:
    if job_id not in JOBS:
        raise HTTPException(404, "Unknown job")
    return JOBS[job_id]


@app.get("/api/jobs")
def jobs():
    return [
        {
            "id": j.id,
            "experiment_id": j.experiment.id,
            "status": j.status,
            "done": j.done,
            "total": j.total,
        }
        for j in JOBS.values()
    ]


@app.post("/api/jobs/{job_id}/stop")
def stop_job(job_id: str):
    _job(job_id).stop.set()
    return {"ok": True}


@app.get("/api/jobs/{job_id}/stream")
def stream_job(job_id: str, since: int = 0):
    job = _job(job_id)

    def generate():
        position = since
        while True:
            while position < len(job.events):
                yield f"data: {json.dumps(job.events[position], ensure_ascii=False, default=str)}\n\n"
                position += 1
            if job.status != "running" and position >= len(job.events):
                break
            time.sleep(0.15)

    return StreamingResponse(generate(), media_type="text/event-stream")


# --- Datasets and mining --------------------------------------------------------------------


def _dataset(dataset_id: str) -> mining.Dataset:
    try:
        return mining.load_dataset(dataset_id)
    except KeyError as exc:
        raise HTTPException(404, "Unknown dataset") from exc


class Filtered(BaseModel):
    filters: dict = Field(default_factory=dict)
    level: str = "business"
    include_errors: bool = False


@app.get("/api/datasets")
def datasets():
    return mining.list_datasets()


@app.get("/api/datasets/{dataset_id}")
def dataset(dataset_id: str):
    ds = _dataset(dataset_id)
    meta = {k: v for k, v in ds.meta.items() if k != "case_data"}
    return {"meta": meta, "options": mining.filter_options(ds), "runs": len(ds.runs)}


@app.post("/api/datasets/{dataset_id}/overview")
def dataset_overview(dataset_id: str, request: Filtered):
    return mining.overview(_dataset(dataset_id), request.filters)


@app.post("/api/datasets/{dataset_id}/dfg")
def dataset_dfg(dataset_id: str, request: Filtered):
    ds = _dataset(dataset_id)
    if request.level not in ("business", "agent"):
        raise HTTPException(400, "level must be business or agent")
    return mining.dfg(
        ds, mining.apply_filters(ds.runs, request.filters), request.level, request.include_errors
    )


@app.post("/api/datasets/{dataset_id}/variants")
def dataset_variants(dataset_id: str, request: Filtered):
    ds = _dataset(dataset_id)
    return mining.variants(mining.apply_filters(ds.runs, request.filters))


@app.post("/api/datasets/{dataset_id}/runs")
def dataset_runs(dataset_id: str, request: Filtered):
    ds = _dataset(dataset_id)
    return mining.run_rows(mining.apply_filters(ds.runs, request.filters))


@app.post("/api/datasets/{dataset_id}/compare")
def dataset_compare(dataset_id: str, segments: Annotated[list[dict], Body()]):
    return mining.compare(_dataset(dataset_id), segments)


@app.get("/api/datasets/{dataset_id}/runs/{run_id}")
def dataset_run(dataset_id: str, run_id: str):
    ds = _dataset(dataset_id)
    run = ds.run(run_id)
    if run is None:
        raise HTTPException(404, "Unknown run")
    trace = ds.trace(run_id)
    return {
        "run": {k: v for k, v in run.items()},
        "labels": {a: activity_label(a) for a in set(run["expected"]) | set(run["activities"])},
        "events": sorted(ds.events.get(run_id, []), key=lambda e: int(e["event_index"])),
        "trace": trace,
        "case": ds.meta.get("case_data", {}).get(run["case_id"]),
    }


@app.get("/api/datasets/{dataset_id}/export/{kind}")
def dataset_export(
    dataset_id: str,
    kind: str,
    filters: str = Query("{}"),
    level: str = "business",
    include_errors: bool = False,
):
    ds = _dataset(dataset_id)
    try:
        selected = mining.apply_filters(ds.runs, json.loads(filters))
    except ValueError as exc:
        raise HTTPException(400, "filters must be JSON") from exc
    stem = f"{ds.id}-{level}" if kind == "xes" else ds.id
    if kind == "xes":
        body = eventlog.to_xes(ds, selected, level, include_errors)
        media, name = "application/xml", f"{stem}.xes"
    elif kind == "signavio":
        body = eventlog.signavio_zip(ds, selected, include_errors)
        media, name = "application/zip", f"{stem}-signavio.zip"
    elif kind == "conformance":
        body = eventlog.conformance_csv(selected)
        media, name = "text/csv", f"{stem}-conformance.csv"
    else:
        raise HTTPException(404, "Unknown export")
    return Response(
        body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


# --- Frontend -------------------------------------------------------------------------------

if FRONTEND.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        target = (FRONTEND / path).resolve()
        if path and target.is_file() and FRONTEND.resolve() in target.parents:
            return FileResponse(target)
        return FileResponse(FRONTEND / "index.html")

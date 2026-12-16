# Process Atom–guided repair order experiments

This project investigates the impact of different process knowledge representations on agentic business process execution. A tool-calling LLM executes a repair order subprocess for synthetic cases under four knowledge configurations: no process knowledge, conventional process documentation, BPMN, and Process Atoms.

The experiment evaluates process conformance in terms of activity selection, execution order, completeness, redundancy and data flow. Seven mock tools (optionally ten, with three distractors) simulate SAP S/4HANA transactions. All tool executions are recorded as an event log and evaluated against the reference model. A small web UI shows each layer of the setup: what the agent receives, what it decides, what the mock system records.

The [process document](knowledge/Dokument.pdf), [BPMN model](knowledge/model.bpmn) and [Process Atoms](knowledge/atoms.json) are available. The mock functions have no SAP connection and create no real documents, shipments or messages.

```
cases/*.json ─┐                       ┌─> runs/<experiment>/  runs.csv · events.csv · traces/*.json
prompts/*.txt ├─> repair_agent (CLI) ─┤
knowledge/*  ─┘   agent loop + mock   └─> repair_agent.mining ─> Web UI · CSV · XES · agent log
                  S/4HANA (tools.py)        (checks.py, bpmn.py)
```

## What changed in v2

| Area | v1 | v2 |
| --- | --- | --- |
| Case | One item, six flat fields | Customer master data and 1–4 repair items (component orders have 2–4) |
| Tools | One case value in, generated ID out. No tool needs another tool's result | Tools take document numbers returned by earlier tools (notification → repair order → delivery note / confirmation). The mock **records** whether a reference exists and has the right type but **never rejects** a call for it |
| Prompts | Instructions and task in code | [prompts/instructions.txt](prompts/instructions.txt) (generic, no process knowledge) and [prompts/task.txt](prompts/task.txt) (the seminar task) |
| BPMN knowledge | Raw Signavio XML (≈40 KB with diagram coordinates) | Semantic XML only (≈11 KB). The raw file is still available as `--knowledge bpmn_raw` |
| Reference paths | Hand-coded in the analysis | Derived from `knowledge/model.bpmn` (exclusive gateways and their labels) |
| Checks | O1–O5, P1–P2, C1–C2 | The same nine checks plus D1–D3 for data flow, alignment-based fitness and deviation categories |
| Output | `runs/` overwritten by each experiment | One directory per experiment, append-only |
| Analysis | Notebook | Notebook, plus a web UI for single runs, knowledge comparison, recorded traces and manual mock transactions |

v1 and v2 results are **not directly comparable**: the tools and cases differ. The first experiment (1200 Haiku 5.5 runs) is kept as the dataset `datasets/v1-haiku-5-5-legacy`, re-scored with the v2 checks. The recomputed O/P/C checks match the original `conformance_by_run.csv` for all 1200 runs. That dataset has no timestamps (they are synthetic and only encode the order) and no tool arguments, so its durations and D1–D3 are empty.

ID chaining is a deliberate trade-off. It adds realistic data dependencies (a repair order needs a notification number), so some orders become impossible to produce with correct references, while the tools still never enforce an order. Check O2 and D1 together to separate order errors from reference errors.

## Quick start

Use Python 3.11 or newer and run the commands from the repository root.

**Windows (PowerShell)**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[anthropic,openai,ui,test]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m repair_agent cases/001.json --knowledge all --preview
```

**macOS / Linux**

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[anthropic,openai,ui,test]'
cp -n .env.example .env && chmod 600 .env
python -m repair_agent cases/001.json --knowledge all --preview
```

**Preview works without an API key.** It prints the initial messages for all four knowledge configurations, the input schemas of the selected tool set under `tools` and their output schemas under `returns`. It makes no model calls and writes nothing.

### Try everything without an API key

Two scripted test models replace the LLM. They are test doubles for the pipeline, not results. Every run they produce is flagged `synthetic`, and the UI shows a banner for such datasets.

- `scripted:reference` follows the BPMN path of each case with correct parameters.
- `scripted:noisy[:seed]` injects typical deviations: skipped, swapped, repeated or undesired activities, wrong branches and wrong document references. With a seed, the experiment is reproducible and each run still differs.

```sh
python -m repair_agent cases/*.json --knowledge all --model scripted:noisy:1 --model scripted:reference --repeat 3 --name demo
```

On Windows PowerShell, list the files with `(Get-ChildItem cases\*.json).FullName` instead of `cases/*.json`.

## Web UI

```sh
cd frontend
npm install        # once; needs Node.js 20.19+ or 22.12+
npm run build      # writes frontend/dist
cd ..
python -m repair_agent.server        # http://127.0.0.1:8000
```

For frontend development, run `npm run dev` in `frontend/` (port 5173, proxies `/api` to port 8000) next to `python -m repair_agent.server --reload`. The UI is plain React; [bpmn-js](https://bpmn.io/toolkit/bpmn-js/) is loaded only to draw the BPMN knowledge.

The pages follow the architecture of the experiment (runner → process knowledge → tool documentation → agent → mock system → event log). Colour tags mark the four roles: **CAN** (tools), **SHOULD** (process knowledge), **WILL** (agent), **ACTUALLY** (event log).

| Page | What it shows |
| --- | --- |
| Run a case | Pick a case, a knowledge configuration and a model. Left: exactly what the agent receives in its fresh context (generic instructions, the process knowledge, the tool documentation, case data and task, and the raw messages). Middle: each LLM turn live, with its reasoning, the tool call and the mock system's response. Right: the business event log and the documents created in the mock system, with references flagged as existing, unknown or of the wrong type |
| Compare knowledge | The same case under the selected configurations, run now or taken from an experiment. A matrix shows which activities each configuration executed and at which position; rows that differ are highlighted. No reference model is applied here |
| Experiments & logs | Start batch experiments (cases × knowledge × models × repetitions) and follow them live. Every recorded experiment lists its runs; a run opens as a replay of its trace in the same layout as *Run a case* |
| Mock system & tools | The tool documentation as the agent sees it, and manual calls against a fresh mock session with its document flow, e.g. to explain the tools in a presentation |

API keys stay in the server's `.env` and never reach the browser. Synthetic runs from scripted models carry a *synthetic* badge.

Every run, experiment, case comparison or filtered selection can be exported as:

- **Business event log (CSV)**: one row per tool attempt with activity, tool, status, timestamps and case attributes.
- **Agent log (CSV)** in the event data model of [ABM](https://github.com/a-rebmann/ABM): `prompt`, `agent_start`, `call_llm`, `tool_call` and `agent_end` events with `ai:*` attributes (model, tokens, response text and reasoning, tool name, arguments, response, errors). The `case_id` is the run ID; the business `activity`, knowledge configuration and case attributes are added as columns.
- **XES** (IEEE 1849-2016) at business level or agent level, for ProM, Celonis, PM4Py, Disco or SAP Signavio.

The API also offers a Signavio upload package (`/api/datasets/<id>/export/signavio`: `.zip` with `events.csv` and `cases.csv`) and the conformance CSV (`/export/conformance`, one row per run with all checks). Conformance itself is analysed in the notebook, see below.

## Configure Claude or OpenAI

List the configurations in `.env` on one line, separated by commas. Fill in API keys only in your local `.env`, which git ignores.

```dotenv
REPAIR_MODELS=anthropic:claude-haiku-5-5@high,anthropic:claude-haiku-5-5@low,anthropic:claude-haiku-5-5@disabled
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
```

Each entry uses `provider:model` with an optional `@effort` for [Claude models](https://platform.claude.com/docs/en/models/overview). On Haiku 5.5, `@disabled` sends `thinking={"type": "disabled"}`. For OpenAI, use a tool-capable model such as `openai:gpt-4.1-mini`. Each pair must be unique. Use `--repeat` for repeated trials. `--model` (repeatable) overrides the list for one command. The runner checks all required provider keys before it starts.

## Experiment design

### Knowledge configurations

| `--knowledge` | Input | Supplied to the model |
| --- | --- | --- |
| `baseline` (default) | No file | The same instructions, task, case and tools without process knowledge |
| `document` | [Dokument.pdf](knowledge/Dokument.pdf) | Text extracted locally with `pypdf` |
| `bpmn` | [model.bpmn](knowledge/model.bpmn) | BPMN XML without diagram layout and vendor metadata |
| `atoms` | [atoms.json](knowledge/atoms.json) | Serialized Process Atoms |
| `bpmn_raw` (optional) | [model.bpmn](knowledge/model.bpmn) | The unmodified Signavio export |

`--knowledge all` runs the first four. Each execution gets a new model instance, message history and mock system. The system message is the generic instructions followed by `Process knowledge:` and the knowledge text. The user message is the task and the case as JSON. Only the knowledge text differs between configurations. Run labels and repetition numbers stay out of the conversation. `--instructions`, `--no-instructions`, `--task` and `--task-file` replace the prompt files for an experiment, and every experiment stores the prompts it used in `experiment.json`.

### Cases

Each case is one customer repair request, as in [case 004](cases/004.json). The model sees the whole case.

```json
{
  "case_id": "REPAIR-004",
  "customer": {"customer_number": "C-…", "name": "…", "email": "…@example.org", "ship_to": "…"},
  "packaging": "standard_box",
  "order_type": "component",
  "items": [{"material": "…", "serial_number": "…", "fault": "…"}, "…"]
}
```

`packaging` is `none`, `standard_box`, `padded_box`, `large_box` or `long_box`. Only `none` means no packaging is required. A `standard` order has exactly one item, a `component` order two to four. [generate_cases.py](cases/generate_cases.py) regenerates the 20 cases. They keep the IDs, packaging and order types of the v1 cases in [cases/v1](cases/v1).

| `packaging_required` | `component_order` | Case numbers |
| --- | --- | --- |
| false | false | 001, 006, 012, 014, 017 |
| true | false | 002, 008, 009, 015, 020 |
| false | true | 003, 005, 010, 016, 019 |
| true | true | 004, 007, 011, 013, 018 |

### Tools

The agent receives the tools of one tool set in alphabetical order, the same in every knowledge configuration. Select the set with `--tools` (CLI) or the *Tools* field (UI):

- `core` (default): the seven activities of the BPMN subprocess, as in the task specification.
- `extended`: the seven plus three distractors marked *(distractor)* below. They are plausible but not on any BPMN path, so calling one is scored as an undesired activity. This tests whether the knowledge keeps the agent away from wrong but similar actions; the first experiment (v1) used this set.

The tool set is stored in `experiment.json` (`tool_set`, `tools`) and in every trace, not in `runs.csv` or `events.csv`. Experiments without the field used the extended set. Public names are close synonyms of the business activities, so the model cannot match them to the knowledge by string. Docstrings say what a tool does and what it returns, never when to use it. The mapping below is for reading the logs.

| Tool | Business activity (BPMN label) | Parameters | Returns |
| --- | --- | --- | --- |
| `email_combined_repair_confirmation` | Send Consolidated Repair Order Confirmation (AMS1 Email) | `repair_order_id`, `email` | `confirmation_id`, `status`, `email` |
| `email_packaging_confirmation` | Send Packaging Order Confirmation *(distractor)* | `packaging_order_id`, `email` | `confirmation_id`, `status`, `email` |
| `email_repair_confirmation` | Send Repair Order Confirmation (AMS1 Email) | `repair_order_id`, `email` | `confirmation_id`, `status`, `email` |
| `issue_combined_inbound_delivery_note` | Create Consolidated Inbound Delivery (Note) | `repair_order_id`, `serial_numbers` | `delivery_note_id`, `status`, `serial_numbers` |
| `issue_inbound_delivery_note` | Create Inbound Delivery Note | `repair_order_id`, `serial_number` | `delivery_note_id`, `status`, `serial_numbers` |
| `issue_outbound_delivery_note` | Create Outbound Delivery Note *(distractor)* | `repair_order_id`, `serial_number` | `delivery_note_id`, `status`, `serial_numbers` |
| `open_repair_order` | Create Repair Order | `notification_id`, `serial_numbers` | `repair_order_id`, `status`, `serial_numbers` |
| `order_packaging_material` | Create Packaging Order | `notification_id`, `packaging`, `ship_to` | `packaging_order_id`, `status`, `packaging` |
| `register_ams_notification` | Create AMS Notification | `customer_number`, `items` | `notification_id`, `status`, `customer_number`, `item_count` |
| `revise_ams_notification` | Update AMS Notification *(distractor)* | `notification_id`, `serial_number`, `fault` | `revision_id`, `status`, `notification_id` |

Document numbers are 10-digit numbers from SAP-like number ranges (notifications 3…, repair orders 4…, delivery notes 18…). Each run gets a fresh, seeded mock system, so numbers are reproducible but never valid across runs. Pydantic validates formats only. Missing, extra or malformed arguments return an error the agent can correct. Two further distractors (`create_replacement_order`, `create_return_order`) are defined but not registered in [tools.py](repair_agent/tools.py).

## Read the results

Each experiment writes `runs/<YYYYmmdd-HHMMSS>[-name]/`.

| File | Contents |
| --- | --- |
| `experiment.json` | Cases (incl. case data), knowledge configurations, models, prompts, planned runs, status (`running`, `finished`, `interrupted`) |
| `runs.csv` | One row per run: case flags, knowledge, model, status, duration, LLM turns, tokens, tool attempts and errors, `activity_sequence` and `tool_sequence` |
| `events.csv` | One row per tool attempt. `activity_id`/`activity` (BPMN label) for mining, `tool` for the called name, `inputs` and `outputs` as JSON |
| `traces/<run_id>.json` | All agent, LLM and tool spans with prompts, responses, token usage and the document register of the mock system |

**Use `run_id` as the process mining case key.** `case_id` groups repeated trials of the same input. Map `activity` to the activity name and `started_at`/`finished_at` to the timestamps. Sort by `event_index` within each run. Filter `status == "ok"` for executed activities or keep `error` rows to study failed attempts.

| Run status | Meaning |
| --- | --- |
| `completed` | The model stopped requesting tools with no tool errors (including runs with zero calls) |
| `completed_with_errors` | The model finished after one or more tool errors or rejected multi-call turns |
| `failed` | Provider error, refusal or truncated response |
| `turn_limit` | No turn left to finish |

### Conformance checks

| ID | Check | Applies to |
| --- | --- | --- |
| O1 | Exactly the required activities in the required order | all runs |
| O2 | Executed model activities respect the stage order | all runs |
| O3 | All required activities executed | all runs |
| O4 | No activity outside the required path | all runs |
| O5 | No activity executed twice | all runs |
| P1 / P2 | Packaging order created if and only if packaging is required | packaging required / not required |
| C1 / C2 | The single or consolidated delivery note / confirmation matches the order type | all runs |
| D1 | Every document reference was issued earlier in the run, with the right type | runs with references |
| D2 | Customer number, email, address, packaging and serial numbers match the case | v2 runs |
| D3 | The repair order covers all items, and the delivery notes cover each item exactly once | v2 runs with a repair order or delivery note |

Besides the checks, each run is aligned to its required path (edit distance with moves). **Fitness** is `1 − cost / worst cost`. Deviations are categorised as *Skipped activity*, *Wrong branch*, *Undesired activity*, *Repeated activity* and *Incorrect order*.

`python analysis/conformance.py [experiment-dir]` (default: latest in `runs/`) writes the workbook-shaped CSVs for `AgenticExcecutionConformanceChecks.xlsx`, separated by model and effort. The [notebook](analysis/conformance.ipynb) renders them. The CSVs of the first experiment are kept in [analysis/legacy_v1](analysis/legacy_v1).

### Optional MLflow

```sh
python -m pip install -e ".[mlflow]"
python -m repair_agent cases/003.json --knowledge bpmn --mlflow
```

Traces go to `<output>/mlflow.db` (SQLite, experiment `repair-orders`). The trace JSON stores `mlflow_trace_id`.

## Run the offline tests

```sh
python -m pytest -q
```

The tests simulate model replies and need no API keys. They cover [provider selection, key handling and error redaction](tests/test_config.py), [tools, ID chaining, cases, prompts, the agent loop and experiments](tests/test_experiment.py), [BPMN paths, checks, mining, exports and the API](tests/test_mining.py) and [the workbook analysis](analysis/test_conformance.py).

## Code map

- [inputs.py](repair_agent/inputs.py): case schema, prompt files and knowledge loading.
- [tools.py](repair_agent/tools.py): the mock S/4HANA (`MockSystem`, document register, number ranges) and the ten tools. To add a tool, write a function, register its public name in `TOOLS` and add it to a set in `TOOL_SETS`. The mocks never check order or business correctness.
- [agent.py](repair_agent/agent.py): LangChain `init_chat_model` + `bind_tools`, one tool call per turn, error messages returned to the model.
- [scripted.py](repair_agent/scripted.py): the offline test models.
- [tracing.py](repair_agent/tracing.py): spans, business events, experiment directories, optional MLflow.
- [bpmn.py](repair_agent/bpmn.py): BPMN parsing, paths per gateway decision, prompt stripping, activity labels.
- [checks.py](repair_agent/checks.py): workbook checks, data-flow checks, alignment, fitness, deviations.
- [mining.py](repair_agent/mining.py): datasets, filters, KPIs, DFG, variants, model overlay, comparison.
- [eventlog.py](repair_agent/eventlog.py): business and ABM agent logs (CSV), XES, Signavio upload and conformance CSV.
- [api.py](repair_agent/api.py) / [server.py](repair_agent/server.py): FastAPI backend for the UI.
- [frontend/](frontend): React single-page app (four pages, see *Web UI*).

The [ABM reference implementation](https://github.com/a-rebmann/ABM) inspired the provider abstraction, typed tools and the separation of technical traces from business events.

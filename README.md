# Process Atom–guided repair order experiments

This project investigates the impact of different process knowledge representations on agentic business process execution. A tool-calling LLM executes a repair order subprocess for synthetic cases under four knowledge configurations: no process knowledge, conventional process documentation, BPMN, and Process Atoms.

The experiment evaluates process conformance in terms of activity selection, execution order, completeness, and redundancy. Ten mock tools simulate SAP system functionalities, each accepting a case-specific input parameter and returning a structured result. All tool executions are recorded and independently evaluated against the expected process behavior.

The [process document](knowledge/Dokument.pdf), [BPMN model](knowledge/model.bpmn) and [Process Atoms](knowledge/atoms.json) are available. The mock functions have no SAP connection and create no real documents, shipments or messages.

## Quick start

Use Python 3.11 or newer. Run these commands from the repository root on macOS or Linux. The setup installs both provider integrations and preserves an existing `.env`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[anthropic,openai]'
cp -n .env.example .env
chmod 600 .env
python -m repair_agent cases/001.json --knowledge all --preview
```

**Preview works without an API key.** It prints the initial messages for all four knowledge configurations and the ten input schemas under `tools` and their output schemas under `returns`. It makes no model calls and writes no traces. For a smaller installation, choose just `'.[anthropic]'` or `'.[openai]'` in the install command.

## Configure Claude or OpenAI

List the configurations in `.env` on one line, separated by commas. The [template](.env.example) compares Claude Haiku 5.5 at high effort, low effort and with thinking disabled. All three use the same [Anthropic API key](https://console.anthropic.com/settings/keys).

```dotenv
REPAIR_MODELS=anthropic:claude-haiku-5-5@high,anthropic:claude-haiku-5-5@low,anthropic:claude-haiku-5-5@disabled
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
```

Each entry uses `provider:model` with an optional `@effort` for [Claude models](https://platform.claude.com/docs/en/models/overview). Omit the suffix for the provider default. On Haiku 5.5, `@disabled` sends `thinking={"type": "disabled"}` without an effort override. The logs use `disabled` in the effort column to identify this [thinking mode](https://platform.claude.com/docs/en/build-with-claude/thinking). Choose an [effort level](https://platform.claude.com/docs/en/build-with-claude/effort) supported by the model. For OpenAI, use a tool-capable model such as `openai:gpt-4.1-mini` and set [OPENAI_API_KEY](https://platform.openai.com/api-keys). Each pair must be unique. Use `--repeat` for repeated trials.

### Select models for one command

Pass `--model` once or multiple times to override the complete list. For example, this runs one case with two Haiku settings.

```sh
python -m repair_agent cases/001.json --knowledge atoms --model anthropic:claude-haiku-5-5@low --model anthropic:claude-haiku-5-5@disabled
```

An exported `REPAIR_MODELS` takes precedence over the file. The older `REPAIR_MODEL` and `REPAIR_EFFORT` settings still work when the list is absent. The runner checks all required provider keys before starting. Use `--preview` to see the selected models and total executions without API charges. The preview includes each distinct case and knowledge prompt once.


### Replace the knowledge

| `--knowledge` | Input | Supplied to the model |
| --- | --- | --- |
| `baseline` (default) | No file | The same task, case and tools without process knowledge |
| `document` | [Dokument.pdf](knowledge/Dokument.pdf) | Text extracted locally in page order |
| `bpmn` | [model.bpmn](knowledge/model.bpmn) | BPMN XML as text |
| `atoms` | [atoms.json](knowledge/atoms.json) | Serialized Process Atoms |

With `--knowledge all` each pair runs baseline, document, BPMN and atoms in that order. Each execution gets a new model instance, message history and mock ID generator. Within each comparison the task, case, generic instructions, alphabetical tool definitions and model settings stay fixed. Only the knowledge text varies in the initial prompt. Run labels and repetition numbers stay out of the conversation. Model outputs can still vary.

Replace files in `knowledge/` or point `--knowledge-dir` to a directory with the same filenames. The loader appends the selected text to the system message. It reads BPMN XML and Atoms JSON as UTF-8 text.

For `document`, the runner uses `pypdf` to extract text locally and preserve table spacing where possible. Only the extracted text goes into the prompt. Images and diagrams are omitted. Use a searchable, unlocked PDF and apply OCR to scanned pages first. If `Dokument.pdf` is absent, the loader accepts the earlier UTF-8 `document.md` format.

To check the extracted text before sending it to a model, run the preview from the repository root.

```sh
python -m repair_agent cases/001.json --knowledge document --preview
```

### One case per repair item or component

Each file represents one repair item. All four knowledge configurations receive the same six fields, as in [case 003](cases/003.json).

```json
{
  "case_id": "REPAIR-003",
  "item": "led head",
  "fault": "flicker",
  "email": "technik@example.org",
  "packaging": "none",
  "order_type": "component"
}
```

- `packaging` is `none`, `standard_box`, `padded_box`, `large_box` or `long_box`. Only `none` means packaging is unnecessary.
- `order_type` is `standard` or `component`.

The runner records these categories in `runs.csv` and derives the boolean columns below for analysis. The model sees only the categories and the other business facts. To add a case, copy [001.json](cases/001.json) and update the fields.

The [20 cases](cases/) cover all four combinations equally. Each of the 10 product types appears twice, once with packaging required and once without.

| `packaging_required` | `component_order` | Case numbers |
| --- | --- | --- |
| false | false | 001, 006, 012, 014, 017 |
| true | false | 002, 008, 009, 015, 020 |
| false | true | 003, 005, 010, 016, 019 |
| true | true | 004, 007, 011, 013, 018 |

There is no iteration over items within a case. All ten tools stay available. The agent decides which tools to call and in what order.

This is a modeling choice for the experiment. The consolidated activities simulate individual calls with no shared state across cases. This setup can measure whether the agent selects a consolidated activity for a component. It cannot test whether the agent correctly groups multiple components or performs an activity once for a whole group.

### Sources of guidance

The baseline system prompt is empty. The task asks the model to handle the repair request. The model sees a single case, with no expected sequence or scoring labels.

Tools are listed alphabetically. Descriptions state each operation, its inputs and its results. Responses contain no next-step instructions. Every input is available directly from the case. No tool requires a previous result. The mocks validate argument formats and allow out-of-order calls. The same tools and case facts are available in all four conditions.

### Available activities

The agent receives the same ten tools in alphabetical order in every configuration. Tool names use close synonyms for the business activities. The mapping below is for interpreting the logs. The runner sends the model the tool names and descriptions without the mapping.

| Tool | Business activity | Required parameters | Returned fields |
| --- | --- | --- | --- |
| `email_combined_repair_confirmation` | Send Consolidated Repair Order Confirmation | `email` | `confirmation_id`, `status`, `email` |
| `email_packaging_confirmation` | Send Packaging Order Confirmation | `email` | `confirmation_id`, `status`, `email` |
| `email_repair_confirmation` | Send Repair Order Confirmation | `email` | `confirmation_id`, `status`, `email` |
| `issue_combined_inbound_delivery_note` | Create Consolidated Inbound Delivery Note | `item` | `delivery_note_id`, `status`, `item` |
| `issue_inbound_delivery_note` | Create Inbound Delivery Note | `item` | `delivery_note_id`, `status`, `item` |
| `issue_outbound_delivery_note` | Create Outbound Delivery Note | `item` | `delivery_note_id`, `status`, `item` |
| `open_repair_order` | Create Repair Order | `item` | `repair_order_id`, `status`, `item` |
| `order_packaging_material` | Create Packaging Order | `packaging` | `packaging_order_id`, `status`, `packaging` |
| `register_ams_notification` | Create AMS Notification | `fault` | `notification_id`, `status`, `fault` |
| `revise_ams_notification` | Update AMS Notification | `fault` | `revision_id`, `status`, `fault` |

The agent receives parameter schemas and descriptions of the return fields. Each successful call returns a generated ID, a status and the supplied value. The event log stores the supplied arguments and returned values as JSON in `inputs` and `outputs`. Missing, extra or malformed arguments produce a logged error that the agent can correct. The mocks do not check whether a supplied value matches the case. Conformance checks still score the sequence of successful activities.

Three additional tools are enabled alongside the seven process activities. The analysis scores packaging confirmations, outbound delivery notes and AMS revisions as unnecessary. The other four extras remain commented out in [the tool registry](repair_agent/tools.py).

## Read the results

The latest experiment is saved directly in `runs/` or the directory specified by `--output`. The runner replaces its previous CSVs, JSON traces and optional MLflow database when it finishes processing all cases, including any failed executions. Previews, invalid inputs and interruptions during execution leave the previous results intact.

Start with `runs.csv` to compare `tool_sequence` by `model`, `effort`, `case_id` and `knowledge`.

| File | Contents |
| --- | --- |
| `<run_id>.json` | Settings, case ID, configuration, repetition, status, and timed agent, LLM and tool spans. Includes prompts, tool schemas, model responses, returned IDs and errors. |
| `runs.csv` | One row per execution with both case flags, duration, attempt count, error count and `tool_sequence`. This JSON array lists successfully executed tool names in order, preserves duplicates and is empty if no tools ran successfully. |
| `events.csv` | One row per attempt. `tool` records the name the model called. `activity_id` and `activity` identify the business activity for scoring and process mining. Inputs and outputs are JSON encoded. |

**Use `run_id` as the process mining case key.** The original `case_id` groups repeated trials of the same input. Map `activity` to the activity name and `finished_at` to the completion timestamp. Sort by `event_index` within each run. `turn` identifies the model call that requested the activity. Rejected multi-call replies appear in the JSON model trace and generate no tool events. Timestamps are ISO 8601 UTC and durations are milliseconds.

Filter `events.csv` by `status == "ok"` for executed activities, or retain `error` rows to study failed attempts. An executed activity can still be unnecessary or out of order. The runner makes no conformance judgment.

| Run status | Meaning |
| --- | --- |
| `completed` | The model stopped requesting tools with no recorded tool errors. This includes runs with zero calls to tools. |
| `completed_with_errors` | The model finished after one or more tool errors, even if it recovered. |
| `failed` | Execution failed, for example on a provider error, Claude refusal or truncated model response. |
| `turn_limit` | The agent used its last allowed turn to request tools and had no turn left to finish. |

The runner keeps partial traces and continues the experiment after a failed execution. It exits with a nonzero code if any run ended in `failed` or `turn_limit`.

### Conformance analysis

Run all cells in the [notebook](analysis/conformance.ipynb) or run `python analysis/conformance.py` to analyze the latest experiment in `runs/`. For a custom output directory, pass its path to the script. The [percentages](analysis/conformance_percent.csv), [counts](analysis/conformance_counts.csv) and [per-run checks](analysis/conformance_by_run.csv) are saved in `analysis/`. The notebook and all three CSVs separate results by model and effort. The analysis reads recorded settings from the logs, so editing `.env` cannot relabel a previous experiment. No model calls are needed.

### Optional MLflow

```sh
python -m pip install -e '.[mlflow]'
python -m repair_agent cases/003.json --knowledge bpmn --mlflow
```

This writes the current experiment’s traces to `<output>/mlflow.db` under `repair-orders`. A later execution without `--mlflow` removes this database. SQLite is local to the optional tracking backend. No tracking server is required. To inspect a trace from the default output directory, copy `mlflow_trace_id` from its JSON file into the following Python snippet.

```python
import mlflow

mlflow.set_tracking_uri("sqlite:///runs/mlflow.db")
trace = mlflow.get_trace("replace-with-mlflow-trace-id")
print([(span.name, span.status) for span in trace.data.spans])
```

## Run the offline tests

```sh
python -m pip install -e '.[test]'
python -m pytest -q
```

The tests simulate model replies and need no API keys. They cover [provider selection, key handling and error redaction](tests/test_config.py) and [tool calls, case isolation, stopping conditions and exports](tests/test_experiment.py). The MLflow round-trip test runs when the optional tracing dependencies are installed.

## Design and extension points

The [ABM reference implementation](https://github.com/a-rebmann/ABM) inspired the provider abstraction, typed tools and separation of technical traces from business events. This experiment needs one decision maker, so a small explicit loop makes the exact order of calls observable without handoffs or a process graph.

- [inputs.py](repair_agent/inputs.py) defines the case schema, generic instructions and knowledge file mapping.
- [tools.py](repair_agent/tools.py) maps public names such as `open_repair_order` to Python functions such as `create_repair_order()`. Function names serve as stable activity IDs. Docstrings describe capabilities. Pydantic validates the arguments and results against the annotated signatures. Simulated document IDs appear only in results. To extend the tool set, add a function and register its public name in `TOOLS`. The mocks never check order, prior records, flag values or business correctness.
- [agent.py](repair_agent/agent.py) uses LangChain's `init_chat_model` and `bind_tools`. Each turn allows one tool call and returns its result or validation error before the next decision. Only registered functions can run.
- [tracing.py](repair_agent/tracing.py) records agent, model and tool spans at their call boundaries and derives the CSVs directly from the trace. Optional [MLflow spans](https://mlflow.org/docs/latest/genai/tracing/app-instrumentation/manual-tracing/) mirror those boundaries, including rejected tool attempts.
- [`__main__.py`](repair_agent/__main__.py) loads the local configuration, checks the selected provider's key, runs the experiment and saves outputs.

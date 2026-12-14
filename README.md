# Process Atom–guided repair order experiments

This local prototype lets one tool-calling model handle synthetic repair requests under four knowledge configurations. The experiment focuses on which activities the agent selects, how often and in what order. Each of the ten tools accepts one value from the case and returns a structured result.

The [process document](knowledge/Dokument.pdf), [BPMN model](knowledge/model.bpmn) and [Process Atoms](knowledge/atoms_shuffled.json) are available. The mock functions have no SAP connection and create no real documents, shipments or messages.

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

Open **`.env`** in your editor. The [template](.env.example) selects Claude Haiku 5.5. Paste your key after the equals sign on the line for your chosen provider. You can leave the other key blank.

```dotenv
REPAIR_MODEL=anthropic:claude-haiku-5-5
REPAIR_EFFORT=low
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
```

| Model | Set `REPAIR_MODEL` to | Where to get the key | Key variable |
| --- | --- | --- | --- |
| Claude Haiku 5.5 (template default) | `anthropic:claude-haiku-5-5` | [Anthropic Console](https://console.anthropic.com/settings/keys) | `ANTHROPIC_API_KEY` |
| GPT-4.1 mini | `openai:gpt-4.1-mini` | [OpenAI Platform](https://platform.openai.com/api-keys) | `OPENAI_API_KEY` |

For Claude, `REPAIR_EFFORT=low` sets [response effort](https://platform.claude.com/docs/en/build-with-claude/effort) on each model call. Remove the setting to use the provider default. Other providers ignore this setting.

Save the file and run one baseline case. This contacts the selected provider and can incur API charges.

```sh
python -m repair_agent cases/001.json
```

### Switch models

With both keys saved, change only `REPAIR_MODEL` to switch the default. Use `--model` for a single invocation. These commands run the same case and knowledge configuration once with each provider.

```sh
python -m repair_agent cases/001.json --knowledge atoms --model anthropic:claude-haiku-5-5
python -m repair_agent cases/001.json --knowledge atoms --model openai:gpt-4.1-mini
```

For another [Claude model](https://platform.claude.com/docs/en/models/overview), use `anthropic:` followed by its Claude API ID. Both the [Anthropic](https://docs.langchain.com/oss/python/integrations/chat/anthropic) and [OpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai) integrations require a model that supports tool calling.

**If the wrong model runs**, check `--model` first, then the exported shell variable `REPAIR_MODEL`, then `.env`. The runner reads `.env` from the current directory on each launch. Exported keys also take precedence over their file entries. A missing key for the selected provider stops the experiment before the first API call.

**Keep keys local.** Each team member should use their own `.env`. Leave both key fields blank in `.env.example`. Git ignores the private file and its local variants. Run `git check-ignore -v .env` to verify the rule without displaying credentials. Keep keys out of cases, tasks and notebooks. See [GitHub's ignore guidance](https://docs.github.com/en/get-started/git-basics/ignoring-files) and [API key safety guidance](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety).

### Other providers

For a local model, install [Ollama and its LangChain integration](https://docs.langchain.com/oss/python/integrations/chat/ollama). This example assumes the model is already available in a running local Ollama instance. Substitute the tag of your own tool-capable model.

```sh
python -m pip install langchain-ollama
python -m repair_agent cases/001.json --model ollama:gpt-oss:20b
```

For other [LangChain chat providers](https://docs.langchain.com/oss/python/langchain/models), install the provider integration, change `REPAIR_MODEL` and put that provider's credential variable in `.env`. Hosted models receive the case, task, knowledge, tool definitions and conversation. Use synthetic data or an approved provider. Local traces also contain this information.

## Run a comparison

**Each command replaces the previous experiment in its output directory.** To keep results for all four knowledge settings together, use one command with `--knowledge all`. Add `--preview` to inspect the prompts without changing the saved results.

```sh
# One case with a custom task
python -m repair_agent cases/002.json --knowledge atoms --task "Handle this repair request."

# Eight independent executions of one case
python -m repair_agent cases/002.json --knowledge all --repeat 2

# All 20 cases once per knowledge configuration = 80 executions
python -m repair_agent cases/*.json --knowledge all --repeat 1 --output runs
```

Each execution can make several billable calls. One turn is one model call, including the final response. A turn can request multiple tools. `--max-turns` defaults to 20 per execution. Omit `--temperature` to use the provider default. See `python -m repair_agent --help` for all options.

The runner reads the inputs once per experiment. For each case and repetition, `all` runs baseline, document, BPMN and atoms in that order. Each execution gets a new model instance, message history and mock ID generator. The task, case, generic instructions, alphabetical tool definitions and model settings stay fixed. Only the knowledge text varies in the initial prompt. Run labels and repetition numbers stay out of the conversation. Model outputs can still vary.

### Replace the knowledge

| `--knowledge` | Input | Supplied to the model |
| --- | --- | --- |
| `baseline` (default) | No file | The same task, case and tools without process knowledge |
| `document` | [Dokument.pdf](knowledge/Dokument.pdf) | Text extracted locally in page order |
| `bpmn` | [model.bpmn](knowledge/model.bpmn) | BPMN XML as text |
| `atoms` | [atoms_shuffled.json](knowledge/atoms_shuffled.json) | One fixed permutation of all 11 Process Atoms |

The Atoms condition uses the same saved shuffle on every execution. [atoms.json](knowledge/atoms.json) preserves the original and serves as a fallback if the shuffled file is absent.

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

Start with `runs.csv` to compare `tool_sequence` by `model`, `case_id` and `knowledge`.

| File | Contents |
| --- | --- |
| `<run_id>.json` | Settings, case ID, configuration, repetition, status, and timed agent, LLM and tool spans. Includes prompts, tool schemas, model responses, returned IDs and errors. |
| `runs.csv` | One row per execution with both case flags, duration, attempt count, error count and `tool_sequence`. This JSON array lists successfully executed tool names in order, preserves duplicates and is empty if no tools ran successfully. |
| `events.csv` | One row per attempt. `tool` records the name the model called. `activity_id` and `activity` identify the business activity for scoring and process mining. Inputs and outputs are JSON encoded. |

**Use `run_id` as the process mining case key.** The original `case_id` groups repeated trials of the same input. Map `activity` to the activity name and `finished_at` to the completion timestamp. Sort by `event_index` within each run. `turn` groups calls requested together. Timestamps are ISO 8601 UTC and durations are milliseconds.

Filter `events.csv` by `status == "ok"` for executed activities, or retain `error` rows to study failed attempts. An executed activity can still be unnecessary or out of order. The runner makes no conformance judgment.

| Run status | Meaning |
| --- | --- |
| `completed` | The model stopped requesting tools with no recorded tool errors. This includes runs with zero calls to tools. |
| `completed_with_errors` | The model finished after one or more tool errors, even if it recovered. |
| `failed` | Execution failed, for example on a provider error, Claude refusal or truncated model response. |
| `turn_limit` | The agent used its last allowed turn to request tools and had no turn left to finish. |

The runner keeps partial traces and continues the experiment after a failed execution. It exits with a nonzero code if any run ended in `failed` or `turn_limit`.

### Conformance analysis

Run all cells in the [notebook](analysis/conformance.ipynb) or run `python analysis/conformance.py` to analyze the latest experiment in `runs/`. For a custom output directory, pass its path to the script. The [percentages](analysis/conformance_percent.csv), [counts](analysis/conformance_counts.csv) and [per-run checks](analysis/conformance_by_run.csv) are saved in `analysis/`. No model calls are needed.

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
- [agent.py](repair_agent/agent.py) uses LangChain's `init_chat_model` and `bind_tools`. Each turn executes the model's calls sequentially, returns results or validation errors as tool messages and lets the model decide how to continue. Only registered functions can run.
- [tracing.py](repair_agent/tracing.py) records agent, model and tool spans at their call boundaries and derives the CSVs directly from the trace. Optional [MLflow spans](https://mlflow.org/docs/latest/genai/tracing/app-instrumentation/manual-tracing/) mirror those boundaries, including rejected tool attempts.
- [`__main__.py`](repair_agent/__main__.py) loads the local configuration, checks the selected provider's key, runs the experiment and saves outputs.

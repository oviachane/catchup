# CatchUp – The Student Academic Planner

AI-powered academic planner that helps students recover from unexpected disruptions.
See [ROADMAP.md](ROADMAP.md) for the development plan.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in the values
```

## Demo data

```bash
python -m core.seed --reset   # login: demo / demo1234
```

## AI assistant

By default the disruption assistant runs in **mock** mode: offline rules, no API call.
To use the course's LUXIA API, set in `.env`:

```
LLM_PROVIDER=luxia
LLM_API_KEY=<your key>
```

Then check the connection once with `python -m scripts.check_llm`. Tests never call the API.

## Run

```bash
streamlit run app/main.py
```

## Evaluation

```bash
python -m evaluation.run                                  # offline, free
python -m evaluation.run --provider luxia --use-credits   # real model (uses course credits)
```

The report is written to `evaluation/results/`.

## Test

```bash
pytest
```

## Structure

| Folder | Content |
|---|---|
| `app/` | Streamlit user interface |
| `core/` | Configuration, data model, database access |
| `engine/` | Deterministic planning engine |
| `agent/` | AI agent (LLM adapter, disruption analysis) |
| `evaluation/` | Evaluation scenarios and reports |
| `tests/` | pytest tests |
| `data/` | Local SQLite database and synthetic dataset (not committed) |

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

## Run

```bash
streamlit run app/main.py
```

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
| `tests/` | pytest tests |
| `data/` | Local SQLite database and synthetic dataset (not committed) |

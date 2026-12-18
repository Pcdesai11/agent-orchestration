# Agent Orchestration System

A supervisor-led desk that delegates work to specialist agents, keeps memory across runs, and stops for a person before a risky action.

Most agent demos are a single loop with a prompt. This one separates routing, specialist tool use, durable memory, a task queue, and a human escalation path.

## What it does

1. A request lands in the API and is queued on Redis through Celery.
2. A LangGraph supervisor chooses the next specialist: researcher, analyst, writer, or reviewer.
3. Specialists call tools: memory search, operating notes, a restricted calculator, and a policy scan.
4. PostgreSQL stores tasks, run events, escalations, and memory records. ChromaDB stores vectors for semantic recall.
5. If the request would email people, publish, delete, spend, or commit the university, the graph interrupts and opens an escalation.
6. A person approves, rejects, or asks for a revision. The same checkpointed run resumes.
7. The desk shows the live timeline, memory, and the escalation queue.

OpenAI and Anthropic are both wired in. The supervisor and reviewer prefer Anthropic when that key is present. Specialists prefer OpenAI. If neither key is set, a deterministic offline provider runs the same graph so the system can be demoed without a billable model call.

## Architecture

```text
Desk UI
    -> FastAPI
        -> Celery worker (Redis broker)
            -> LangGraph supervisor
                -> researcher / analyst / writer / reviewer
                -> tools
                -> PostgreSQL checkpointer + records
                -> ChromaDB memory
        -> escalation queue -> resume checkpoint
```

Policy is enforced in code, not only in the prompt. A model cannot finish a risky request until a person has approved it. Approval records the decision. It does not send mail or change an outside system.

## Run with Docker

```bash
cp .env.example .env
docker compose up --build
```

- Desk: http://localhost:8000
- API docs: http://localhost:8000/docs

Add `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` to `.env` for live models.

## Run locally

Python 3.12, PostgreSQL, and Redis are required for the full stack. Chroma runs embedded unless `CHROMA_MODE=http`.

```bash
python -m pip install -r requirements-full.txt
cp .env.example .env
python scripts/seed_memory.py
cd web && npm install && npm run build && cd ..
uvicorn app.api.main:app --reload --port 8000
celery -A app.queue.celery_app.celery_app worker --loglevel=INFO --pool=solo
```

The built desk is served by the API at http://localhost:8000. For UI work, `npm run dev` in `web/` starts Vite on port 5173 and proxies API calls to port 8000.

The earlier Streamlit desk is still in `app/ui/streamlit_app.py` if you want it.

## Vercel demo

`requirements.txt` is the slim set Vercel installs. It stays under the function size and file-count limits, so the live model clients are installed from `requirements-full.txt` instead. On Vercel the desk uses the offline provider and runs each task in the request because there is no Celery worker. Serverless instances do not share a database, so the page keeps the latest desk snapshot in the browser and sends it back on the next request. The full stack still uses PostgreSQL, Redis, Celery, ChromaDB, OpenAI, and Anthropic.

On one machine without a worker, set `CELERY_EAGER=true` and start only the API and the desk.

Offline graph, without the API:

```bash
python -m app.cli "Draft a launch brief for the Northline campus pilot."
```

## Demo path

1. Run **Launch brief**. The supervisor should call researcher, analyst, writer, and reviewer, then store the outcome in memory.
2. Run **Recall prior work**. The researcher should find the earlier outcome.
3. Run **Needs approval**. The run should pause in Escalations. Approve it and confirm the resumed answer says a person approved the held action.

## Tests

```bash
python -m pytest
```

Install `requirements-full.txt` before running tests. They use the offline provider, SQLite, and a temporary Chroma directory. They cover tool safety, supervisor delegation, memory recall, escalation, resume, rejection, and the HTTP API.

## Layout

- `app/orchestration` — LangGraph supervisor, specialists, policy, checkpoints
- `app/memory` — PostgreSQL records and Chroma vectors
- `app/tools` — specialist tools
- `app/queue` — Celery tasks
- `app/api` — HTTP control plane
- `app/ui` — Streamlit desk

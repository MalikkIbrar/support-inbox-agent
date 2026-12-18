# Support Inbox Agent

A 24/7 AI support agent that reads incoming support emails, **classifies** them, **drafts replies from a knowledge base (RAG)**,
**escalates** anything it is not sure about, and shows everything on a **live web panel** — including a worker heartbeat and a
supervisor that **recovers on its own** when a worker dies or freezes.

![live panel demo](docs/demo.gif)

> Demo data only: all emails in `data/sample_emails.json` are fictional and there is no real mailbox connection.
> With no API key the agent runs on a built-in **offline demo model** (deterministic, clearly labelled in the UI) so the project
> runs anywhere. Set `ANTHROPIC_API_KEY` to draft with a real LLM. No keys are stored in this repository.

## What it does

| Step | How |
|---|---|
| **Receive** | `POST /api/emails` (or the *Inject emails* button) puts an email in a SQLite-backed queue |
| **Claim** | Workers *pull* emails themselves. A claim is a **lease** renewed by the worker heartbeat; an email is never handled by two workers at once |
| **Classify** | billing · refund · shipping · technical · account · legal_risk · other (+ confidence) |
| **Retrieve (RAG)** | The email is matched against `data/kb/*.md` (BM25 over heading-sized chunks, no external vector DB) |
| **Draft** | The LLM writes a reply using **only** the retrieved excerpts, and the sources are shown next to it |
| **Escalate** | A human gets it when: the topic is `legal_risk` (always), nothing in the KB matches, or confidence < `ESCALATE_BELOW` |
| **Show** | Live panel over Server-Sent Events: workers + heartbeat age, inbox lanes, the selected email with its sources and reasoning, and an event feed |
| **Recover** | A supervisor restarts dead workers, kills frozen ones and returns their email to the queue — nobody has to notice |

## Architecture

```mermaid
flowchart LR
  M[Incoming email] --> Q[(SQLite queue<br/>leases + attempts)]
  Q -->|worker pulls| W1[Worker 1]
  Q -->|worker pulls| W2[Worker N]
  W1 --> A[Agent: classify → RAG → draft → escalate?]
  A --> KB[(Knowledge base<br/>BM25)]
  A --> L{{LLM<br/>Anthropic or offline}}
  W1 -. heartbeat .-> Q
  S[Supervisor] -- watches heartbeats --> Q
  S -- restart / kill / requeue --> W1
  Q --> P[FastAPI panel<br/>SSE]
  P --> UI[Live web panel]
```

### Supervision: dead vs stuck
* **DEAD** – the process is gone (or a zombie) or its heartbeat is older than `DEAD_AFTER_S`. The panel shows it **stopped**, its
  email returns to *waiting* (attempts+1) and the supervisor restarts the worker.
* **STUCK** – the process is alive and beating, but made no progress for `STUCK_AFTER_S`. The supervisor kills it, requeues the email and restarts it.
  (The heartbeat runs on its own thread, so a hung agent call is visible as "alive, no progress".)
* An email that fails 3 times becomes **failed** with an alert in the feed instead of looping forever.
* A worker that lost its lease gets `False` from `heartbeat()/finish()` and its late result is discarded (fencing).

Try it in the UI: **Kill worker (kill -9)** → *stopped* within seconds → email back in *Waiting* → worker restarted → email done.
**Freeze next worker** → *stuck* detected → killed → restarted → email done.

## Run it

```bash
python -m venv .venv && .venv/Scripts/activate        # or: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                   # optional
uvicorn app.main:app --port 8000                       # http://localhost:8000
```

Docker (non-root, all capabilities dropped, memory-limited):

```bash
docker compose up --build        # http://localhost:8000
```

Use a real model: `ANTHROPIC_API_KEY=… uvicorn app.main:app` (model via `LLM_MODEL`).

## API

| | |
|---|---|
| `POST /api/emails` `{sender, subject, body}` | queue an email |
| `GET /api/emails`, `GET /api/emails/{id}` | inbox / one email with category, confidence, draft, sources, escalation reason |
| `GET /api/panel/status`, `GET /api/panel/stream` (SSE) | `{workers, jobs, events}` — same contract as my other projects (Foreman, Scrivio) so one Panel can show them all |
| `POST /api/demo/inject?count=5`, `/api/demo/hang-next`, `/api/demo/kill-worker` | demo / chaos controls |

## Tests

```bash
pytest                      # 15 tests: classification, RAG, escalation, lease/claim, API, and real kill -9 / freeze recovery
```
The recovery tests start real worker processes, `kill -9` one and freeze another, and assert the email still gets finished with no human action.

## Screenshots

| | |
|---|---|
| ![](docs/img/02-working.png) Workers pulling emails | ![](docs/img/03-worker-killed.png) Worker killed → *stopped* |
| ![](docs/img/04-recovered.png) Supervisor restarted it, queue drained | ![](docs/img/05-escalation-detail.png) Escalation with the reason |
| ![](docs/img/06-draft-detail.png) Draft reply with KB sources | |

## Layout
```
app/        agent.py (classify→RAG→draft→escalate) · llm.py · kb.py · queue.py · worker.py · supervisor.py · main.py (API + SSE)
web/        index.html · app.js · style.css (no build step)
data/       kb/*.md (knowledge base) · sample_emails.json (fictional)
tests/      unit + real-process recovery tests
scripts/    capture.cjs (screenshots/video via Playwright) · make_gif.py
```

## Honest limits
The mailbox is simulated (no IMAP/Gmail connector yet) and replies are drafts, not sent. The offline model is rule-based; quality
numbers only mean something with a real LLM. SQLite is right for one machine; a multi-host deployment would swap the queue for Postgres/Redis (the queue module is the only place to change).

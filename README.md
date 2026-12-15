# AgentOps – Autonomous AI IT Incident Management System

AgentOps is a modular, multi-agent AI IT incident management system built with **LangGraph**, **LangChain**, **Google Gemini**, **ChromaDB**, **psutil**, **requests**, **Pydantic**, and **Streamlit**.

It demonstrates autonomous incident triage, root-cause investigation (separating confirmed facts from hypotheses), RAG-based runbook retrieval, safe simulated recovery planning with human-in-the-loop approval (`interrupt` / `resume`), post-recovery verification with retry/escalation routing, and Markdown incident reporting.

## Architecture & Workflow

```text
Incident Input ──▶ Triage Agent ──▶ Investigation Agent ──▶ Knowledge Agent (RAG)
                                           ▲                         │
                                           │ (Retry if unresolved)   ▼
Final Report ◀── Verification Agent ◀── Execution ◀── Human Approval ◀── Resolution Agent
```

### Five Specialized Agents
1. **Triage Agent**: Categorizes incidents (HTTP, CPU, RAM, Disk, Database), assigns severity (`Critical`–`Low`), and sets priority (`P1`–`P4`).
2. **Investigation Agent**: Analyzes server metrics and parsed logs, strictly separating **Confirmed Findings** (observed facts) from **Hypotheses** (inferred causes).
3. **Knowledge Agent (RAG)**: Queries an in-memory ChromaDB vector store (`EphemeralClient`) of `.pdf`, `.txt`, and `.md` runbooks to retrieve cited troubleshooting procedures.
4. **Resolution Agent**: Proposes safe, input-validated **simulated** recovery actions (`is_simulated=True`) and pauses at a LangGraph `interrupt()` gate until a human operator approves or rejects.
5. **Verification Agent**: Re-evaluates server health, computes before-and-after metric comparisons, routes unresolved incidents back to Investigation (up to `max_retries`), or escalates and generates the final `IncidentReport`.

## Key Features
- **7-Page Guided Streamlit UI**:
  - **Overview Dashboard**: Live incident metrics, latest server health, and one-click sample launch.
  - **Incident Management**: Two streamlined input options—**Upload Server Logs (`.log` / `.txt`)** and **Sample Incidents (Demo)**—plus workflow dispatch.
  - **Agent Workflow**: Visual 5-step progress bar, per-agent structured findings, and execution history timeline.
  - **Human Approval Center**: Review proposed simulated actions and **Approve & Execute** or **Reject & Escalate**.
  - **Incident Reports**: View and download completed `.md` incident reports.
  - **Server Monitoring**: Live local host monitoring (`psutil` CPU/RAM/Disk/Network + `requests` HTTP health checks), configurable thresholds, periodic polling, and one-click incident creation from detected anomalies.
  - **Knowledge Base**: Pre-seeded with 4 IT runbooks; upload custom `.pdf`, `.txt`, or `.md` runbooks and test RAG search queries.
- **Resilient Execution**: Uses Gemini (`gemini-2.5-flash`) when `GEMINI_API_KEY` is configured and automatically falls back to deterministic rule-based / RAG-only execution if offline or unconfigured.
- **Safety First**: Recovery tools are strictly simulated and never run shell commands or destructive operations.

## Local Setup & Running

```bash
pip install -r requirements.txt
```

Create `.streamlit/secrets.toml` from the template (optional for fallback mode, required for Gemini LLM):

```toml
GEMINI_API_KEY = "your-gemini-api-key-here"
```

Run tests and start the app:

```bash
pytest -v
streamlit run app.py
```

## Streamlit Community Cloud Deployment
1. Push this repository to GitHub (`.gitignore` excludes `.streamlit/secrets.toml`).
2. Create a new app on [Streamlit Community Cloud](https://share.streamlit.io/) with `app.py` as the main file.
3. Add `GEMINI_API_KEY` (and optional LangSmith keys) in **App Settings → Secrets**.
4. **Storage Note**: Designed for ephemeral cloud environments—monitoring history, incident records, LangGraph checkpoints (`MemorySaver`), and ChromaDB indexes (`EphemeralClient`) run in memory without requiring an external database.

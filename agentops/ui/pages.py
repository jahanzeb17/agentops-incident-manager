"""Streamlined, easy-to-navigate Streamlit pages for AgentOps."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from agentops.incidents import SAMPLE_INCIDENTS
from agentops.schemas.monitoring import MonitoringThresholds, SimulatedScenario
from agentops.schemas.state import AgentOpsState
from agentops.ui.session import (
    go_to_page,
    is_gemini_configured,
    submit_approval_decision,
    trigger_workflow,
)


def _source_badge(is_simulated: bool) -> str:
    return "SIMULATED DEMO" if is_simulated else "REAL (local_host)"


# ---------------------------------------------------------------------------
# 1. Overview Dashboard
# ---------------------------------------------------------------------------
def render_overview_page() -> None:
    st.header("Overview Dashboard")
    st.caption(
        "Follow the 3-step flow: **Create/Upload Incident** → **Review Agent Workflow & Approve** → **Download Report**."
    )

    manager = st.session_state.incident_manager
    monitoring = st.session_state.monitoring_service
    stats = manager.get_statistics()

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Incidents", stats["total"])
    c2.metric("Active", stats["open"] + stats["investigating"])
    c3.metric("Pending Approval", stats["awaiting_approval"])
    c4.metric("Resolved", stats["resolved"])
    c5.metric("Escalated", stats["escalated"])

    if st.session_state.pending_interrupts:
        st.warning(
            f"**{len(st.session_state.pending_interrupts)} incident(s)** waiting for your approval before recovery can execute."
        )
        if st.button("Go to Human Approval Center →", type="primary", key="ov_goto_approval"):
            go_to_page("Human Approval Center")

    st.divider()
    col_health, col_quick = st.columns([3, 2])

    with col_health:
        st.subheader("Server Health")
        latest = monitoring.get_latest_snapshot()
        if latest is None:
            st.info("No health check run yet. Click below to inspect local host CPU, RAM, and Disk.")
            if st.button("Check Local Server Health", key="overview_collect_btn"):
                monitoring.run_manual_check()
                st.rerun()
        else:
            st.caption(
                f"Source: **{_source_badge(latest.is_simulated)}** | "
                f"Captured: `{latest.timestamp.strftime('%H:%M:%S UTC')}`"
            )
            m = latest.system_metrics
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("CPU", f"{m.cpu_percent:.1f}%")
            m2.metric("RAM", f"{m.ram_percent:.1f}%")
            m3.metric("Disk", f"{m.disk_percent:.1f}%")
            if latest.http_health is not None:
                m4.metric(
                    "HTTP",
                    str(latest.http_health.status_code or "ERR"),
                    delta=f"{latest.http_health.response_time_ms or 0:.0f} ms",
                )
            else:
                m4.metric("HTTP", "Not Set")

    with col_quick:
        st.subheader("Quick Start")
        sample_keys = list(SAMPLE_INCIDENTS.keys())
        chosen_sample = st.selectbox(
            "Try a Sample Incident",
            options=sample_keys,
            format_func=lambda k: SAMPLE_INCIDENTS[k].title,
            key="overview_sample_select",
        )
        b_col1, b_col2 = st.columns(2)
        if b_col1.button("Launch Sample & Run Agents", type="primary", key="overview_launch_btn", use_container_width=True):
            rec = manager.create_from_sample(chosen_sample, collector=monitoring.collector)
            trigger_workflow(rec.incident_input)
            st.success(f"Started `{rec.incident_id}` — ready in **Human Approval Center**.")
        if b_col2.button("Upload Log File →", key="overview_upload_btn", use_container_width=True):
            go_to_page("Incident Management")

    st.divider()
    st.subheader("Recent Incidents")
    records = manager.list_incidents(limit=10)
    if not records:
        st.info("No incidents yet. Launch a sample above or upload a `.txt` / `.log` file.")
    else:
        rows = [
            {
                "ID": r.incident_id,
                "Title": r.incident_input.title,
                "Source": r.incident_input.input_type.value,
                "Severity": r.severity.value if r.severity else "Pending",
                "Status": r.status.value,
                "Simulated": r.incident_input.is_simulated,
            }
            for r in records
        ]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# 2. Server Monitoring
# ---------------------------------------------------------------------------
def render_monitoring_page() -> None:
    st.header("Server Monitoring")
    monitoring = st.session_state.monitoring_service
    manager = st.session_state.incident_manager

    mode_col, ctrl_col = st.columns([2, 1])
    with mode_col:
        target_url = st.text_input(
            "Optional HTTP Health Check URL",
            placeholder="https://httpbin.org/status/200",
            key="mon_target_url",
        )
        use_sim = st.checkbox("Use Simulated Demo Scenario (instead of real local psutil)", value=False)
        sim_scenario = None
        if use_sim:
            sim_scenario = st.selectbox(
                "Simulated Scenario",
                options=list(SimulatedScenario),
                format_func=lambda s: s.value,
            )

    with ctrl_col:
        st.write("Monitoring Controls")
        if st.button("Run Health Check", type="primary", use_container_width=True):
            snap, event = monitoring.run_manual_check(
                target_url=target_url.strip() or None,
                simulated_scenario=sim_scenario,
            )
            if event:
                st.warning(f"{event.title}: {event.summary}")
            else:
                st.success(f"Snapshot `{snap.snapshot_id}` healthy ({_source_badge(snap.is_simulated)}).")

        poll_interval = st.number_input("Poll Interval (s)", min_value=2, max_value=120, value=15)
        p1, p2 = st.columns(2)
        if p1.button("Start Polling", use_container_width=True):
            monitoring.start_periodic_monitoring(
                interval_seconds=float(poll_interval),
                target_url=target_url.strip() or None,
                simulated_scenario=sim_scenario,
            )
        if p2.button("Stop Polling", use_container_width=True):
            monitoring.stop_periodic_monitoring()
        st.caption(f"Status: **{'Active' if monitoring.is_monitoring_active() else 'Stopped'}**")

    with st.expander("Configure Anomaly Thresholds"):
        t = monitoring.thresholds
        with st.form("thresholds_form"):
            tc1, tc2, tc3 = st.columns(3)
            cpu_w = tc1.number_input("CPU Warning %", 1.0, 99.0, float(t.cpu_warning))
            cpu_c = tc1.number_input("CPU Critical %", 2.0, 100.0, float(t.cpu_critical))
            ram_w = tc2.number_input("RAM Warning %", 1.0, 99.0, float(t.ram_warning))
            ram_c = tc2.number_input("RAM Critical %", 2.0, 100.0, float(t.ram_critical))
            disk_w = tc3.number_input("Disk Warning %", 1.0, 99.0, float(t.disk_warning))
            disk_c = tc3.number_input("Disk Critical %", 2.0, 100.0, float(t.disk_critical))
            lat_w = tc1.number_input("HTTP Latency Warn (ms)", 10.0, 10000.0, float(t.response_time_warning_ms))
            lat_c = tc2.number_input("HTTP Latency Crit (ms)", 20.0, 30000.0, float(t.response_time_critical_ms))
            if st.form_submit_button("Save Thresholds"):
                try:
                    new_t = MonitoringThresholds(
                        cpu_warning=cpu_w,
                        cpu_critical=cpu_c,
                        ram_warning=ram_w,
                        ram_critical=ram_c,
                        disk_warning=disk_w,
                        disk_critical=disk_c,
                        response_time_warning_ms=lat_w,
                        response_time_critical_ms=lat_c,
                    )
                    monitoring.update_thresholds(new_t)
                    st.success("Thresholds updated.")
                except Exception as exc:
                    st.error(f"Invalid thresholds: {exc}")

    st.divider()
    snapshots = monitoring.get_recent_snapshots(limit=30)
    if snapshots:
        st.subheader("Metrics History")
        chart_df = pd.DataFrame(
            [
                {
                    "Time": s.timestamp.strftime("%H:%M:%S"),
                    "CPU %": s.system_metrics.cpu_percent,
                    "RAM %": s.system_metrics.ram_percent,
                    "Disk %": s.system_metrics.disk_percent,
                }
                for s in snapshots
            ]
        ).set_index("Time")
        st.line_chart(chart_df)

    st.subheader("Detected Anomaly Events")
    events = monitoring.get_recent_events(limit=20)
    if not events:
        st.info("No anomaly events detected yet.")
    else:
        for ev in reversed(events):
            with st.container(border=True):
                ec1, ec2 = st.columns([4, 1])
                ec1.markdown(f"**{ev.title}** (`{ev.event_id}`)")
                ec1.write(ev.summary)
                if ec2.button("Create Incident", key=f"ev_inc_{ev.event_id}"):
                    rec = manager.create_from_monitoring_event(ev)
                    st.session_state.selected_incident_id = rec.incident_id
                    st.success(f"Created `{rec.incident_id}` in Incident Management.")


# ---------------------------------------------------------------------------
# 3. Incident Management (2 Input Options Only: Log Upload + Sample Incidents)
# ---------------------------------------------------------------------------
def render_incidents_page() -> None:
    st.header("Incident Management")
    st.caption("Create an incident using **Upload Server Logs** or **Sample Incidents**, then click **Run Workflow**.")

    manager = st.session_state.incident_manager
    monitoring = st.session_state.monitoring_service

    tab_logs, tab_sample = st.tabs(["1. Upload Server Logs (.log / .txt)", "2. Sample Incidents (Demo)"])

    with tab_logs:
        uploaded_log = st.file_uploader("Upload Server Log (.log or .txt)", type=["log", "txt"])
        c_title, c_svc = st.columns(2)
        l_title = c_title.text_input("Incident Title (optional)", key="log_title_input", placeholder="Order API HTTP 500 Outage")
        l_service = c_svc.text_input("Affected Service (optional)", key="log_service_input", placeholder="order-api-gateway")
        if st.button("Parse Logs & Create Incident", type="primary", key="create_log_inc_btn"):
            if uploaded_log is None:
                st.error("Please upload a .log or .txt file first.")
            else:
                try:
                    rec = manager.create_from_log_upload(
                        filename=uploaded_log.name,
                        content=uploaded_log.getvalue(),
                        title=l_title or None,
                        affected_service=l_service or None,
                    )
                    st.session_state.selected_incident_id = rec.incident_id
                    st.success(f"Parsed `{uploaded_log.name}` and created `{rec.incident_id}`.")
                except Exception as exc:
                    st.error(f"Log parsing error: {exc}")

    with tab_sample:
        sample_id = st.selectbox(
            "Choose a Simulated Sample Incident",
            options=list(SAMPLE_INCIDENTS.keys()),
            format_func=lambda k: f"{SAMPLE_INCIDENTS[k].title} ({SAMPLE_INCIDENTS[k].affected_service})",
        )
        st.write(SAMPLE_INCIDENTS[sample_id].description)
        if st.button("Create Sample Incident", type="primary", key="create_sample_btn"):
            rec = manager.create_from_sample(sample_id, collector=monitoring.collector)
            st.session_state.selected_incident_id = rec.incident_id
            st.success(f"Created simulated incident `{rec.incident_id}`.")

    st.divider()
    st.subheader("Incident Queue")
    records = manager.list_incidents(limit=50)
    if not records:
        st.info("No incidents yet. Upload a log file or create a sample incident above.")
        return

    sim_healthy = st.checkbox(
        "Simulate healthy post-recovery check (for demo incidents)",
        value=True,
        help="Uncheck to test verification failure, retry loop, and escalation.",
    )
    for rec in records:
        with st.container(border=True):
            c1, c2, c3 = st.columns([3, 1, 1])
            c1.markdown(f"**{rec.incident_input.title}** (`{rec.incident_id}`)")
            c1.caption(
                f"Source: {rec.incident_input.input_type.value} | Status: **{rec.status.value}** | "
                f"Severity: {rec.severity.value if rec.severity else 'Pending'}"
            )
            if c2.button("Run Workflow", key=f"run_wf_{rec.incident_id}", type="primary", use_container_width=True):
                trigger_workflow(
                    rec.incident_input,
                    simulated_post_check_healthy=sim_healthy,
                )
                go_to_page("Agent Workflow")
            if c3.button("View Details", key=f"inspect_{rec.incident_id}", use_container_width=True):
                st.session_state.selected_incident_id = rec.incident_id
                go_to_page("Agent Workflow")


# ---------------------------------------------------------------------------
# 4. Agent Workflow
# ---------------------------------------------------------------------------
def render_workflow_page() -> None:
    st.header("Agent Workflow")
    states: dict[str, AgentOpsState] = st.session_state.workflow_states
    if not states:
        st.info("No workflow run yet. Go to **Incident Management** to upload a log or launch a sample.")
        if st.button("Go to Incident Management →", type="primary"):
            go_to_page("Incident Management")
        return

    ids = list(states.keys())
    default_idx = (
        ids.index(st.session_state.selected_incident_id)
        if st.session_state.selected_incident_id in ids
        else 0
    )
    selected_id = st.selectbox("Select Incident", options=ids, index=default_idx)
    st.session_state.selected_incident_id = selected_id
    state = states[selected_id]

    # Visual step progress bar
    p1, p2, p3, p4, p5 = st.columns(5)
    p1.success("1. Triage ✓") if state.triage else p1.info("1. Triage")
    p2.success("2. Investigate ✓") if state.investigation else p2.info("2. Investigate")
    p3.success("3. Knowledge ✓") if state.knowledge else p3.info("3. Knowledge")
    if state.approval_status == "approved":
        p4.success("4. Approved ✓")
    elif state.approval_status == "pending":
        p4.warning("4. Approval ⏳")
    else:
        p4.info("4. Resolution")
    if state.is_resolved:
        p5.success("5. Verified ✓")
    elif state.escalated:
        p5.error("5. Escalated")
    else:
        p5.info("5. Verify")

    if selected_id in st.session_state.pending_interrupts:
        st.warning("This workflow is paused at the **Human Approval Gate**.")
        if st.button("Review & Approve in Human Approval Center →", type="primary"):
            go_to_page("Human Approval Center")
    elif state.final_report is not None:
        st.success(f"Workflow completed: **{state.final_report.final_status}**")
        if st.button("View & Download Final Report →", type="primary"):
            go_to_page("Incident Reports")

    with st.expander("Agent 1: Triage Agent", expanded=True):
        if state.triage is None:
            st.write("Pending...")
        else:
            t = state.triage
            tc1, tc2, tc3 = st.columns(3)
            tc1.metric("Category", t.category)
            tc2.metric("Severity", t.severity.value)
            tc3.metric("Priority", t.priority)
            st.write(f"**Rationale** (`{t.analysis_mode}`): {t.rationale}")

    with st.expander("Agent 2: Investigation Agent", expanded=True):
        if state.investigation is None:
            st.write("Pending...")
        else:
            inv = state.investigation
            col_f, col_h = st.columns(2)
            with col_f:
                st.markdown("**Confirmed Findings (Observed Facts)**")
                for item in inv.confirmed_findings:
                    st.write(f"- {item}")
            with col_h:
                st.markdown("**Hypotheses (Inferred Causes)**")
                for item in inv.hypotheses:
                    st.write(f"- {item}")
            st.write(f"**Root Cause Candidates**: {', '.join(inv.root_cause_candidates)}")

    with st.expander("Agent 3: Knowledge Agent (RAG)", expanded=True):
        if state.knowledge is None:
            st.write("Pending...")
        else:
            kb = state.knowledge
            st.write(f"**Cited Sources**: {', '.join(kb.document_sources) or 'None'}")
            for proc in kb.recommended_procedures:
                st.write(f"- {proc}")

    with st.expander("Agent 4: Resolution Agent & Human Approval", expanded=True):
        if state.resolution is None:
            st.write("Pending...")
        else:
            res = state.resolution
            st.write(f"**Plan**: {res.plan_summary} (Approval: **{state.approval_status}**)")
            for act in res.proposed_actions:
                st.write(f"- `{act.tool_name}` ({act.risk_level} risk, simulated={act.is_simulated}): {act.description}")
            if state.execution_results:
                st.markdown("**Simulated Execution Results**")
                for ex in state.execution_results:
                    st.write(f"- `{ex.tool_name}` → {ex.output_message}")

    with st.expander("Agent 5: Verification Agent", expanded=True):
        if state.verification is None:
            st.write("Waiting for human approval and execution.")
        else:
            ver = state.verification
            st.write(f"**Status**: {ver.status_label} — {ver.verification_summary}")
            if ver.comparisons:
                cmp_df = pd.DataFrame([c.model_dump() for c in ver.comparisons])
                st.dataframe(cmp_df, use_container_width=True, hide_index=True)

    with st.expander("Execution History Timeline", expanded=False):
        hist_rows = [
            {
                "Time": s.timestamp.strftime("%H:%M:%S"),
                "Agent": s.agent_name,
                "Status": s.status,
                "Mode": s.analysis_mode,
                "Summary": s.summary,
            }
            for s in state.execution_history
        ]
        st.dataframe(pd.DataFrame(hist_rows), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# 5. Knowledge Base
# ---------------------------------------------------------------------------
def render_knowledge_page() -> None:
    st.header("Knowledge Base (ChromaDB RAG)")
    kb = st.session_state.knowledge_base
    st.caption(f"In-memory ChromaDB store active with **{kb.chunk_count()}** indexed chunk(s).")

    col_up, col_search = st.columns(2)
    with col_up:
        st.subheader("Upload Runbook")
        doc_file = st.file_uploader("Upload PDF, TXT, or Markdown", type=["pdf", "txt", "md"])
        doc_title = st.text_input("Document Title (optional)")
        if st.button("Index Document", type="primary"):
            if doc_file is None:
                st.error("Please select a .pdf, .txt, or .md file.")
            else:
                try:
                    chunks = kb.ingest_file(
                        filename=doc_file.name,
                        content=doc_file.getvalue(),
                        title=doc_title.strip() or doc_file.name,
                    )
                    st.success(f"Indexed `{doc_file.name}` ({chunks} chunks).")
                except Exception as exc:
                    st.error(f"Failed to index document: {exc}")

    with col_search:
        st.subheader("Test RAG Search")
        query = st.text_input("Search Query", placeholder="HTTP 500 connection pool exhausted")
        if st.button("Search"):
            if query.strip():
                results = kb.search(query, top_k=3)
                for r in results:
                    with st.container(border=True):
                        st.markdown(f"**{r.title}** (`{r.source}`, score={r.relevance_score})")
                        st.write(r.excerpt)

    st.divider()
    st.subheader("Indexed Documents")
    st.dataframe(pd.DataFrame(kb.list_documents()), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# 6. Human Approval Center
# ---------------------------------------------------------------------------
def render_approval_page() -> None:
    st.header("Human Approval Center")
    pending: dict[str, dict] = st.session_state.pending_interrupts

    if not pending:
        st.success("No recovery plans are waiting for approval.")
        if st.session_state.workflow_states:
            if st.button("View Incident Reports →", type="primary"):
                go_to_page("Incident Reports")
        return

    for inc_id, payload in list(pending.items()):
        with st.container(border=True):
            st.subheader(f"{payload.get('title', inc_id)} (`{inc_id}`)")
            st.write(payload.get("plan_summary", ""))
            st.info("All recovery tools are simulated and non-destructive (`is_simulated=True`).")
            for act in payload.get("proposed_actions", []):
                st.write(
                    f"- **{act['tool_name']}** (Risk: {act['risk_level']}): {act['description']} "
                    f"— *Rationale*: {act['rationale']}"
                )

            c_rev, c_notes = st.columns(2)
            reviewer = c_rev.text_input("Reviewer Name", value="sre-operator", key=f"rev_{inc_id}")
            notes = c_notes.text_input("Notes (optional)", key=f"notes_{inc_id}")
            b1, b2 = st.columns(2)
            if b1.button("Approve & Execute Simulated Recovery", type="primary", key=f"app_{inc_id}", use_container_width=True):
                submit_approval_decision(inc_id, approved=True, reviewer=reviewer, notes=notes)
                st.session_state.selected_incident_id = inc_id
                go_to_page("Incident Reports")
            if b2.button("Reject & Escalate", key=f"rej_{inc_id}", use_container_width=True):
                submit_approval_decision(inc_id, approved=False, reviewer=reviewer, notes=notes)
                st.session_state.selected_incident_id = inc_id
                go_to_page("Incident Reports")


# ---------------------------------------------------------------------------
# 7. Incident Reports
# ---------------------------------------------------------------------------
def render_reports_page() -> None:
    st.header("Incident Reports")
    states: dict[str, AgentOpsState] = st.session_state.workflow_states
    reports = [s.final_report for s in states.values() if s.final_report is not None]

    if not reports:
        st.info("No completed reports yet. Approve a pending workflow in **Human Approval Center**.")
        return

    for rep in reversed(reports):
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.subheader(f"{rep.title} (`{rep.report_id}`)")
            c1.caption(
                f"Incident: `{rep.incident_id}` | Final Status: **{rep.final_status}** | "
                f"Simulated: {rep.is_simulated}"
            )
            c2.download_button(
                label="Download .md",
                data=rep.markdown_report,
                file_name=f"{rep.incident_id}_report.md",
                mime="text/markdown",
                key=f"dl_{rep.report_id}",
                use_container_width=True,
            )
            st.markdown(rep.markdown_report)


def render_sidebar_status() -> None:
    st.sidebar.markdown("---")
    pending_count = len(st.session_state.pending_interrupts)
    st.sidebar.metric("Pending Approvals", pending_count)
    if pending_count > 0 and st.session_state.active_page != "Human Approval Center":
        if st.sidebar.button("Review Pending Approval →", type="primary", use_container_width=True):
            go_to_page("Human Approval Center")
    llm_status = "Gemini API Active" if is_gemini_configured() else "Deterministic Fallback Mode"
    st.sidebar.caption(f"LLM Mode: **{llm_status}**")

"""AgentOps – Autonomous AI IT Incident Management System (Streamlit Entry Point)."""

from __future__ import annotations

import streamlit as st

from agentops.ui.pages import (
    render_approval_page,
    render_incidents_page,
    render_knowledge_page,
    render_monitoring_page,
    render_overview_page,
    render_reports_page,
    render_sidebar_status,
    render_workflow_page,
)
from agentops.ui.session import init_session_state

PAGES = {
    "Overview Dashboard": render_overview_page,
    "Incident Management": render_incidents_page,
    "Agent Workflow": render_workflow_page,
    "Human Approval Center": render_approval_page,
    "Incident Reports": render_reports_page,
    "Server Monitoring": render_monitoring_page,
    "Knowledge Base": render_knowledge_page,
}


def main() -> None:
    st.set_page_config(
        page_title="AgentOps — Autonomous IT Incident Management",
        page_icon="🛡️",
        layout="wide",
    )
    init_session_state()

    st.sidebar.title("🛡️ AgentOps")
    st.sidebar.caption("Autonomous IT Incident Management")

    page_names = list(PAGES.keys())
    current_idx = (
        page_names.index(st.session_state.active_page)
        if st.session_state.active_page in page_names
        else 0
    )
    selected = st.sidebar.radio("Navigation", options=page_names, index=current_idx)
    if selected != st.session_state.active_page:
        st.session_state.active_page = selected
    render_sidebar_status()

    PAGES[st.session_state.active_page]()


if __name__ == "__main__":
    main()

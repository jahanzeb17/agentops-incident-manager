"""End-to-end Streamlit AppTest suite for Module 8: Dashboard & Complete Integration."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_boots_and_navigates_all_seven_pages() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    pages = [
        "Overview Dashboard",
        "Server Monitoring",
        "Incident Management",
        "Agent Workflow",
        "Knowledge Base",
        "Human Approval Center",
        "Incident Reports",
    ]
    for page in pages:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, f"Exception on page '{page}': {at.exception}"


def test_app_end_to_end_sample_launch_approval_and_report() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=20)
    at.run()
    assert not at.exception

    # Launch sample incident from Overview Dashboard
    launch_btns = [b for b in at.button if "Launch Sample" in b.label]
    assert len(launch_btns) == 1
    launch_btns[0].click().run()
    assert not at.exception
    assert len(at.session_state.pending_interrupts) == 1

    # Navigate to Human Approval Center and approve
    at.sidebar.radio[0].set_value("Human Approval Center").run()
    assert not at.exception
    approve_btns = [b for b in at.button if "Approve & Execute" in b.label]
    assert len(approve_btns) == 1
    approve_btns[0].click().run()
    assert not at.exception
    assert len(at.session_state.pending_interrupts) == 0

    # Navigate to Incident Reports and verify resolved report exists
    at.sidebar.radio[0].set_value("Incident Reports").run()
    assert not at.exception
    assert any(
        s.final_report is not None and s.is_resolved
        for s in at.session_state.workflow_states.values()
    )

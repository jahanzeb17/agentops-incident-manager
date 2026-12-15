"""Unit and integration tests for Module 5: Knowledge Agent and ChromaDB RAG."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from agentops.agents.knowledge import KnowledgeAgent, _SynthesizedProcedures
from agentops.incidents import IncidentManager
from agentops.knowledge import KnowledgeBaseManager
from agentops.workflow import run_knowledge_for_incident


def _minimal_pdf_bytes(text: str) -> bytes:
    """Generate a minimal valid 1-page PDF containing the given ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    header = b"%PDF-1.4\n"
    offsets = []
    body = bytearray(header)
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_pos = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        body.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    body.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(body)


def test_chromadb_ingests_md_txt_and_pdf() -> None:
    kb = KnowledgeBaseManager(use_gemini_embeddings=False, seed_builtin=True)
    initial_docs = len(kb.list_documents())
    assert initial_docs == 4

    # Ingest TXT
    txt_chunks = kb.ingest_file(
        "redis_cache_guide.txt",
        "1. Flush stale Redis keys.\n2. Verify cache hit ratio recovers above 90%.",
        title="Redis Cache Recovery",
    )
    assert txt_chunks >= 1

    # Ingest PDF
    pdf_bytes = _minimal_pdf_bytes("Restart ingress controller pod to clear 502 gateway errors.")
    pdf_chunks = kb.ingest_file("ingress_502.pdf", pdf_bytes, title="Ingress 502 PDF")
    assert pdf_chunks >= 1
    assert len(kb.list_documents()) == initial_docs + 2

    results = kb.search("502 gateway ingress controller", top_k=3)
    assert any(r.source == "ingress_502.pdf" for r in results)


def test_chromadb_rejects_unsupported_format() -> None:
    kb = KnowledgeBaseManager(use_gemini_embeddings=False, seed_builtin=False)
    with pytest.raises(ValueError, match="Unsupported document format"):
        kb.ingest_file("script.py", "print('hello')")


def test_knowledge_agent_rag_retrieval_and_mocked_llm() -> None:
    kb = KnowledgeBaseManager(use_gemini_embeddings=False, seed_builtin=True)
    manager = IncidentManager()
    inc = manager.create_from_sample("http_500_latency").incident_input

    agent = KnowledgeAgent(kb=kb, allow_env_llm=False)
    res = agent.run(inc)

    assert res.analysis_mode == "rag_retrieval_only"
    assert len(res.retrieved_documents) >= 1
    assert "runbook_http_500_db_pool.md" in res.document_sources
    assert len(res.recommended_procedures) >= 1

    # Test with mocked Gemini synthesis LLM
    mock_structured = MagicMock()
    mock_structured.invoke.return_value = _SynthesizedProcedures(
        recommended_procedures=["Recycle DB connection pool [Source: runbook_http_500_db_pool.md]"],
        knowledge_summary="Synthesized recovery steps from runbook_http_500_db_pool.md.",
    )
    mock_llm = MagicMock()
    mock_llm.with_structured_output.return_value = mock_structured

    llm_agent = KnowledgeAgent(kb=kb, llm=mock_llm)
    llm_res = llm_agent.run(inc)
    assert llm_res.analysis_mode == "gemini_llm"
    assert "runbook_http_500_db_pool.md" in llm_res.document_sources


def test_langgraph_triage_investigation_knowledge_workflow() -> None:
    manager = IncidentManager()
    record = manager.create_from_sample("disk_space_exhaustion")

    final_state = run_knowledge_for_incident(
        incident=record.incident_input,
        incident_manager=manager,
    )

    assert final_state.current_stage == "knowledge_retrieved"
    assert final_state.knowledge is not None
    assert len(final_state.knowledge.retrieved_documents) >= 1
    assert "runbook_disk_capacity.md" in final_state.knowledge.document_sources
    assert len(final_state.execution_history) == 3
    assert [step.agent_name for step in final_state.execution_history] == [
        "Triage Agent",
        "Investigation Agent",
        "Knowledge Agent",
    ]

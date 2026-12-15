"""Agent 3: Knowledge Agent — retrieves troubleshooting runbooks via ChromaDB RAG."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from agentops.agents.llm import get_gemini_llm
from agentops.config import get_logger
from agentops.knowledge.store import KnowledgeBaseManager, get_default_knowledge_base
from agentops.schemas.incident import IncidentInput
from agentops.schemas.state import (
    AgentOpsState,
    InvestigationResult,
    KnowledgeResult,
    RetrievedDocument,
    TriageResult,
    WorkflowStepLog,
)

logger = get_logger(__name__)

_KNOWLEDGE_SYSTEM_PROMPT = """You are Agent 3 (Knowledge Agent) in an autonomous IT Incident Management System (AgentOps).
You are given retrieved troubleshooting documentation chunks from the Knowledge Base along with the incident details.
Synthesize concise, actionable, evidence-based recovery procedures grounded ONLY in the retrieved documents.
Cite the exact document sources provided."""


class _SynthesizedProcedures(BaseModel):
    recommended_procedures: List[str] = Field(
        description="Actionable troubleshooting steps grounded in the retrieved documents."
    )
    knowledge_summary: str = Field(
        description="Brief summary of the relevant guidance and cited sources."
    )


def _build_rag_query(
    incident: IncidentInput,
    triage: Optional[TriageResult],
    investigation: Optional[InvestigationResult],
) -> str:
    parts = [incident.title]
    if triage is not None:
        parts.append(triage.category)
    if investigation is not None:
        parts.extend(investigation.abnormal_patterns[:3])
        parts.extend(investigation.root_cause_candidates[:2])
    return " | ".join(p for p in parts if p)


def _extract_steps_from_excerpts(docs: List[RetrievedDocument]) -> List[str]:
    """Extract numbered or bulleted procedure lines from retrieved runbook chunks."""
    steps: List[str] = []
    seen = set()
    step_re = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+(.+)$")
    for doc in docs:
        for line in doc.excerpt.splitlines():
            m = step_re.match(line)
            if m:
                step_text = m.group(1).strip()
                if step_text not in seen:
                    seen.add(step_text)
                    steps.append(f"{step_text} [Source: {doc.source}]")
    if not steps and docs:
        steps.append(f"Review troubleshooting document '{docs[0].title}' ({docs[0].source}).")
    return steps[:6]


class KnowledgeAgent:
    """Retrieves relevant troubleshooting procedures from ChromaDB and synthesizes guidance."""

    def __init__(
        self,
        kb: Optional[KnowledgeBaseManager] = None,
        llm: Optional[Any] = None,
        allow_env_llm: bool = True,
    ) -> None:
        self.kb = kb or get_default_knowledge_base()
        if llm is not None:
            self.llm = llm
        elif allow_env_llm:
            self.llm = get_gemini_llm(temperature=0.1)
        else:
            self.llm = None

    def run(
        self,
        incident: IncidentInput,
        triage: Optional[TriageResult] = None,
        investigation: Optional[InvestigationResult] = None,
        top_k: int = 3,
    ) -> KnowledgeResult:
        """Query ChromaDB and return evidence-based recommendations with sources."""
        query = _build_rag_query(incident, triage, investigation)
        retrieved = self.kb.search(query=query, top_k=top_k)
        sources = list(dict.fromkeys(doc.source for doc in retrieved))

        if self.llm is not None and retrieved:
            try:
                context_block = "\n\n".join(
                    f"[{doc.source} | {doc.title} | score={doc.relevance_score}]\n{doc.excerpt}"
                    for doc in retrieved
                )
                structured_llm = self.llm.with_structured_output(_SynthesizedProcedures)
                messages = [
                    SystemMessage(content=_KNOWLEDGE_SYSTEM_PROMPT),
                    HumanMessage(
                        content=(
                            f"Incident: {incident.title}\n"
                            f"Query: {query}\n\n"
                            f"Retrieved Runbooks:\n{context_block}"
                        )
                    ),
                ]
                synthesized = structured_llm.invoke(messages)
                if isinstance(synthesized, _SynthesizedProcedures):
                    return KnowledgeResult(
                        query_used=query,
                        retrieved_documents=retrieved,
                        recommended_procedures=synthesized.recommended_procedures,
                        document_sources=sources,
                        knowledge_summary=synthesized.knowledge_summary,
                        analysis_mode="gemini_llm",
                    )
            except Exception as exc:
                logger.warning("Gemini RAG synthesis failed (%s); returning retrieved procedures.", exc)

        procedures = _extract_steps_from_excerpts(retrieved)
        summary = (
            f"Retrieved {len(retrieved)} document chunk(s) from {len(sources)} source(s): {', '.join(sources)}."
            if retrieved
            else "No matching troubleshooting documents found in the Knowledge Base."
        )
        return KnowledgeResult(
            query_used=query,
            retrieved_documents=retrieved,
            recommended_procedures=procedures,
            document_sources=sources,
            knowledge_summary=summary,
            analysis_mode="rag_retrieval_only",
        )


def knowledge_node(state: AgentOpsState) -> Dict[str, Any]:
    """LangGraph node for Agent 3: Knowledge Agent."""
    agent = KnowledgeAgent()
    result = agent.run(
        incident=state.incident,
        triage=state.triage,
        investigation=state.investigation,
    )
    logger.info(
        "Knowledge retrieval completed for %s -> docs=%d sources=%s mode=%s",
        state.incident.incident_id,
        len(result.retrieved_documents),
        result.document_sources,
        result.analysis_mode,
    )
    step = WorkflowStepLog(
        step_name="knowledge",
        agent_name="Knowledge Agent",
        status="completed",
        summary=result.knowledge_summary,
        analysis_mode=result.analysis_mode,
        details=result.model_dump(),
    )
    return {
        "knowledge": result,
        "current_stage": "knowledge_retrieved",
        "execution_history": [step],
    }

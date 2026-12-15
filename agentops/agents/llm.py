"""Gemini LLM factory for AgentOps agents using langchain-google-genai."""

from __future__ import annotations

from typing import Optional

from agentops.config import get_logger, get_secret

from dotenv import load_dotenv

load_dotenv()

logger = get_logger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def get_gemini_llm(
    model: str = DEFAULT_GEMINI_MODEL,
    temperature: float = 0.1,
):
    """Return a ChatGoogleGenerativeAI instance if GEMINI_API_KEY is configured, else None."""
    api_key = get_secret("GEMINI_API_KEY")
    if not api_key:
        logger.info("GEMINI_API_KEY not configured; agents will use deterministic fallback.")
        return None

    try:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            temperature=temperature,
        )
    except Exception as exc:
        logger.warning("Failed to initialize ChatGoogleGenerativeAI: %s", exc)
        return None

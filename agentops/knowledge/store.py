"""Deployment-compatible in-memory ChromaDB vector store for PDF, TXT, and Markdown docs."""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import threading
from typing import Dict, List, Optional, Union
from uuid import uuid4

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from agentops.config import get_logger, get_secret
from agentops.knowledge.runbooks import BUILTIN_RUNBOOKS
from agentops.schemas.state import RetrievedDocument

logger = get_logger(__name__)

ALLOWED_DOC_EXTENSIONS = {".pdf", ".txt", ".md"}
_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CHROMA_CLIENT_LOCK = threading.Lock()


class HashEmbeddingFunction(EmbeddingFunction[Documents]):
    """Lightweight deterministic 256-dim token-hash embedding for offline/Streamlit Cloud safety."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def __call__(self, input: Documents) -> Embeddings:
        return [self._embed_one(doc) for doc in input]


class GeminiChromaEmbeddingFunction(EmbeddingFunction[Documents]):
    """ChromaDB EmbeddingFunction backed by GoogleGenerativeAIEmbeddings with safe fallback."""

    def __init__(self, api_key: str, model: str = "models/gemini-embedding-001") -> None:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        self._embedder = GoogleGenerativeAIEmbeddings(
            model=model,
            google_api_key=api_key,
        )

    def __call__(self, input: Documents) -> Embeddings:
        return self._embedder.embed_documents(list(input))


class KnowledgeBaseManager:
    """In-memory ChromaDB manager supporting PDF, TXT, and Markdown troubleshooting docs."""

    def __init__(
        self,
        collection_name: Optional[str] = None,
        use_gemini_embeddings: bool = True,
        seed_builtin: bool = True,
    ) -> None:
        self._collection_name = collection_name or f"agentops_kb_{uuid4().hex[:8]}"
        self._embedding_fn: EmbeddingFunction[Documents] = self._select_embedding_fn(
            use_gemini_embeddings=use_gemini_embeddings
        )
        with _CHROMA_CLIENT_LOCK:
            try:
                self._client = chromadb.EphemeralClient()
            except (KeyError, AttributeError, ValueError):
                from chromadb.api.shared_system_client import SharedSystemClient

                SharedSystemClient.clear_system_cache()
                self._client = chromadb.EphemeralClient()
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                embedding_function=self._embedding_fn,
                metadata={"hnsw:space": "cosine"},
            )
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=600,
            chunk_overlap=80,
            separators=["\n## ", "\n# ", "\n\n", "\n", " "],
        )
        self._doc_registry: Dict[str, Dict[str, str]] = {}

        if seed_builtin:
            for filename, (title, content) in BUILTIN_RUNBOOKS.items():
                self.ingest_file(filename=filename, content=content, title=title)

    @staticmethod
    def _select_embedding_fn(use_gemini_embeddings: bool) -> EmbeddingFunction[Documents]:
        if use_gemini_embeddings:
            api_key = get_secret("GEMINI_API_KEY")
            if api_key and api_key.strip() != "your-gemini-api-key-here":
                for model_name in ("models/gemini-embedding-001", "models/text-embedding-004"):
                    try:
                        fn = GeminiChromaEmbeddingFunction(api_key=api_key, model=model_name)
                        # Verify embedding endpoint works before binding to ChromaDB collection
                        fn(["healthcheck"])
                        logger.info("Using Gemini embeddings model: %s", model_name)
                        return fn
                    except Exception as exc:
                        logger.warning(
                            "Gemini embeddings (%s) unavailable (%s); trying fallback.",
                            model_name,
                            exc,
                        )
        return HashEmbeddingFunction()

    @staticmethod
    def extract_text(filename: str, content: Union[str, bytes]) -> tuple[str, str]:
        """Validate extension (.pdf, .txt, .md) and extract plain text + doc_type."""
        _, ext = os.path.splitext(filename.lower())
        if ext not in ALLOWED_DOC_EXTENSIONS:
            raise ValueError(
                f"Unsupported document format '{ext or '(none)'}'. Allowed: {sorted(ALLOWED_DOC_EXTENSIONS)}."
            )
        doc_type = ext.lstrip(".")

        if ext == ".pdf":
            raw_bytes = content if isinstance(content, bytes) else content.encode("utf-8")
            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n\n".join(p.strip() for p in pages if p.strip())
        else:
            text = content.decode("utf-8", errors="replace") if isinstance(content, bytes) else content

        if not text.strip():
            raise ValueError(f"Document '{filename}' contains no extractable text.")
        return text, doc_type

    def ingest_file(
        self,
        filename: str,
        content: Union[str, bytes],
        title: Optional[str] = None,
    ) -> int:
        """Chunk and index a PDF, TXT, or Markdown document into ChromaDB."""
        text, doc_type = self.extract_text(filename=filename, content=content)
        doc_title = title or filename
        chunks = self._splitter.split_text(text)
        if not chunks:
            return 0

        ids = [f"{filename}::chunk_{i}_{uuid4().hex[:6]}" for i in range(len(chunks))]
        metadatas = [
            {
                "source": filename,
                "title": doc_title,
                "doc_type": doc_type,
                "chunk_index": i,
            }
            for i in range(len(chunks))
        ]
        self._collection.add(documents=chunks, metadatas=metadatas, ids=ids)
        self._doc_registry[filename] = {
            "source": filename,
            "title": doc_title,
            "doc_type": doc_type,
            "chunks": str(len(chunks)),
        }
        logger.info("Indexed '%s' (%s) into ChromaDB: %d chunk(s)", filename, doc_type, len(chunks))
        return len(chunks)

    def search(self, query: str, top_k: int = 3) -> List[RetrievedDocument]:
        """Query ChromaDB and return ranked RetrievedDocument items."""
        total_chunks = self._collection.count()
        if total_chunks == 0 or not query.strip():
            return []

        n_results = min(top_k, total_chunks)
        results = self._collection.query(query_texts=[query], n_results=n_results)

        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        retrieved: List[RetrievedDocument] = []
        for doc_text, meta, dist in zip(docs, metas, distances):
            # Cosine distance in ChromaDB is in [0, 2]; convert to [0, 1] similarity
            score = round(max(0.0, min(1.0, 1.0 - float(dist) / 2.0)), 3)
            retrieved.append(
                RetrievedDocument(
                    source=str(meta.get("source", "unknown")),
                    title=str(meta.get("title", "Untitled")),
                    doc_type=str(meta.get("doc_type", "txt")),
                    excerpt=doc_text.strip(),
                    relevance_score=score,
                )
            )
        return retrieved

    def list_documents(self) -> List[Dict[str, str]]:
        """Return metadata for all indexed documents."""
        return list(self._doc_registry.values())

    def chunk_count(self) -> int:
        return self._collection.count()


_DEFAULT_KB: Optional[KnowledgeBaseManager] = None


def get_default_knowledge_base() -> KnowledgeBaseManager:
    """Return a shared in-memory KnowledgeBaseManager seeded with built-in runbooks."""
    global _DEFAULT_KB
    if _DEFAULT_KB is None:
        _DEFAULT_KB = KnowledgeBaseManager(use_gemini_embeddings=True, seed_builtin=True)
    return _DEFAULT_KB

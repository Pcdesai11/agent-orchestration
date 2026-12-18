from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db.models import MemoryRecord, utcnow
from app.db.session import session_scope
from app.memory.embeddings import build_embedder

_store: "MemoryStore | None" = None


class MemoryStore:
    def __init__(self) -> None:
        self._embedder = build_embedder()
        self._collection = self._open_collection()

    def _open_collection(self):
        import chromadb

        settings = get_settings()
        if settings.chroma_mode == "http":
            client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        else:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=settings.chroma_path)
        return client.get_or_create_collection(
            name="agent_memory",
            metadata={"hnsw:space": "cosine"},
        )

    def remember(
        self,
        content: str,
        kind: str = "fact",
        source_task_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        record_id = str(uuid.uuid4())
        payload = extra or {}
        with session_scope() as session:
            session.add(
                MemoryRecord(
                    id=record_id,
                    kind=kind,
                    content=content,
                    source_task_id=source_task_id,
                    extra=payload,
                    created_at=utcnow(),
                )
            )
        embedding = self._embedder([content])[0]
        self._collection.upsert(
            ids=[record_id],
            documents=[content],
            embeddings=[embedding],
            metadatas=[{"kind": kind, "source_task_id": source_task_id or ""}],
        )
        return {"id": record_id, "kind": kind, "content": content}

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if self._collection.count() == 0:
            return []
        embedding = self._embedder([query])[0]
        result = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(limit, self._collection.count()),
        )
        hits: list[dict[str, Any]] = []
        seen: set[str] = set()
        ids = result.get("ids", [[]])[0]
        documents = result.get("documents", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]
        for index, record_id in enumerate(ids):
            content = documents[index]
            key = " ".join(content.lower().split())[:180]
            if key in seen:
                continue
            seen.add(key)
            hits.append(
                {
                    "id": record_id,
                    "content": content,
                    "kind": (metadatas[index] or {}).get("kind", "fact"),
                    "source_task_id": (metadatas[index] or {}).get("source_task_id") or None,
                    "distance": distances[index] if index < len(distances) else None,
                }
            )
        return hits

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with session_scope() as session:
            rows = session.scalars(
                select(MemoryRecord).order_by(MemoryRecord.created_at.desc()).limit(limit)
            ).all()
            return [
                {
                    "id": row.id,
                    "kind": row.kind,
                    "content": row.content,
                    "source_task_id": row.source_task_id,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def ping(self) -> bool:
        self._collection.count()
        return True


def get_memory_store() -> MemoryStore:
    global _store
    if _store is None:
        _store = MemoryStore()
    return _store


def reset_memory_store() -> None:
    global _store
    _store = None

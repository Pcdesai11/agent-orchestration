from __future__ import annotations

import json
import math
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db.models import MemoryRecord, utcnow
from app.db.session import session_scope
from app.memory.embeddings import build_embedder

_store: "MemoryStore | None" = None


class LocalCollection:
    """File-backed vectors for hosts that cannot install ChromaDB."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._rows: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            self._rows = json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._rows), encoding="utf-8")

    def count(self) -> int:
        return len(self._rows)

    def export_rows(self) -> dict[str, dict[str, Any]]:
        return self._rows

    def replace_rows(self, rows: dict[str, dict[str, Any]]) -> None:
        self._rows = rows
        self._save()

    def upsert(
        self,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        for index, record_id in enumerate(ids):
            self._rows[record_id] = {
                "document": documents[index],
                "embedding": embeddings[index],
                "metadata": metadatas[index],
            }
        self._save()

    def query(self, query_embeddings: list[list[float]], n_results: int) -> dict[str, list]:
        query = query_embeddings[0]
        scored: list[tuple[float, str, dict[str, Any]]] = []
        for record_id, row in self._rows.items():
            scored.append((_cosine_distance(query, row["embedding"]), record_id, row))
        scored.sort(key=lambda item: item[0])
        top = scored[:n_results]
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2]["document"] for item in top]],
            "metadatas": [[item[2]["metadata"] for item in top]],
            "distances": [[item[0] for item in top]],
        }


def _cosine_distance(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left)) or 1.0
    right_norm = math.sqrt(sum(value * value for value in right)) or 1.0
    return 1.0 - (dot / (left_norm * right_norm))


class MemoryStore:
    def __init__(self) -> None:
        self._embedder = build_embedder()
        self._collection = self._open_collection()

    def _open_collection(self):
        settings = get_settings()
        if settings.chroma_mode == "local":
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            return LocalCollection(Path(settings.chroma_path) / "vectors.json")

        import chromadb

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

    def export_vectors(self) -> dict[str, Any]:
        if isinstance(self._collection, LocalCollection):
            return self._collection.export_rows()
        return {}

    def import_vectors(self, rows: dict[str, Any]) -> None:
        if isinstance(self._collection, LocalCollection):
            self._collection.replace_rows(rows or {})


def get_memory_store() -> MemoryStore:
    global _store
    if _store is None:
        _store = MemoryStore()
    return _store


def reset_memory_store() -> None:
    global _store
    _store = None

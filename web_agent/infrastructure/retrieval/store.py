"""Transactional SQLite storage and hybrid local retrieval."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from array import array
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .chunking import Chunk
from .embeddings import Embedder
from ...domain import NotFoundError


SCHEMA_VERSION = 1


def _pack(vector: list[float]) -> bytes:
    return array("f", vector).tobytes()


def _unpack(blob: bytes, dimension: int) -> array:
    vector = array("f")
    vector.frombytes(blob)
    if len(vector) != dimension:
        raise ValueError("stored vector dimension is corrupt")
    return vector


def _lexical_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]{2,}|[\u3400-\u9fff]{2,}", query)
    return " OR ".join('"' + token.replace('"', "") + '"' for token in tokens[:12])


class SQLiteVectorStore:
    def __init__(self, path: Path, embedder: Embedder):
        self.path = Path(path)
        self.embedder = embedder
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=15000")
        try:
            self._initialize()
        except Exception:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.db.close()

    def _initialize(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in {0, SCHEMA_VERSION}:
            raise ValueError(f"unsupported RAG schema version: {version}")
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS configuration (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    source_id TEXT PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL,
                    sha256 TEXT NOT NULL, metadata_json TEXT NOT NULL, indexed_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES documents(source_id),
                    ordinal INTEGER NOT NULL, heading TEXT NOT NULL,
                    line_start INTEGER NOT NULL, line_end INTEGER NOT NULL,
                    text TEXT NOT NULL, vector BLOB NOT NULL,
                    UNIQUE(source_id, ordinal)
                );
                CREATE INDEX IF NOT EXISTS chunks_source ON chunks(source_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(
                    chunk_id UNINDEXED, text, tokenize='unicode61'
                );
            """)
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            spec = json.dumps({"model_id": self.embedder.model_id,
                               "dimension": self.embedder.dimension}, sort_keys=True)
            row = self.db.execute("SELECT value FROM configuration WHERE key='embedding_spec'").fetchone()
            if row and row[0] != spec:
                # Re-encode existing exact chunks: originals, provenance, FTS and IDs
                # remain untouched. Readers see either the old or the new index.
                self.db.execute("BEGIN IMMEDIATE")
                # Recheck after obtaining the writer lock (another startup may have rebuilt).
                current = self.db.execute("SELECT value FROM configuration WHERE key='embedding_spec'").fetchone()
                if current[0] != spec:
                    cursor = self.db.execute("SELECT chunk_id,heading,text FROM chunks ORDER BY chunk_id")
                    while batch := cursor.fetchmany(16):
                        vectors = self.embedder.encode([item['heading']+'\n'+item['text'] for item in batch])
                        self._validate_vectors(vectors, len(batch))
                        self.db.executemany("UPDATE chunks SET vector=? WHERE chunk_id=?",
                                            [(_pack(vector), item['chunk_id']) for item,vector in zip(batch,vectors)])
                    self.db.execute("UPDATE configuration SET value=? WHERE key='embedding_spec'", (spec,))
            self.db.execute("INSERT OR IGNORE INTO configuration(key,value) VALUES('embedding_spec',?)", (spec,))

    def _check_embedding_spec(self):
        expected=json.dumps({'model_id':self.embedder.model_id,'dimension':self.embedder.dimension},sort_keys=True)
        row=self.db.execute("SELECT value FROM configuration WHERE key='embedding_spec'").fetchone()
        if not row or row[0]!=expected:
            raise ValueError('embedding index changed concurrently; restart the application')

    def _validate_vectors(self, vectors, count):
        if (len(vectors) != count or any(len(v) != self.embedder.dimension or
                any(not math.isfinite(value) for value in v) for v in vectors)):
            raise ValueError("embedding backend returned invalid vectors")

    def upsert(self, *, source_id: str, path: str, title: str, sha256: str,
               metadata: dict[str, Any], chunks: list[Chunk]) -> dict[str, Any]:
        if not chunks:
            raise ValueError("cannot index an empty document")
        metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        existing = self.db.execute("SELECT sha256,metadata_json,path,title FROM documents WHERE source_id=?",
                                   (source_id,)).fetchone()
        if (existing and existing[0] == sha256 and existing[1] == metadata_json
                and existing[2] == path and existing[3] == title):
            stored = self.db.execute(
                "SELECT heading,line_start,line_end,text FROM chunks WHERE source_id=? ORDER BY ordinal",
                (source_id,)).fetchall()
            if len(stored) == len(chunks) and all(
                    (row[0], row[1], row[2], row[3]) ==
                    (chunk.heading, chunk.line_start, chunk.line_end, chunk.text)
                    for row, chunk in zip(stored, chunks)):
                return {"status": "unchanged", "source_id": source_id,
                        "chunk_count": len(chunks)}
        vectors = self.embedder.encode([item.heading + "\n" + item.text for item in chunks])
        self._validate_vectors(vectors, len(chunks))
        now = datetime.now(timezone.utc).isoformat()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_embedding_spec()
            self.db.execute("DELETE FROM chunk_fts WHERE chunk_id IN "
                            "(SELECT chunk_id FROM chunks WHERE source_id=?)", (source_id,))
            self.db.execute("DELETE FROM chunks WHERE source_id=?", (source_id,))
            self.db.execute("DELETE FROM documents WHERE source_id=?", (source_id,))
            self.db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)",
                            (source_id, path, title, sha256, metadata_json, now))
            for chunk, vector in zip(chunks, vectors):
                chunk_id = hashlib.sha256(
                    f"{source_id}:{chunk.ordinal}:{chunk.text}".encode("utf-8")).hexdigest()[:24]
                self.db.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                                (chunk_id, source_id, chunk.ordinal, chunk.heading,
                                 chunk.line_start, chunk.line_end, chunk.text, _pack(vector)))
                self.db.execute("INSERT INTO chunk_fts(chunk_id,text) VALUES(?,?)",
                                (chunk_id, chunk.heading + "\n" + chunk.text))
        return {"status": "indexed", "source_id": source_id, "chunk_count": len(chunks)}

    def search(self, query: str, *, limit: int = 4, source_id: str | None = None,
               source_ids: list[str] | None = None) -> list[dict[str, Any]]:
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN")
            self._check_embedding_spec()
            return self._search(query, limit=limit, source_id=source_id, source_ids=source_ids)

    def _search(self, query: str, *, limit: int, source_id, source_ids):
        if not query.strip() or len(query) > 1000 or not 1 <= limit <= 20:
            raise ValueError("query must be 1–1000 characters; limit 1–20")
        vector = self.embedder.encode_query(query)
        if len(vector) != self.embedder.dimension or any(not math.isfinite(value) for value in vector):
            raise ValueError("query embedding dimension changed")
        sql = ("SELECT c.*, d.path, d.title, d.sha256, d.metadata_json FROM chunks c "
               "JOIN documents d ON c.source_id=d.source_id")
        params: tuple[Any, ...] = ()
        allowed = [source_id] if source_id else source_ids
        if allowed is not None:
            if not allowed:
                return []
            sql += " WHERE c.source_id IN (" + ','.join('?' for _ in allowed) + ")"
            params = tuple(allowed)
        rows = self.db.execute(sql, params).fetchall()
        if not rows:
            return []
        semantic = []
        cosine_by_id: dict[str, float] = {}
        for row in rows:
            stored = _unpack(row["vector"], self.embedder.dimension)
            score = math.fsum(a * b for a, b in zip(vector, stored))
            semantic.append((score, row["chunk_id"]))
            cosine_by_id[row["chunk_id"]] = score
        semantic.sort(reverse=True)
        vector_ranks = {chunk_id: rank for rank, (score, chunk_id) in
                        enumerate(semantic[:max(20, limit * 5)], 1) if score >= 0.05}
        lexical_ranks: dict[str, int] = {}
        fts_query = _lexical_query(query)
        if fts_query:
            fts_sql = ("SELECT f.chunk_id FROM chunk_fts f JOIN chunks c ON c.chunk_id=f.chunk_id "
                       "WHERE chunk_fts MATCH ?")
            fts_params: tuple[Any, ...] = (fts_query,)
            if allowed is not None:
                fts_sql += " AND c.source_id IN (" + ','.join('?' for _ in allowed) + ")"
                fts_params += tuple(allowed)
            fts_sql += " ORDER BY bm25(chunk_fts) LIMIT 100"
            lexical_ranks = {item[0]: rank for rank, item in
                             enumerate(self.db.execute(fts_sql, fts_params).fetchall(), 1)}
        by_id = {row["chunk_id"]: row for row in rows}
        scores = {chunk_id: 1 / (60 + rank) for chunk_id, rank in vector_ranks.items()}
        for chunk_id, rank in lexical_ranks.items():
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (60 + rank)
        selected = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))[:limit]
        return [{"chunk_id": chunk_id, "source_id": by_id[chunk_id]["source_id"],
                 "title": by_id[chunk_id]["title"], "path": by_id[chunk_id]["path"],
                 "source_sha256": by_id[chunk_id]["sha256"],
                 "metadata": json.loads(by_id[chunk_id]["metadata_json"]),
                 "heading": by_id[chunk_id]["heading"],
                 "line_start": by_id[chunk_id]["line_start"],
                 "line_end": by_id[chunk_id]["line_end"],
                 "text": by_id[chunk_id]["text"],
                 "score": round(scores[chunk_id], 6),
                 "cosine": round(cosine_by_id[chunk_id], 6),
                 "vector_rank": vector_ranks.get(chunk_id),
                 "lexical_rank": lexical_ranks.get(chunk_id)} for chunk_id in selected]

    def stats(self) -> dict[str, Any]:
        return {"documents": self.db.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                "chunks": self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
                "embedding": {"model_id": self.embedder.model_id,
                              "dimension": self.embedder.dimension},
                "db_path": str(self.path)}

    def document(self, source_id: str) -> dict[str, Any]:
        row = self.db.execute("SELECT * FROM documents WHERE source_id=?", (source_id,)).fetchone()
        if row is None:
            raise NotFoundError("documentNotFound")
        return {"id": row["source_id"], "name": row["title"], "sha256": row["sha256"],
                "metadata": json.loads(row["metadata_json"])}

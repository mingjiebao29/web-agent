"""General document import and retrieval, extracted from agent_core and local_rag."""

import base64
import hashlib
import io
from pathlib import Path
import re
import threading
from ..domain import UserError
from .file_io import atomic_write

from .retrieval.chunking import chunk_text
from .retrieval.embeddings import HashingEmbedder
from .retrieval.store import SQLiteVectorStore


MAX_DOCUMENT_BYTES = 20 * 1024 * 1024


def extract_text(name: str, data: bytes) -> str:
    if not data or len(data) > MAX_DOCUMENT_BYTES:
        raise UserError("invalidDocumentSize")
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            pages = [page.extract_text() or "" for page in reader.pages]
        except Exception as exc:
            raise UserError("invalidPDF") from exc
        if not any(page.strip() for page in pages):
            raise UserError("pdfNeedsOCR")
        return "\n\n".join(f"# PDF page {index}\n{body.strip()}" for index, body in enumerate(pages, 1))
    if suffix not in {".md", ".txt"}:
        raise UserError("unsupportedDocument")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(encoding)
            if not text.strip():
                raise UserError("emptyDocument")
            return text
        except UnicodeDecodeError:
            continue
    raise UserError("unsupportedEncoding")


class DocumentLibrary:
    def __init__(self, root: Path, embedder=None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "index.sqlite3"
        self.embedder = embedder or HashingEmbedder()
        self._lock = threading.RLock()
        with self._store():
            pass

    def _store(self):
        # Every operation owns its connection, so HTTP threads never share it.
        return SQLiteVectorStore(self.db_path, self.embedder)

    @staticmethod
    def _validate(source_id: str):
        if not re.fullmatch(r"doc_[0-9a-f]{64}", source_id):
            raise UserError("invalidDocumentId")

    def ingest(self, name: str, data: bytes) -> dict:
        name = Path(name.replace("\\", "/")).name[:160]
        if not data or len(data)>MAX_DOCUMENT_BYTES:raise UserError('invalidDocumentSize')
        if Path(name).suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:
            from .media import MediaStore
            sha=hashlib.sha256(data).hexdigest()
            identity='doc_'+hashlib.sha256(Path(name).suffix.lower().encode()+data).hexdigest()
            with self._lock:return MediaStore(self.root).ingest(identity,name,data,sha)
        text = extract_text(name, data)
        chunks = chunk_text(text)
        if not chunks:
            raise UserError("emptyDocument")
        sha256 = hashlib.sha256(data).hexdigest()
        source_id = "doc_" + hashlib.sha256(Path(name).suffix.lower().encode() + data).hexdigest()
        normalized = self.root / f"{source_id}.txt"
        original = self.root / f"{source_id}.original"
        with self._lock, self._store() as store:
            try:
                return store.document(source_id)
            except FileNotFoundError:
                pass
            atomic_write(original, data)
            atomic_write(normalized, text.encode("utf-8"))
            store.upsert(source_id=source_id, path=str(normalized), title=name,
                         sha256=sha256, metadata={"format": Path(name).suffix.lower(),
                         "chars": len(text), "chunks": len(chunks)}, chunks=chunks)
            return store.document(source_id)

    def get(self, source_id: str) -> dict:
        self._validate(source_id)
        if (self.root/(source_id+'.image.json')).exists():
            from .media import MediaStore
            return MediaStore(self.root).get(source_id)
        with self._store() as store:
            return store.document(source_id)

    def read(self, source_id: str) -> dict:
        document = self.get(source_id)
        if document['metadata'].get('kind')=='image':
            from .media import MediaStore
            part,_=MediaStore(self.root).content(source_id)
            return {**document,'image_url':part['image_url']['url']}
        return {**document, "text": (self.root / f"{source_id}.txt").read_text(encoding="utf-8")}

    def search(self, query: str, source_ids: list[str], limit: int = 4) -> list[dict]:
        for source_id in source_ids:
            self._validate(source_id)
        with self._store() as store:
            # Rank the allowed corpus together; per-document RRF ranks are not
            # comparable (every document's best chunk would receive rank 1).
            hits = store.search(query[:1000], source_ids=source_ids, limit=limit)
        return [{"label": f"S{index}", "document_id": row["source_id"],
                 "name": row["title"], "heading": row["heading"],
                 "line_start": row["line_start"], "line_end": row["line_end"],
                 "sha256": row["source_sha256"], "text": row["text"], "score": row["score"]}
                for index, row in enumerate(hits[:limit], 1)]

    def image_content(self, source_id: str) -> dict:
        """Return a bounded image content block without exposing storage paths."""
        document = self.get(source_id)
        if document.get('metadata', {}).get('kind') != 'image':
            raise UserError('invalidImage')
        from .media import MediaStore
        part, _ = MediaStore(self.root).content(source_id)
        return part

    def export(self, source_id: str) -> dict:
        document = self.get(source_id)
        data = (self.root / f"{source_id}.original").read_bytes()
        return {"id": source_id, "name": document["name"],
                "content_base64": base64.b64encode(data).decode("ascii")}

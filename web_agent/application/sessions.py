"""Session lifecycle and portable transcript/document bundles."""

import base64
import binascii
from dataclasses import asdict

from ..domain import DocumentStore, GenerationOptions, Session, SessionStore, UserError


class SessionService:
    def __init__(self, sessions: SessionStore, documents: DocumentStore, skills):
        self.store, self.documents = sessions, documents
        self.skills = skills

    def select_skill(self, session_id: str, skill_id) -> dict:
        self.skills.snapshot().validate(skill_id)
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            session.skill_id = skill_id
            session.skill_mode = "manual"
            self.store.save(session)
        return self.get(session_id)

    def automate_skills(self, session_id: str) -> dict:
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            session.skill_mode, session.skill_id = "auto", ""
            self.store.save(session)
        return self.get(session_id)

    def select_model(self, session_id: str, model: str) -> dict:
        # The API validates availability before storing the concrete ID.
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            session.options = {**session.options, "model": model}
            self.store.save(session)
        return self.get(session_id)

    def select_search_mode(self, session_id: str, mode: str) -> dict:
        GenerationOptions.parse({'search_mode': mode})
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            session.options = {**session.options, 'search_mode': mode}
            self.store.save(session)
        return self.get(session_id)

    def get(self, session_id: str) -> dict:
        # SQLite returns a committed snapshot. Reads must remain available while
        # generation holds the mutation lock, including after a browser refresh.
        record = self.store.get(session_id)
        if record.skill_id:
            try:self.skills.snapshot().validate(record.skill_id)
            except UserError:
                record.skill_id='';record.skill_mode='auto'
        session = record.to_dict()
        session["documents"] = [self.documents.get(source_id) for source_id in session["document_ids"]]
        session["pending_documents"] = [self.documents.get(source_id) for source_id in session["pending_document_ids"]]
        return session

    def rename(self, session_id: str, title: str) -> dict:
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise UserError("invalidTitle")
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            session.title, session.title_custom = " ".join(title.split()), True
            self.store.save(session)
        return self.get(session_id)

    def delete(self, session_id: str):
        with self.store.lock(session_id):
            self.store.delete(session_id)

    def attach(self, session_id: str, name: str, content: bytes, *, draft=False) -> dict:
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            document = self.documents.ingest(name, content)
            all_ids = set(session.document_ids + session.pending_document_ids)
            if document["id"] not in all_ids and len(all_ids) >= 8:
                raise UserError("tooManyDocuments")
            target = session.pending_document_ids if draft else session.document_ids
            if document["id"] not in target:
                target.append(document["id"])
                self.store.save(session)
        return self.get(session_id)

    def remove_draft(self, session_id: str, document_id: str) -> dict:
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            if document_id not in session.pending_document_ids:
                raise UserError("invalidAttachment")
            session.pending_document_ids.remove(document_id)
            self.store.save(session)
        return self.get(session_id)

    def export(self, session_id: str) -> dict:
        with self.store.lock(session_id):
            session = self.store.get(session_id)
            exported=session.to_dict()
            exported.pop("compaction",None)  # Derived cache is rebuilt after import.
            return {"schema_version": 1, "session": exported,
                    "documents": [self.documents.export(source_id) for source_id in
                                  dict.fromkeys(session.document_ids + session.pending_document_ids)]}

    def import_bundle(self, value: dict) -> dict:
        if (not isinstance(value, dict) or value.get("schema_version") != 1
                or not isinstance(value.get("session"), dict)):
            raise UserError("invalidBundle")
        record, attachments = value["session"], value.get("documents", [])
        turns = record.get("turns")
        if not isinstance(turns, list) or len(turns) > 500:
            raise UserError("invalidTurns")
        for turn in turns:
            if (not isinstance(turn, dict) or not isinstance(turn.get("question"), str)
                    or not isinstance(turn.get("answer"), str)
                    or len(turn["question"]) > 12000 or len(turn["answer"]) > 200000
                    or not isinstance(turn.get("reasoning", ""), str)
                    or len(turn.get("reasoning", "")) > 250000
                    or not isinstance(turn.get("materials", {}), dict)
                    or not isinstance(turn.get("warnings", []), list)
                    or any(not isinstance(warning, str) for warning in turn.get("warnings", []))
                    or not isinstance(turn.get("evidence", []), list)
                    or not isinstance(turn.get("steps", []), list)):
                raise UserError("invalidBundle")
        options = asdict(GenerationOptions.parse(record.get("options")))
        skill_id = self.skills.validate(record.get("skill_id", ""))
        skill_mode = record.get("skill_mode", "manual" if skill_id else "auto")
        if skill_mode not in ("auto", "manual") or skill_mode == "auto" and skill_id:
            raise UserError("invalidBundle")
        if not isinstance(attachments, list) or len(attachments) > 8:
            raise UserError("invalidAttachment")
        decoded, expected_ids = [], []
        for item in attachments:
            if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                    or not isinstance(item.get("content_base64"), str)):
                raise UserError("invalidAttachment")
            try:
                data = base64.b64decode(item["content_base64"], validate=True)
            except (ValueError, binascii.Error) as exc:
                raise UserError("invalidEncoding") from exc
            decoded.append((item["name"], data))
            expected_ids.append(item.get("id"))
        committed, pending = record.get("document_ids", []), record.get("pending_document_ids", [])
        if (not isinstance(committed, list) or not isinstance(pending, list)
                or any(not isinstance(item, str) for item in committed + pending)
                or len(committed) != len(set(committed)) or len(pending) != len(set(pending))
                or list(dict.fromkeys(committed + pending)) != expected_ids):
            raise UserError("attachmentMismatch")
        for turn in turns:
            ids = turn.get("document_ids", [])
            if not isinstance(ids, list) or any(not isinstance(item, str) or item not in committed for item in ids):
                raise UserError("attachmentMismatch")
        document_ids = [self.documents.ingest(name, data)["id"] for name, data in decoded]
        if document_ids != expected_ids:
            raise UserError("attachmentMismatch")
        session = Session(title=str(record.get("title") or "匯入對話")[:80],
                          title_custom=bool(record.get("title_custom")),
                          turns=[{**turn, "number": number, "run_id": "",
                                  "imported_run_id": turn.get("run_id") or turn.get("imported_run_id", "")}
                                 for number, turn in enumerate(turns, 1)],
                          document_ids=committed, pending_document_ids=pending, options=options,
                          skill_id=skill_id, skill_mode=skill_mode)
        self.store.create(session)
        return self.get(session.id)

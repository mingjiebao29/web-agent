"""Small API router; all workflow logic belongs to application services."""

import base64
import binascii
from dataclasses import dataclass, field
from typing import Callable

from .markdown import render_markdown
from .errors import error_payload
from ..domain import UserError, Session


@dataclass
class Response:
    body: object = field(default_factory=dict)
    status: int = 200
    headers: dict = field(default_factory=dict)
    stream: Callable | None = None


def route(app, method: str, path: str, body: dict, query: dict | None = None) -> Response:
    query = query or {}
    parts = path.strip("/").split("/")
    if method == "GET" and path == "/api/meta":
        return Response({"name": "通用智能助手", "model": app.model_name,
                         "backend": "deepseek" if app.settings.api_key else "local-preview",
                         "models": app.models.choices(), "thinking": bool(app.settings.api_key),
                         "web_search": {'configured': app.chat.agent_loop.configured}})
    if method == "GET" and path == "/api/runs":
        return Response({"runs": app.runs.recent(query.get("session", [""])[0])})
    skills = app.skills.snapshot() if parts[:2] == ["api","skills"] else None
    if path == '/api/skills':
        if method == 'GET': return Response({'skills':skills.choices(all=True),'editable':skills.personal is not None})
        if method == 'POST': return Response(skills.save(body),201)
    if path == '/api/skills/import' and method == 'POST':return Response(skills.import_bundle(body.get('content_base64')),201)
    if len(parts)>=3 and parts[:2]==['api','skills']:
        if len(parts)==4 and parts[3]=='export' and method=='GET':return Response(skills.export(parts[2]))
        if len(parts)==3:
            if method=='GET':return Response(skills.detail(parts[2]))
            if method=='PUT':return Response(skills.save(body,parts[2]))
            if method=='DELETE':skills.delete(parts[2]);return Response({'deleted':True})
    if method == "GET" and len(parts) == 3 and parts[:2] == ["api", "documents"]:
        return Response(app.sessions.documents.read(parts[2]))
    if path == "/api/sessions":
        if method == "GET":
            return Response({"sessions": app.sessions.store.recent()})
        if method == "POST":
            session = Session()
            available = {item['id'] for item in app.models.choices()}
            session.options['model'] = 'deepseek-flash' if 'deepseek-flash' in available else app.models.select().name
            return Response(app.sessions.get(app.sessions.store.create(session).id), status=201)
    if method == "POST" and path == "/api/sessions/import":
        return Response(app.sessions.import_bundle(body), status=201)
    if method == "POST" and path == "/api/render-markdown":
        text = body.get("text")
        if not isinstance(text, str) or len(text) > 250000:
            raise UserError("invalidMarkdown")
        return Response({"html": render_markdown(text, body.get('sources'))})
    if len(parts) == 3 and parts[:2] == ["api", "runs"] and method == "GET":
        return Response(app.runs.get(parts[2]))
    if len(parts) >= 3 and parts[:2] == ["api", "sessions"]:
        session_id = parts[2]
        if len(parts) == 5 and parts[3] == "documents" and method == "DELETE":
            return Response(app.sessions.remove_draft(session_id, parts[4]))
        if len(parts) == 3:
            if method == "GET":
                return Response(app.sessions.get(session_id))
            if method == "PATCH":
                if set(body) == {'search_mode'}:
                    return Response(app.sessions.select_search_mode(session_id, body['search_mode']))
                if set(body) == {"model"}:
                    if not isinstance(body['model'],str) or body['model']=='auto':
                        raise UserError('invalidRequest')
                    return Response(app.sessions.select_model(session_id, app.models.select(body['model']).name))
                if set(body) == {"skill_mode"} and body["skill_mode"] == "auto":
                    return Response(app.sessions.automate_skills(session_id))
                if set(body) == {"skill_id"}:
                    app.skills.snapshot().validate(body["skill_id"])
                    return Response(app.sessions.select_skill(session_id, body["skill_id"]))
                if set(body) != {"title"}:
                    raise UserError("invalidRequest")
                return Response(app.sessions.rename(session_id, body.get("title")))
            if method == "DELETE":
                app.sessions.delete(session_id)
                return Response({"deleted": True})
        if len(parts) == 4:
            if method == "GET" and parts[3] == "export":
                return Response(app.sessions.export(session_id), headers={
                    "Content-Disposition": f'attachment; filename="conversation-{session_id}.json"'})
            if method == "POST" and parts[3] == "documents":
                name, encoded = body.get("name"), body.get("content_base64")
                if not isinstance(name, str) or not isinstance(encoded, str):
                    raise UserError("invalidAttachment")
                try:
                    data = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error) as exc:
                    raise UserError("invalidEncoding") from exc
                return Response(app.sessions.attach(session_id, name, data, draft=True))
            if parts[3]=='task' and method=='GET':return Response({'task':app.chat.tasks.get(session_id)})
            if parts[3]=='stop' and method=='POST':return Response({'task':app.chat.tasks.stop(session_id,body.get('task_id'))})
            if method == 'POST' and parts[3] in ('messages','regenerate','recover','edit'):
                if parts[3]=='regenerate' and (not isinstance(body.get('run_id'),str) or not body['run_id']):raise UserError('invalidRequest')
                return Response(stream=lambda emit:app.chat.tasks.run(session_id,body,parts[3],emit))
    return Response(error_payload(code="notFound"), status=404)

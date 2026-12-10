"""Semantic selection contract; scripted decisions test plumbing, not model intelligence."""

from collections import deque
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import Completion, ModelError, UserError
from web_agent.web.routes import route


def decision(skill_id="", references=None):
    return {"skill_id": skill_id, "references": references or [], "reason": "基于本轮用户请求"}


class RoutingModel:
    name = "deepseek-flash"

    def __init__(self, decisions):
        self.decisions = deque(decisions)
        self.calls = []

    def stream(self, messages, options, on_delta, on_reasoning=lambda text: None):
        self.calls.append((messages, options))
        if options.json_output:
            value = self.decisions.popleft()
            if isinstance(value, Exception):
                raise value
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        else:
            text = "A complete answer"
            on_delta(text)
        return Completion(text, self.name, {"total_tokens": 7}, "stop")


class SkillRoutingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.settings = Settings(Path(self.folder.name))

    def build(self, decisions):
        self.model = RoutingModel(decisions)
        self.app = create_application(self.settings, model=self.model)
        self.sid = self.app.sessions.store.create().id

    def test_default_auto_injects_only_selected_skill_and_resources(self):
        self.build([decision("interview-coach", ["references/feedback-rubric.md"])])
        self.assertEqual(self.app.sessions.get(self.sid)["skill_mode"], "auto")
        events = []
        result = self.app.chat.send(self.sid, "Let's rehearse that conversation", emit=lambda kind, **data: events.append((kind, data)))
        selector, answer = self.model.calls
        self.assertTrue(selector[1].json_output)
        self.assertFalse(selector[1].thinking)
        self.assertFalse(answer[1].json_output)
        self.assertNotIn("# 面试教练", selector[0][0]["content"])
        payload = json.loads(selector[0][1]["content"])
        self.assertEqual(len(payload["available_skills"]), 3)
        self.assertIn("# 面试教练", answer[0][0]["content"])
        files = [item["path"] for item in result["turn"]["skill"]["files"]]
        self.assertEqual(files, ["SKILL.md", "references/feedback-rubric.md"])
        self.assertTrue(any(kind == "skill" and data["id"] == "interview-coach" for kind, data in events))
        self.assertEqual(result["turn"]["usage"]["total_tokens"], 14)
        run = self.app.runs.get(result["turn"]["run_id"])
        self.assertEqual(run["calls"][0]["purpose"], "skill_routing")

    def test_material_mode_from_failed_live_response_keeps_valid_skill_selection(self):
        response = {
            "skill_id": "research-assistant",
            "references": ["references/reading-and-evidence.md", "references/research-design.md"],
            "reason": "用户要求分析论文的研究问题、贡献、实验设计与局限",
            "material_mode": "full",
        }
        for mode in ("full", "retrieval"):
            with self.subTest(material_mode=mode):
                self.build([{**response, "material_mode": mode}])
                result = self.app.chat.send(self.sid, "请分析这篇论文的研究问题、主要贡献和实验设计，并指出可能存在的研究局限。")
                routing = result["turn"]["skill_routing"]
                self.assertEqual(routing["status"], "selected")
                self.assertEqual(routing["id"], response["skill_id"])
                self.assertEqual(routing["references"], response["references"])
                self.assertEqual(routing["material_mode"], mode)
                self.assertNotIn("skillRoutingFallback", result["turn"]["warnings"])
                self.assertIn("# 科研助手", self.model.calls[-1][0][0]["content"])

    def test_auto_can_continue_change_and_exit_using_recent_context(self):
        self.build([decision("interview-coach"), decision("interview-coach"), decision("emotional-companion"), decision()])
        for text in ("陪我练习", "我负责了部署", "先别练了，想倾诉一下", "17 乘以 23 是多少"):
            self.app.chat.send(self.sid, text)
        self.assertEqual([turn["skill"]["id"] for turn in self.app.sessions.get(self.sid)["turns"]],
                         ["interview-coach", "interview-coach", "emotional-companion", ""])
        second_payload = json.loads(self.model.calls[2][0][1]["content"])
        self.assertEqual(second_payload["previous_skill"], "interview-coach")
        self.assertEqual(second_payload["recent_conversation"][0]["answer"], "A complete answer")
        self.assertNotIn("# 情感陪伴", self.model.calls[-1][0][0]["content"])
        self.assertEqual(self.app.sessions.get(self.sid)["skill_mode"], "auto")

    def test_manual_override_and_return_to_auto(self):
        self.build([decision("research-assistant")])
        self.app.sessions.select_skill(self.sid, "interview-coach")
        self.app.chat.send(self.sid, "Any text")
        self.assertEqual(len(self.model.calls), 1)
        self.app.sessions.select_skill(self.sid, "")
        self.app.chat.send(self.sid, "Still general chat")
        self.assertEqual(len(self.model.calls), 2)
        response = route(self.app, "PATCH", f"/api/sessions/{self.sid}", {"skill_mode": "auto"})
        self.assertEqual(response.body["skill_mode"], "auto")
        self.app.chat.send(self.sid, "Next task")
        self.assertEqual(self.app.sessions.get(self.sid)["turns"][-1]["skill"]["id"], "research-assistant")

    def test_invalid_selection_and_reference_paths_fall_back_without_activating(self):
        invalid_modes = [{**decision("research-assistant"), "material_mode": mode}
                         for mode in ("invalid", None, [], {}, True, 1)]
        for value in ("not json", [], decision("unknown"), decision("research-assistant", ["../../.env"]),
                      decision("", ["references/research-design.md"]),
                      {**decision("unknown"), "material_mode": "full"},
                      {**decision("research-assistant", ["../../.env"]), "material_mode": "full"},
                      {**decision(), "material_mode": "full", "unexpected": True},
                      {"skill_id": "research-assistant", "references": [], "material_mode": "full"},
                      *invalid_modes):
            with self.subTest(value=value):
                self.build([value])
                result = self.app.chat.send(self.sid, "Help me")
                self.assertEqual(result["turn"]["skill"]["id"], "")
                self.assertEqual(result["turn"]["skill_routing"]["status"], "fallback")
                self.assertEqual(result["turn"]["answer"], "A complete answer")
                self.assertIn("skillRoutingFallback", result["turn"]["warnings"])

    def test_router_failure_does_not_prevent_answer(self):
        self.build([ModelError("modelDisconnected"), ModelError("modelDisconnected")])
        result = self.app.chat.send(self.sid, "Hello")
        self.assertEqual(result["turn"]["skill_routing"]["status"], "fallback")
        self.assertEqual(len(self.model.calls), 3)

    def test_old_manual_session_and_import_remain_manual(self):
        self.build([])
        self.app.sessions.select_skill(self.sid, "emotional-companion")
        with closing(sqlite3.connect(self.settings.data_dir / "sessions.sqlite3")) as db, db:
            record = json.loads(db.execute("SELECT payload FROM sessions WHERE id=?", (self.sid,)).fetchone()[0])
            record.pop("skill_mode")
            db.execute("UPDATE sessions SET payload=? WHERE id=?", (json.dumps(record), self.sid))
        self.assertEqual(self.app.sessions.get(self.sid)["skill_mode"], "manual")
        bundle = self.app.sessions.export(self.sid)
        bundle["session"].pop("skill_mode")
        self.assertEqual(self.app.sessions.import_bundle(bundle)["skill_mode"], "manual")

    def test_router_observes_attachment_metadata_without_loading_full_sources(self):
        self.build([decision()])
        self.app.sessions.attach(self.sid, "paper.txt", b"PRIVATE_SOURCE_BODY", draft=True)
        self.app.chat.send(self.sid, "Read the file")
        payload = self.model.calls[0][0][1]["content"]
        self.assertIn("paper.txt", payload)
        self.assertNotIn("PRIVATE_SOURCE_BODY", payload)

    def test_offline_preview_never_claims_semantic_selection(self):
        app = create_application(self.settings)
        sid = app.sessions.store.create().id
        result = app.chat.send(sid, "开始面试")
        self.assertEqual(result["turn"]["skill_routing"]["status"], "unavailable")
        self.assertEqual(result["turn"]["skill"]["id"], "")

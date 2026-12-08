"""Storage-independent inputs and final request budget regressions."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from web_agent.application.cancellation import CancellationToken, TaskCancelled, current_token
from web_agent.application.chat import ChatService
from web_agent.application.context import build_messages, context_size
from web_agent.application.input_preparation import InputPreparation
from web_agent.application.materials import MaterialsService
from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import Completion, GenerationOptions, Session, UserError


class MemoryDocuments:
    """Intentionally has no root/path attributes or filesystem backing."""
    def __init__(self):
        self.image_reads = []
        self.items = {
            'text': {'id': 'text', 'name': 'notes.txt', 'sha256': 'test',
                     'metadata': {'format': '.txt'}, 'text': 'Original source fact.'},
            'image': {'id': 'image', 'name': 'photo.png',
                      'metadata': {'kind': 'image', 'format': '.png'}},
        }

    def get(self, identity):
        return self.items[identity]

    def read(self, identity):
        return self.items[identity]

    def image_content(self, identity):
        self.image_reads.append(identity)
        return {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + 'A' * 1000}}

    def search(self, query, source_ids, limit):
        return []


class InputTests(unittest.TestCase):
    def test_chat_accepts_path_free_document_adapter_with_text_images_and_continuation(self):
        class Model:
            name = 'test'
            supports_images = True

            def stream(model, messages, options, on_delta, on_reasoning=lambda text: None):
                model.messages = messages
                on_delta('completed')
                return Completion('completed', model.name)

        with tempfile.TemporaryDirectory() as folder:
            model = Model()
            app = create_application(Settings(Path(folder)), model=model)
            documents = MemoryDocuments()
            materials = MaterialsService(documents, None, 32000)
            chat = ChatService(app.sessions.store, documents, app.models, materials,
                               app.runs, 'System', 32000, app.skills,
                               input_preparation=InputPreparation(documents, materials))
            session = app.sessions.store.create(Session(skill_mode='manual', pending_document_ids=['text', 'image']))
            turn = chat.send(session.id, 'Describe', continuation='Partial: ')['turn']
            self.assertEqual(turn['answer'], 'Partial: completed')
            self.assertEqual(turn['document_ids'], ['text', 'image'])
            self.assertEqual(turn['materials']['coverage'], 'full')
            self.assertIn('Original source fact.', model.messages[1]['content'])
            self.assertEqual(model.messages[-3]['content'][1]['type'], 'image_url')
            self.assertEqual(model.messages[-2]['content'], 'Partial: ')
            self.assertLessEqual(context_size(model.messages), 32000)
            self.assertEqual(documents.image_reads, ['image'])
            self.assertEqual(app.sessions.store.get(session.id).pending_document_ids, [])

    def test_continuation_reserves_budget_before_selecting_whole_history_pairs(self):
        history = [{'question': 'q' * 30, 'answer': 'a' * 30}]
        plain = build_messages('sys', history, 'now', [], 100)
        continued = build_messages('sys', history, 'now', [], 100, continuation='p' * 50)
        self.assertEqual(len(plain), 4)
        self.assertEqual(len(continued), 4)
        self.assertNotIn(history[0]['question'], [m['content'] for m in continued])
        self.assertEqual(continued[-2]['content'], 'p' * 50)
        self.assertLessEqual(context_size(continued), 100)

    def test_required_continuation_overflow_is_rejected(self):
        with self.assertRaises(UserError) as caught:
            build_messages('sys', [], 'now', [], 40, continuation='p' * 50)
        self.assertEqual(caught.exception.code, 'contextTooLong')

    def test_materials_are_included_in_final_budget(self):
        evidence = [{'label': 'S1', 'text': 'x' * 200}]
        with self.assertRaises(UserError):
            build_messages('sys', [], 'now', evidence, 100)

    def test_image_names_are_text_and_cannot_bypass_budget(self):
        documents = MemoryDocuments()
        documents.items['image']['name'] = 'n' * 200
        inputs = InputPreparation(documents, None)
        with self.assertRaises(UserError):
            inputs.build_messages('sys', [], 'now', [], ['image'], 100)

    def test_image_payload_is_bounded_separately_from_text(self):
        content = [{'type': 'text', 'text': 'hi'}, MemoryDocuments().image_content('image')]
        messages = build_messages('sys', [], 'hi', [], 5, current_content=content)
        self.assertEqual(context_size(messages), 5)
        with patch('web_agent.application.context.MAX_IMAGE_URL_CHARS', 30):
            with self.assertRaises(UserError):
                build_messages('sys', [], 'hi', [], 5, current_content=content)

    def test_image_count_limit_includes_all_blocks(self):
        image = MemoryDocuments().image_content('image')
        build_messages('sys', [], 'hi', [], 10, current_content=[image] * 8)
        with self.assertRaises(UserError):
            build_messages('sys', [], 'hi', [], 10, current_content=[image] * 9)

    def test_cancelled_input_does_not_read_image_data(self):
        documents = MemoryDocuments()
        token = CancellationToken()
        token.cancel()
        context = current_token.set(token)
        try:
            with self.assertRaises(TaskCancelled):
                InputPreparation(documents, None).build_messages('sys', [], 'now', [], ['image'], 1000)
            self.assertEqual(documents.image_reads, [])
        finally:
            current_token.reset(context)

    def test_material_budget_reserves_continuation_and_image_names(self):
        class Materials:
            def prepare(self, source_ids, options, runner, progress, budget):
                self.budget = budget
                return [], {'coverage': 'full'}

        documents, materials = MemoryDocuments(), Materials()
        inputs = InputPreparation(documents, materials)
        inputs.read_materials('sys', 'now', ['text'], ['image'], GenerationOptions(),
                              None, lambda *a, **k: None, 1000, 'p' * 500)
        self.assertGreater(materials.budget, 0)
        self.assertLess(materials.budget, 500)
        self.assertEqual(documents.image_reads, [])

    def test_source_fallback_and_inactive_images_keep_existing_semantics(self):
        inputs = InputPreparation(MemoryDocuments(), None)
        self.assertEqual(inputs.partition_sources(['text', 'image'], set()), (['text'], []))
        evidence, coverage = inputs.fallback_evidence('question', ['text'], 4, 'modelFailed')
        self.assertEqual(evidence[0]['text'], 'Original source fact.')
        self.assertEqual(evidence[0]['line_start'], 1)
        self.assertEqual(coverage, {'coverage': 'evidence_only', 'documents': [], 'error': 'modelFailed'})

"""Prepare attached sources and complete model inputs, independent of storage."""

from ..domain import DocumentStore, UserError
from .cancellation import current_token
from .context import build_messages, context_size, compact_messages
from .materials import MaterialsService
from .file_search import bind_file_search


class InputPreparation:
    def __init__(self, documents: DocumentStore, materials: MaterialsService):
        self.documents, self.materials = documents, materials

    def partition_sources(self, source_ids, active_ids):
        text_ids, image_ids = [], []
        for identity in source_ids:
            if self.documents.get(identity).get('metadata', {}).get('kind') == 'image':
                if identity in active_ids:
                    image_ids.append(identity)
            else:
                text_ids.append(identity)
        return text_ids, image_ids

    def _current_content(self, question, image_ids, *, include_images):
        if not image_ids:
            return question
        names = ', '.join(self.documents.get(identity)['name'] for identity in image_ids)
        parts = [{'type': 'text', 'text': question + '\n参考图片（包含此前上传的图片）：' + names}]
        if include_images:
            for identity in image_ids:
                token = current_token.get()
                if token:
                    token.check()
                parts.append(self.documents.image_content(identity))
        return parts

    def read_materials(self, prompt, question, text_ids, image_ids, options,
                       runner, progress, context_chars, continuation='', material_mode=None):
        if not text_ids:
            return [], {'coverage': 'none', 'documents': []}
        # Reserve the complete required text, including image names and continuation.
        required = build_messages(prompt, [], question, [], context_chars,
                                  current_content=self._current_content(question, image_ids, include_images=False),
                                  continuation=continuation)
        remaining = context_chars - context_size(required)
        if remaining <= 0:
            raise UserError('contextTooLong')
        budget = min(remaining, max(2000, remaining - 5000))
        mode=material_mode if material_mode in ('full','retrieval') else MaterialsService.reading_mode(question)
        if mode=='full':
            return self.materials.prepare(text_ids, options, runner, progress, budget)
        return self.materials.prepare(text_ids, options, runner, progress, budget, mode=mode, question=question)

    def build_messages(self, prompt, history, question, evidence, image_ids,
                       context_chars, continuation='', material_coverage=None, session=None, runner=None, options=None):
        if material_coverage == 'partial':
            prompt += '\nDocument coverage is PARTIAL retrieval, not full reading. Only answer from supplied evidence; if no relevant evidence is present, say so or use file_search. Never claim all sections were read.'
        if session is not None and runner is not None:
            return compact_messages(session,prompt,question,evidence,context_chars,runner,options,
                current_content=self._current_content(question,image_ids,include_images=True),continuation=continuation)
        # This is the final assembly point: no content is appended after validation.
        return build_messages(prompt, history, question, evidence, context_chars,
                              current_content=self._current_content(question, image_ids, include_images=True),
                              continuation=continuation)

    def fallback_evidence(self, question, text_ids, limit, error_code):
        """Retain the existing source-only fallback when material reading fails."""
        evidence = self.documents.search(question[:1000], text_ids, limit)
        if not evidence:
            source = self.documents.read(text_ids[0])
            evidence = [{'label': 'S1', 'document_id': source['id'], 'name': source['name'],
                         'line_start': 1, 'line_end': min(30, len(source['text'].splitlines())),
                         'sha256': source['sha256'], 'text': '\n'.join(source['text'].splitlines()[:30])}]
        return evidence, {'coverage': 'evidence_only', 'documents': [], 'error': error_code}

    def tool_handlers(self, text_ids, evidence):
        return bind_file_search(self.documents,text_ids,evidence)

    @staticmethod
    def merge_tool_evidence(evidence, record):
        labels={item['label'] for item in evidence}
        for execution in record.get('tool_executions',[]):
            result=execution['result']
            if result['name']!='file_search' or result['error'] is not None:
                continue
            for item in result['value']['results']:
                if item['label'] not in labels:
                    evidence.append(item);labels.add(item['label'])

        if record.get('materials',{}).get('coverage')=='partial':
            record['materials']['no_hits']=not evidence

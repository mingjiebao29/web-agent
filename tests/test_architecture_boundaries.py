"""Phase 0 dependency and storage contract regressions."""

import ast
import io
from importlib.util import resolve_name
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from web_agent.domain import UserError
from web_agent.infrastructure.documents import DocumentLibrary
from web_agent.infrastructure.file_io import atomic_write


class ArchitectureTests(unittest.TestCase):
    def test_relative_import_graph_is_acyclic_and_application_has_no_adapter_imports(self):
        root = Path(__file__).resolve().parents[1] / 'web_agent'
        modules = {'.'.join(p.relative_to(root.parent).with_suffix('').parts): p
                   for p in root.rglob('*.py')}
        graph = {name: set() for name in modules}
        for name, path in modules.items():
            package = name.rsplit('.', 1)[0]
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
                if isinstance(node, ast.ImportFrom) and node.level:
                    target = resolve_name('.' * node.level + (node.module or ''), package)
                    if target in modules:
                        graph[name].add(target)
                        if name.startswith('web_agent.application.'):
                            self.assertFalse(target.startswith('web_agent.infrastructure.'), (name, target))
        visited, active = set(), set()

        def visit(name):
            self.assertNotIn(name, active, f'import cycle through {name}')
            if name in visited:
                return
            active.add(name)
            for target in graph[name]:
                visit(target)
            active.remove(name)
            visited.add(name)

        for name in graph:
            visit(name)

    def test_failed_atomic_replace_preserves_existing_content_and_cleans_temporary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'record.json'
            path.write_bytes(b'previous')
            with patch('web_agent.infrastructure.file_io.os.replace', side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    atomic_write(path, b'replacement')
            self.assertEqual(path.read_bytes(), b'previous')
            self.assertEqual(list(Path(folder).iterdir()), [path])
            atomic_write(path, b'replacement')
            self.assertEqual(path.read_bytes(), b'replacement')

    def test_document_image_contract_preserves_read_shape_and_bounds_resolution(self):
        with tempfile.TemporaryDirectory() as folder:
            documents = DocumentLibrary(Path(folder))
            output = io.BytesIO()
            Image.new('RGB', (3000, 100), 'red').save(output, 'PNG')
            identity = documents.ingest('wide.png', output.getvalue())['id']
            part = documents.image_content(identity)
            self.assertEqual(part['image_url']['url'], documents.read(identity)['image_url'])
            import base64
            encoded = part['image_url']['url'].split(',', 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
                self.assertLessEqual(max(image.size), 2048)
            text_id = documents.ingest('text.txt', b'plain text')['id']
            with self.assertRaises(UserError) as caught:
                documents.image_content(text_id)
            self.assertEqual(caught.exception.code, 'invalidImage')

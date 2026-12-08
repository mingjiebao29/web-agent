import json
import math
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from web_agent.config import Settings
from web_agent.infrastructure.documents import DocumentLibrary
from web_agent.infrastructure.retrieval.embeddings import HashingEmbedder, FastEmbedEncoder, configured_embedder
from web_agent.infrastructure.retrieval.store import SQLiteVectorStore

class Changed(HashingEmbedder):
    model_id='changed-test-model'

class FoundationTests(unittest.TestCase):
    def test_settings_and_explicit_backend(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict('os.environ',{},clear=True):
            path=Path(folder);(path/'.env').write_text('WEB_AGENT_EMBEDDING_BACKEND=hashing',encoding='utf-8')
            settings=Settings.load(path)
            self.assertEqual(settings.embedding_model,'hash-ngram-v1')
            (path/'.env').write_text('',encoding='utf-8')
            self.assertEqual(Settings.load(path).embedding_model,'hash-ngram-v1')
            (path/'.env').write_text('WEB_AGENT_EMBEDDING_BACKEND=fastembed',encoding='utf-8')
            self.assertEqual(Settings.load(path).embedding_model,'intfloat/multilingual-e5-large')
            with self.assertRaises(ValueError):configured_embedder('bad','bad')
            with self.assertRaises(RuntimeError):FastEmbedEncoder('not-a-real-model')
    def test_rebuild_keeps_originals_chunks_and_fts(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);old=DocumentLibrary(root)
            doc=old.ingest('fact.txt',b'Audio CAPTCHA tests human hearing and automatic speech recognition.')
            before={p.name:p.read_bytes() for p in root.glob('*.original')}
            text=old.read(doc['id'])['text']
            with old._store() as store:
                chunks=[tuple(row) for row in store.db.execute('SELECT chunk_id,heading,text,line_start,line_end FROM chunks')]
            new=DocumentLibrary(root,Changed(512))
            self.assertEqual(new.read(doc['id'])['text'],text)
            self.assertEqual({p.name:p.read_bytes() for p in root.glob('*.original')},before)
            with new._store() as store:
                self.assertEqual(chunks,[tuple(row) for row in store.db.execute('SELECT chunk_id,heading,text,line_start,line_end FROM chunks')])
                self.assertEqual(store.stats()['embedding']['dimension'],512)
                self.assertEqual(store.db.execute('SELECT count(*) FROM chunk_fts').fetchone()[0],len(chunks))
            self.assertTrue(new.search('human hearing',[doc['id']]))
    def test_failed_rebuild_rolls_back(self):
        class Broken(Changed):
            def encode(self,texts):raise RuntimeError('simulated load/inference failure')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);old=DocumentLibrary(root);doc=old.ingest('a.txt',b'original document')
            with self.assertRaises(RuntimeError):DocumentLibrary(root,Broken())
            with old._store() as store:self.assertEqual(store.stats()['embedding']['model_id'],'hash-ngram-v1')
            self.assertEqual(old.read(doc['id'])['text'],'original document')
    def test_stale_connection_cannot_write_mixed_vectors(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);library=DocumentLibrary(root);doc=library.ingest('a.txt',b'original document')
            with library._store() as stale:
                DocumentLibrary(root,Changed(512))
                from web_agent.infrastructure.retrieval.chunking import chunk_text
                with self.assertRaises(ValueError):
                    stale.upsert(source_id='new',path='new',title='new',sha256='new',metadata={},chunks=chunk_text('new document'))
                with self.assertRaises(ValueError):stale.search('document')
    def test_e5_roles_and_normalization(self):
        import threading
        class Fake:
            def __init__(self):self.inputs=[]
            def embed(self,texts,**kwargs):self.inputs.append(texts);return [[3.,4.] for _ in texts]
        encoder=object.__new__(FastEmbedEncoder);encoder.is_e5=True;encoder.dimension=2;encoder.lock=threading.RLock();encoder.model=Fake()
        self.assertEqual(encoder.encode(['text']),[[.6,.8]])
        self.assertEqual(encoder.encode_query('question'),[.6,.8])
        self.assertEqual(encoder.model.inputs,[['passage: text'],['query: question']])
        with self.assertRaises(ValueError):encoder.encode(['x'*100001])
    def test_account_scoped_indexes_survive_independent_rebuild(self):
        from web_agent.bootstrap import create_application
        from web_agent.infrastructure.accounts import Accounts
        with tempfile.TemporaryDirectory() as folder:
            accounts=Accounts(create_application(Settings(Path(folder))))
            apps=[]
            for name in ('alice','bob'):
                token,user=accounts.authenticate({'username':name,'password':'test-password-123'},True)
                app,_=accounts.application({'Cookie':'assistant_auth='+token});apps.append(app)
            first,second=[app.chat.documents for app in apps]
            doc=first.ingest('private.txt',b'private astronomy document')
            self.assertNotEqual(first.db_path,second.db_path)
            with self.assertRaises(FileNotFoundError):second.read(doc['id'])
            DocumentLibrary(first.root,Changed(512))
            with second._store() as store:self.assertEqual(store.stats()['documents'],0)

    def test_multi_document_ranking_uses_one_corpus(self):
        class Vectors:
            model_id='fixed-semantic-test'
            dimension=2
            def encode(self,texts):return [[1.,0.] if 'audio' in text else [.6,.8] for text in texts]
            def encode_query(self,text):return [1.,0.]
        with tempfile.TemporaryDirectory() as folder:
            library=DocumentLibrary(Path(folder),Vectors())
            wanted=library.ingest('wanted.txt',b'audio captcha human hearing automatic speech recognition')
            unrelated=library.ingest('other.txt',b'garden roses soil water plants')
            hits=library.search('聽覺驗證',[unrelated['id'],wanted['id']],2)
            self.assertEqual(hits[0]['document_id'],wanted['id'])
            self.assertGreater(hits[0]['score'],hits[1]['score'])
            self.assertEqual(library.search('audio captcha',[],1),[])

    def test_partial_rebuild_failure_rolls_back_all_vectors(self):
        class Partial(Changed):
            calls=0
            def encode(self,texts):
                self.calls+=1
                if self.calls>1:raise RuntimeError('second batch fails')
                return super().encode(texts)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);library=DocumentLibrary(root)
            library.ingest('long.txt', ('\n\n'.join(['a'*850]*20)).encode())
            with library._store() as store:
                before=[tuple(row) for row in store.db.execute('SELECT chunk_id,vector FROM chunks ORDER BY chunk_id')]
            with self.assertRaises(RuntimeError):DocumentLibrary(root,Partial(512))
            with library._store() as store:
                after=[tuple(row) for row in store.db.execute('SELECT chunk_id,vector FROM chunks ORDER BY chunk_id')]
            self.assertEqual(before,after)

"""Versioned offline vector encoding with a replaceable encoder contract."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from importlib.metadata import version
from functools import lru_cache
from pathlib import Path
import threading
from typing import Protocol


class Embedder(Protocol):
    @property
    def model_id(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def encode(self, texts: list[str]) -> list[list[float]]: ...

    def encode_query(self, text: str) -> list[float]: ...


TOKEN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")


class HashingEmbedder:
    """Dependency-free lexical embeddings for small offline corpora.

    This is a signed, normalized character/word feature vector. It supports
    Chinese and English retrieval, but is not a neural semantic model.
    """

    model_id = "hash-ngram-v1"

    def __init__(self, dimension: int = 2048):
        if dimension < 256 or dimension & (dimension - 1):
            raise ValueError("dimension must be a power of two and at least 256")
        self.dimension = dimension

    @staticmethod
    def _features(text: str) -> Counter[str]:
        normalized = unicodedata.normalize("NFKC", text).casefold()
        features: Counter[str] = Counter()
        for token in TOKEN.findall(normalized):
            if re.fullmatch(r"[\u3400-\u9fff]+", token):
                if len(token) == 1:
                    features["c:" + token] += 1
                for width in (2, 3):
                    for start in range(max(0, len(token) - width + 1)):
                        features["c:" + token[start:start + width]] += 1
            else:
                features["w:" + token] += 2
                if len(token) >= 6:
                    for start in range(len(token) - 2):
                        features["g:" + token[start:start + 3]] += 1
        return features

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dimension
            for feature, count in self._features(text).items():
                digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "little") & (self.dimension - 1)
                sign = 1 if digest[4] & 1 else -1
                vector[index] += sign * (1.0 + math.log(count))
            norm = math.sqrt(sum(value * value for value in vector))
            vectors.append([value / norm for value in vector] if norm else vector)
        return vectors

    def encode_query(self, text: str) -> list[float]:
        return self.encode([text])[0]


class FastEmbedEncoder:
    """Local neural encoding with explicit E5 roles and a versioned input policy."""

    def __init__(self, model_name: str = "intfloat/multilingual-e5-large"):
        try:
            from fastembed import TextEmbedding
            known = {item["model"]: item for item in TextEmbedding.list_supported_models()}
            if model_name not in known:
                raise ValueError(f"unsupported FastEmbed model: {model_name}")
            self.model = TextEmbedding(model_name=model_name, threads=4)
            self.dimension = int(known[model_name]["dim"])
            self.is_e5 = model_name.startswith('intfloat/multilingual-e5-')
            self.lock = threading.RLock()
            if self.is_e5:
                # FastEmbed 0.9.0 does NOT add E5 role prefixes. Use embed() with
                # exactly one explicit prefix; limit includes prefix/special tokens.
                self.model.model.tokenizer.enable_truncation(max_length=512)
            fingerprint = hashlib.sha256()
            model_dir = Path(self.model.model._model_dir)
            files = sorted(path for path in model_dir.rglob('*') if path.is_file() and
                           (path.suffix in ('.onnx','.json') or path.name.endswith('onnx_data')))
            for path in files:
                fingerprint.update(str(path.relative_to(model_dir)).encode())
                with path.open('rb') as stream:
                    for block in iter(lambda: stream.read(1024*1024), b''):
                        fingerprint.update(block)
            self.model_id = ('fastembed:' + version('fastembed') + ':' + model_name +
                             ':roles-normalized-v2:' + ('limit512:' if self.is_e5 else 'model-token-limit:') + fingerprint.hexdigest())
        except Exception as error:
            raise RuntimeError(f"Cannot load embedding model {model_name}: {error}. "
                               "Install web-agent[neural-retrieval] and check model download/cache; "
                               "no fallback model was selected.") from error

    def _encode(self, texts, role):
        if any(not isinstance(text,str) or len(text)>100000 for text in texts):
            raise ValueError('embedding input must be text of at most 100000 characters')
        prepared = [role + ': ' + text for text in texts] if self.is_e5 else texts
        with self.lock:
            if self.is_e5:
                vectors = list(self.model.embed(prepared, batch_size=4))
            else:
                method = self.model.query_embed if role=='query' else self.model.passage_embed
                vectors = list(method(prepared, batch_size=4))
        result=[]
        for vector in vectors:
            values=[float(value) for value in vector]
            norm=math.sqrt(math.fsum(value*value for value in values))
            if len(values)!=self.dimension or not math.isfinite(norm) or norm<=0:
                raise ValueError('invalid embedding vector')
            result.append([value/norm for value in values])
        if len(result)!=len(texts):
            raise ValueError('invalid embedding count')
        return result

    def encode(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts,'passage')

    def encode_query(self, text: str) -> list[float]:
        return self._encode([text],'query')[0]


# Share read-only weights between account applications, never their documents or indexes.
@lru_cache(maxsize=2)
def configured_embedder(backend, model_name):
    if backend == 'hashing':
        if model_name != 'hash-ngram-v1':
            raise ValueError('hashing backend requires hash-ngram-v1')
        return HashingEmbedder()
    if backend == 'fastembed':
        return FastEmbedEncoder(model_name)
    raise ValueError('embedding backend must be hashing or fastembed')

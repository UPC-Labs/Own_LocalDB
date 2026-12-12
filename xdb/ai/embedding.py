"""Turns text into a list of numbers (a "vector") so that similar texts get similar vectors.

    ollama   a small embedding model running on your own computer (default model: nomic-embed-text).
             This is real semantic search: "cheap places to eat" can find "budget restaurant".
    builtin  needs nothing installed. It compares words and word pieces, so it handles typos and partial words
             ("chenai" finds "Chennai") but does NOT understand meaning or synonyms.

XDB_EMBED_PROVIDER = auto (default) | ollama | builtin
    auto tries Ollama first and falls back to builtin when Ollama or the model is not available (it tells you).
XDB_EMBED_MODEL    Ollama model name (default nomic-embed-text)

The text of your rows is sent to the embedder. With Ollama or builtin that stays on your computer.
(Online AI services are deliberately NOT used for embedding.)
"""
import hashlib
import math
import os
import re

import requests

from ..errors import XdbError
from .provider import AIError, DEFAULT_OLLAMA_URL, _timeout

BUILTIN_DIM = 512
BUILTIN_ID = f"builtin-hash-{BUILTIN_DIM}"
DEFAULT_EMBED_MODEL = "nomic-embed-text"
BATCH = 16
_WORD = re.compile(r"\w+", re.UNICODE)


class EmbedUnavailable(AIError):
    """Ollama or its model cannot be used (so 'auto' may fall back to builtin)."""


def _normalize(vec):
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return [0.0] * len(vec)
    return [round(x / norm, 6) for x in vec]


class BuiltinEmbedder:
    id = BUILTIN_ID
    kind = "builtin"
    dim = BUILTIN_DIM

    @staticmethod
    def _bucket(feature):
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=4).digest()
        return int.from_bytes(digest, "big") % BUILTIN_DIM

    def embed(self, texts, role="document"):
        out = []
        for text in texts:
            vec = [0.0] * BUILTIN_DIM
            for word in _WORD.findall(str(text).casefold()):
                vec[self._bucket("w:" + word)] += 1.0
                padded = f"^{word}$"
                if len(word) >= 3:
                    for i in range(len(padded) - 2):
                        vec[self._bucket("t:" + padded[i:i + 3])] += 0.5
            out.append(_normalize(vec))
        return out


class OllamaEmbedder:
    kind = "ollama"

    def __init__(self, url=None, model=None):
        self.url = (url or os.environ.get("XDB_OLLAMA_URL") or DEFAULT_OLLAMA_URL).rstrip("/")
        self.model = model or os.environ.get("XDB_EMBED_MODEL") or DEFAULT_EMBED_MODEL
        self.id = f"ollama:{self.model}"
        self.dim = None

    def _prefix(self, role):
        if self.model.startswith("nomic-embed-text"):          # this model is trained with these prefixes
            return "search_query: " if role == "query" else "search_document: "
        return ""

    def _post(self, path, body):
        try:
            return requests.post(self.url + path, json=body, timeout=_timeout(180.0))
        except requests.Timeout:
            raise AIError("The embedding model took too long to answer.")
        except requests.RequestException:
            raise EmbedUnavailable(f"Could not reach Ollama at {self.url}. Is it running?")

    def embed(self, texts, role="document"):
        texts = [self._prefix(role) + str(t) for t in texts]
        out = []
        for i in range(0, len(texts), BATCH):
            batch = texts[i:i + BATCH]
            resp = self._post("/api/embed", {"model": self.model, "input": batch})
            if resp.status_code == 404 and "not found" in _error_text(resp):
                raise EmbedUnavailable(f"The model '{self.model}' is not installed. Run: ollama pull {self.model}")
            if resp.status_code == 404:                         # an older Ollama without /api/embed
                vectors = []
                for t in batch:
                    r = self._post("/api/embeddings", {"model": self.model, "prompt": t})
                    if r.status_code != 200:
                        raise EmbedUnavailable(f"Ollama could not embed text (HTTP {r.status_code}). Run: ollama pull {self.model}")
                    vectors.append(r.json().get("embedding"))
            elif resp.status_code != 200:
                raise AIError(f"Ollama returned an error while embedding (HTTP {resp.status_code}).")
            else:
                try:
                    vectors = resp.json()["embeddings"]
                except (ValueError, KeyError, TypeError):
                    raise AIError("The embedding answer could not be understood.")
            if len(vectors) != len(batch) or not all(isinstance(v, list) and v for v in vectors):
                raise AIError("The embedding model returned unexpected data.")
            out.extend(_normalize(v) for v in vectors)
        if out:
            self.dim = len(out[0])
        return out


def _error_text(resp):
    try:
        return str(resp.json().get("error", "")).lower()
    except (ValueError, AttributeError):
        return ""


def choose():
    """The embedder named by XDB_EMBED_PROVIDER, or 'auto' (Ollama if it works, else builtin)."""
    name = (os.environ.get("XDB_EMBED_PROVIDER") or "auto").strip().lower()
    if name == "builtin":
        return BuiltinEmbedder(), None
    if name == "ollama":
        return OllamaEmbedder(), None
    if name != "auto":
        raise XdbError(f"Unknown XDB_EMBED_PROVIDER '{name}'. Use auto, ollama or builtin.")
    return OllamaEmbedder(), BuiltinEmbedder()      # (first choice, fallback)


def embedder_for(model_id):
    """The embedder that made an existing index (a search must use the same one)."""
    if model_id == BUILTIN_ID:
        return BuiltinEmbedder()
    if model_id.startswith("ollama:"):
        return OllamaEmbedder(model=model_id[len("ollama:"):])
    raise XdbError(f"This index was made with an unknown model '{model_id}'. Rebuild it with 'semantic index'.")


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))        # both are unit length

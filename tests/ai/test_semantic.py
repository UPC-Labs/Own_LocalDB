import json
import os

import pytest

from xdb import Session
from xdb.ai import embedding, semantic


@pytest.fixture(autouse=True)
def builtin(monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "builtin")
    monkeypatch.delenv("XDB_EMBED_MODEL", raising=False)


@pytest.fixture
def places(sql):
    sql.execute("make places (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT, about TEXT)")
    sql.execute("include places (name, about) values "
                "('Annapoorna', 'vegetarian restaurant in Chennai serving South Indian meals'),"
                "('Marina Beach', 'long sandy beach on the Chennai coast'),"
                "('Meenakshi Temple', 'historic temple in Madurai'),"
                "('Blank', null)")
    return sql


def top(out):
    lines = [l for l in out.splitlines() if l.startswith("|")]
    return [l.split("|")[3].strip() for l in lines[1:]]


# ---- builtin embedder -----------------------------------------------------------------------------
def test_builtin_vectors_are_unit_length_and_stable():
    e = embedding.BuiltinEmbedder()
    a, b = e.embed(["Chennai beach"]), e.embed(["Chennai beach"])
    assert a == b and abs(sum(x * x for x in a[0]) - 1) < 1e-3 and len(a[0]) == 512
    assert e.embed([""])[0] == [0.0] * 512


def test_builtin_handles_typos_and_other_scripts():
    e = embedding.BuiltinEmbedder()
    q = e.embed(["chenai"], "query")[0]
    near, far = e.embed(["Chennai"])[0], e.embed(["Madurai"])[0]
    assert embedding.cosine(q, near) > embedding.cosine(q, far)
    t1, t2 = e.embed(["சென்னை கடற்கரை"])[0], e.embed(["சென்னை"])[0]
    assert embedding.cosine(t1, t2) > 0.4


# ---- index + search (SQL) ---------------------------------------------------------------------------
def test_index_and_search(places):
    out = places.execute("semantic index places about")
    assert "Indexed 3 row(s)" in out and "builtin-hash-512" in out         # the null row is skipped
    out = places.execute("semantic search places about for beach near chennai coast")
    assert top(out)[0] == "Marina Beach" and "score" in out and "typos, not meanings" in out
    assert top(places.execute("semantic search places about for temple madurai"))[0] == "Meenakshi Temple"
    assert top(places.execute("semantic search places about for 'restaurant' limit 1")) == ["Annapoorna"]


def test_typo_search(places):
    places.execute("semantic index places name")
    assert top(places.execute("semantic search places name for marnia beech"))[0] == "Marina Beach"


def test_sidecar_file_and_database_untouched(places):
    places.execute("semantic index places about")
    assert os.path.exists("t.vectors")
    assert [n for n, _ in places.list_databases()] == ["t"]           # the side file is not a database
    assert "vectors" not in open("t.json", encoding="utf-8").read()
    assert places.execute("show databases") == "Databases: t (SQL)"


def test_incremental_and_stale_detection(places):
    places.execute("semantic index places about")
    out = places.execute("semantic index places about")
    assert "0 embedded now" in out
    places.execute("include places (name, about) values ('Lighthouse', 'tall lighthouse by the beach')")
    out = places.execute("semantic search places about for beach")
    assert "1 new" in out and "semantic index places about" in out
    assert "Lighthouse" not in out
    assert "1 embedded now" in places.execute("semantic index places about")
    assert "Lighthouse" in places.execute("semantic search places about for lighthouse")
    places.execute("update places set about = 'quiet museum' where name = 'Marina Beach'")
    out = places.execute("semantic search places about for beach")
    assert "1 edited" in out and "Marina Beach" not in out               # old vector is never matched against new text
    places.execute("semantic index places about")
    assert top(places.execute("semantic search places about for museum"))[0] == "Marina Beach"
    places.execute("exclude from places where name = 'Lighthouse'")
    assert "1 vector(s) for deleted rows removed" in places.execute("semantic index places about")


def test_errors(places):
    assert "not indexed yet" in places.execute("semantic search places about for x")
    assert "does not exist" in places.execute("semantic index nope about")
    assert "does not exist" in places.execute("semantic index places nope")
    places.execute("make nopk (a TEXT)")
    assert "no PRIMARY KEY" in places.execute("semantic index nopk a")
    places.execute("semantic index places about")
    assert "Semantic search:" in places.execute("semantic")
    assert "Semantic search:" in places.execute("semantic search places")
    assert "No database selected" in Session("sql").execute("semantic status")


def test_status_and_drop(places):
    assert "No search indexes yet" in places.execute("semantic status")
    places.execute("semantic index places about")
    assert "places.about: 3 rows, model builtin-hash-512" in places.execute("semantic status")
    assert "removed" in places.execute("semantic drop places about")
    assert "has no search index" in places.execute("semantic drop places about")


def test_too_many_rows(places, monkeypatch):
    monkeypatch.setattr(semantic, "MAX_ROWS", 2)
    assert "Too many rows" in places.execute("semantic index places about")
    assert not os.path.exists("t.vectors")


def test_not_allowed_inside_transaction(places):
    places.execute("begin")
    assert "transaction is open" in places.execute("semantic index places about")


def test_removing_database_removes_side_file(places):
    places.execute("semantic index places about")
    places.execute("exit db t")
    places.execute("remove t")
    assert not os.path.exists("t.vectors")


def test_viewer_can_search_but_not_index(places):
    places.execute("semantic index places about")
    places.role = "viewer"
    assert "Marina Beach" in places.execute("semantic search places about for beach")
    assert "read-only" in places.execute("semantic index places about")
    assert "read-only" in places.execute("semantic drop places about")


def test_names_are_validated(places):
    out = places.execute("semantic index places about; exclude places")
    assert "places" in places.execute("show tables")
    assert "../x" not in out


# ---- NoSQL ----------------------------------------------------------------------------------------------------------
def test_nosql_search(nosql):
    nosql.execute("make notes")
    nosql.execute('include notes [{"text": "buy fresh milk and eggs"}, {"text": "call the bank about the loan"}, {"title": "no text field"}]')
    assert "Indexed 2 row(s)" in nosql.execute("semantic index notes text")
    out = nosql.execute("semantic search notes text for milk")
    assert "buy fresh milk" in out and out.index("buy fresh milk") < out.index("call the bank")
    nosql.execute('update notes set text = "milk is finished" where id = 1')
    assert "1 edited" in nosql.execute("semantic search notes text for milk")


# ---- Ollama embedder (mocked server) --------------------------------------------------------------------------------
class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._b = status, body

    def json(self):
        if self._b is None:
            raise ValueError
        return self._b


def fake_vec(text):
    # a tiny "meaning": two axes - food words and place words
    t = text.lower().split(': ', 1)[-1]       # ignore the search_query / search_document prefix
    return [float(sum(w in t for w in ("eat", "food", "restaurant", "meal"))), float(sum(w in t for w in ("beach", "sea", "coast"))), 0.1]


def test_ollama_embedder_request_and_meaning(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")
    seen = []

    def post(url, json=None, timeout=None, headers=None):
        seen.append((url, json))
        return Resp(200, {"embeddings": [fake_vec(t) for t in json["input"]]})

    monkeypatch.setattr(embedding.requests, "post", post)
    out = places.execute("semantic index places about")
    assert "ollama:nomic-embed-text" in out
    url, body = seen[0]
    assert url == "http://localhost:11434/api/embed" and body["model"] == "nomic-embed-text"
    assert body["input"][0].startswith("search_document: ")
    out = places.execute("semantic search places about for somewhere to eat a meal")
    assert top(out)[0] == "Annapoorna" and "typos, not meanings" not in out
    assert seen[-1][1]["input"][0].startswith("search_query: ")
    assert top(places.execute("semantic search places about for sea side"))[0] == "Marina Beach"


def test_auto_falls_back_to_builtin_and_says_so(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "auto")

    def refuse(*a, **k):
        raise embedding.requests.ConnectionError("down")
    monkeypatch.setattr(embedding.requests, "post", refuse)
    out = places.execute("semantic index places about")
    assert "Could not reach Ollama" in out and "built-in matcher" in out and "builtin-hash-512" in out
    assert "Marina Beach" in places.execute("semantic search places about for beach")


def test_auto_falls_back_when_model_missing(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "auto")
    monkeypatch.setattr(embedding.requests, "post", lambda *a, **k: Resp(404, {"error": "model 'nomic-embed-text' not found"}))
    out = places.execute("semantic index places about")
    assert "ollama pull nomic-embed-text" in out and "builtin-hash-512" in out


def test_strict_ollama_does_not_fall_back(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")

    def refuse(*a, **k):
        raise embedding.requests.ConnectionError("down")
    monkeypatch.setattr(embedding.requests, "post", refuse)
    out = places.execute("semantic index places about")
    assert "Could not reach Ollama" in out and not os.path.exists("t.vectors")


def test_old_ollama_endpoint_fallback(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")

    def post(url, json=None, timeout=None, headers=None):
        if url.endswith("/api/embed"):
            return Resp(404, {})
        return Resp(200, {"embedding": fake_vec(json["prompt"])})
    monkeypatch.setattr(embedding.requests, "post", post)
    assert "Indexed 3" in places.execute("semantic index places about")


def test_bad_embedding_answers_leave_no_file(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")
    monkeypatch.setattr(embedding.requests, "post", lambda *a, **k: Resp(200, {"embeddings": [[1.0]]}))
    assert "unexpected data" in places.execute("semantic index places about")
    assert not os.path.exists("t.vectors")
    monkeypatch.setattr(embedding.requests, "post", lambda *a, **k: Resp(500, {}))
    assert "HTTP 500" in places.execute("semantic index places about")


def test_search_uses_the_model_the_index_was_built_with(places, monkeypatch):
    places.execute("semantic index places about")                         # builtin
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")                    # changed later: search must still use builtin
    monkeypatch.setattr(embedding.requests, "post", lambda *a, **k: pytest.fail("must not call Ollama"))
    assert "Marina Beach" in places.execute("semantic search places about for beach")


def test_changing_model_rebuilds_everything(places, monkeypatch):
    places.execute("semantic index places about")
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "ollama")
    monkeypatch.setattr(embedding.requests, "post",
                        lambda url, json=None, **k: Resp(200, {"embeddings": [fake_vec(t) for t in json["input"]]}))
    assert "3 embedded now" in places.execute("semantic index places about")


def test_damaged_side_file(places):
    places.execute("semantic index places about")
    open("t.vectors", "w").write("{not json")
    assert "damaged" in places.execute("semantic search places about for x")


def test_unknown_provider(places, monkeypatch):
    monkeypatch.setenv("XDB_EMBED_PROVIDER", "bogus")
    assert "Unknown XDB_EMBED_PROVIDER" in places.execute("semantic index places about")

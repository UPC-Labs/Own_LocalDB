"""Chat with your data: follow-up questions, tables and charts.

Same safety as the one-shot 'chat' command:
  * The AI sees only the schema plus a short list of EARLIER QUESTIONS AND THEIR QUERIES (never result rows) and writes ONE read-only query.
  * We run that query ourselves, so every number comes from the database.
  * The answer sentence needs the result rows, so it is written only when the AI runs on your computer (Ollama) or XDB_AI_SHARE_DATA=yes.
  * Charts are drawn by plain code from the result; the AI is not involved.
Memory is short on purpose: the last 6 questions, forgotten after 2 hours of silence or when you type  chat reset.
"""
import time

from ..core import permissions
from ..errors import XdbError
from . import chat
from .assistant import MAX_QUESTION
from .hints import add_hint

MAX_TURNS = 6
MAX_ROWS = 200
MAX_CHART_POINTS = 30
IDLE_SECONDS = 2 * 3600
CHART_WORDS = {"pie": "pie", "bar": "bar", "line": "line", "trend": "line", "chart": "auto", "graph": "auto", "plot": "auto",
               "kaattu chart": "auto", "chart la": "auto"}

CONTEXT_HELP = (
    "This is a conversation. Earlier questions and the queries that answered them are listed. If the new question depends on them "
    "('now only Salem', 'and for women?', 'sort that', 'adhe Chennai mattum'), write ONE new complete query that changes the most recent "
    "one accordingly. If it is a new topic, ignore the earlier ones. Never use a table or column that is not in the schema."
)


class Conversation:
    def __init__(self, database=None):
        self.database = database
        self.turns = []                      # {"question", "query", "columns", "rows"}
        self.last_used = time.time()

    def reset(self):
        self.turns = []

    def expired(self):
        return time.time() - self.last_used > IDLE_SECONDS

    def remember(self, question, query, columns, rows):
        self.turns = (self.turns + [{"question": question[:300], "query": query[:600], "columns": list(columns)[:12], "rows": rows}])[-MAX_TURNS:]
        self.last_used = time.time()

    def context(self):
        if not self.turns:
            return ""
        lines = [CONTEXT_HELP, "Earlier in this chat (oldest first):"]
        for t in self.turns:
            lines.append(f"- Question: {t['question']}\n  Query: {t['query']}\n  Result: {t['rows']} row(s), columns {', '.join(t['columns'])}")
        return "\n".join(lines) + "\n\nNew question: "


# ---- charts ----------------------------------------------------------------------------------------------------------------
def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def wanted_chart(question):
    low = " " + question.lower() + " "
    for word in ("pie", "bar", "line", "trend"):
        if f" {word}" in low:
            return CHART_WORDS[word]
    if any(w in low for w in (" chart", " graph", " plot")):
        return "auto"
    return None


def chart_for(columns, rows, wanted=None):
    """A chart description for the result, or None. Plain code: needs a label column and a numeric column."""
    if len(rows) < 2 or len(rows) > MAX_CHART_POINTS:
        return None
    if wanted is None and len(columns) != 2:
        return None                                      # without being asked, only chart "label + number" results
    numeric = [c for c in columns if all(_is_num(r.get(c)) or r.get(c) is None for r in rows) and any(_is_num(r.get(c)) for r in rows)]
    labels = [c for c in columns if c not in numeric]
    if not numeric:
        return None
    label = labels[0] if labels else columns[0]
    value = next((c for c in numeric if c != label), None)
    if value is None:
        return None
    pts = [(str(r.get(label)) if r.get(label) is not None else "(empty)", r.get(value)) for r in rows if _is_num(r.get(value))]
    if len(pts) < 2:
        return None
    kind = wanted if wanted in ("pie", "bar", "line") else "bar"
    if kind == "pie" and (len(pts) > 8 or any(v < 0 for _, v in pts) or sum(v for _, v in pts) == 0):
        kind = "bar"
    return {"type": kind, "label": label, "value": value, "labels": [p[0] for p in pts], "values": [p[1] for p in pts]}


# ---- one question ----------------------------------------------------------------------------------------------------------------
def ask(assistant, convo, question):
    """-> dict. {"message": text} when there is no result; otherwise
    {"query", "explanation", "columns", "rows", "total_rows", "rendered", "answer", "answer_note", "chart", "chart_note"}."""
    s = assistant.s
    question = (question or "").strip()
    if not question:
        return {"message": "Usage: chat <your question>   e.g.  chat which city has the most users?"}
    if len(question) > MAX_QUESTION:
        return {"message": f"That question is too long (limit {MAX_QUESTION} characters)."}
    s.require_db()
    permissions.check(s.role, "select")
    if convo.database != s.name or convo.expired():
        convo.reset()
    convo.database = s.name
    got = assistant._generate("ask", convo.context() + question, chat.CHAT_KINDS)
    if isinstance(got, str):
        return {"message": got}
    commands, texts, _, explanation = got
    if len(commands) != 1:
        return {"message": "Chat answers one question with one query. Try asking something simpler."}
    cmd, text = commands[0], texts[0]
    out = {"query": text, "explanation": explanation, "columns": [], "rows": [], "total_rows": 0, "answer": None,
           "answer_note": "", "chart": None, "chart_note": ""}
    try:
        out["rendered"] = s._run(cmd)
        if cmd.kind == "select":
            from ..server import data_api
            labels, rows = data_api.rows_as_dicts(s, cmd)
            out["columns"], out["total_rows"], out["rows"] = list(labels), len(rows), rows[:MAX_ROWS]
    except XdbError as e:
        s.last_failure = (text, str(e))
        return {"message": f"> {text}\n{add_hint(s, str(e))}"}
    except Exception as e:                                   # the REST helper turns errors into HTTP errors
        detail = getattr(e, "detail", None)
        if detail is None:
            raise
        s.last_failure = (text, str(detail))
        return {"message": f"> {text}\n{add_hint(s, str(detail))}"}
    convo.remember(question, text, out["columns"], out["total_rows"])
    want = wanted_chart(question)
    out["chart"] = chart_for(out["columns"], out["rows"], want) if out["rows"] else None
    if want and out["chart"] is None:
        out["chart_note"] = "I could not draw a chart for this result (it needs a label column and a number column, 2 to 30 rows)."
    if not chat.may_send_rows():
        out["answer_note"] = ("The answer sentence is skipped because online AI would have to see your rows. "
                              "Use Ollama, or set XDB_AI_SHARE_DATA=yes if you accept that.")
        return out
    payload = out["rendered"] if len(out["rendered"]) <= 6000 else out["rendered"][:6000] + "\n... (cut)"
    try:
        said = assistant._provider().complete(chat.ANSWER_SYSTEM, [{
            "role": "user", "content": f"Question: {question}\n\nQuery: {text}\n\nResult:\n{payload}"}], max_tokens=300)
        out["answer"] = " ".join(str(said).split())
    except XdbError as e:
        out["answer_note"] = f"Could not put the answer into words: {e}"
    return out

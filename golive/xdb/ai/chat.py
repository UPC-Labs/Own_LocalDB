"""'chat QUESTION': ask about your data in plain words and get a plain-words answer.

How it stays safe and correct:
  1. The AI sees only the schema (as in 'ask') and writes ONE read-only query. Nothing else can come back.
  2. We run that query ourselves, so numbers come from the database, not from the AI's guess.
  3. The answer is then put into words. That step needs the result rows, so it is only done when the AI
     runs on your own computer (Ollama). For online AI it is skipped unless you set XDB_AI_SHARE_DATA=yes.
  4. The query and the result table are always shown, so you can check the answer.
Each question stands alone (no memory of earlier questions).
"""
import os

from ..core import permissions
from ..errors import XdbError
from . import provider
from .hints import add_hint
from .assistant import MAX_QUESTION

CHAT_KINDS = {"select", "count"}

ANSWER_SYSTEM = (
    "You answer a question using ONLY the query result given. Reply in plain text, at most 3 short sentences, in the "
    "same language style as the question (English, Tamil or Tanglish). Quote numbers exactly as given. "
    "If the result is empty, say nothing matched. Never invent facts that are not in the result."
)


def may_send_rows():
    if provider.provider_name() == "ollama":
        return True
    return os.environ.get("XDB_AI_SHARE_DATA", "").strip().lower() in ("yes", "true", "1")


def answer(assistant, question):
    from ..engines.sql import render_table
    s = assistant.s
    if not question:
        return "Usage: chat <your question>   e.g.  chat which city has the most users?"
    if len(question) > MAX_QUESTION:
        return f"That question is too long (limit {MAX_QUESTION} characters)."
    s.require_db()
    permissions.check(s.role, "select")
    got = assistant._generate("ask", question, CHAT_KINDS)
    if isinstance(got, str):
        return got
    commands, texts, _, explanation = got
    if len(commands) != 1:
        return "Chat answers one question with one query. Try asking something simpler."
    cmd, text = commands[0], texts[0]
    try:
        outcome = s._run(cmd)
    except XdbError as e:
        s.last_failure = (text, str(e))
        return f"> {text}\n{add_hint(s, str(e))}"
    lines = [f"> {text}", outcome]
    if not may_send_rows():
        lines.append("(The answer sentence is skipped because online AI would have to see your rows. "
                     "Use Ollama, or set XDB_AI_SHARE_DATA=yes if you accept that.)")
        return "\n".join(lines)
    payload = outcome if len(outcome) <= 6000 else outcome[:6000] + "\n... (cut)"
    try:
        said = assistant._provider().complete(ANSWER_SYSTEM, [{
            "role": "user", "content": f"Question: {question}\n\nQuery: {text}\n\nResult:\n{payload}"}], max_tokens=300)
    except XdbError as e:
        lines.append(f"(Could not put the answer into words: {e})")
        return "\n".join(lines)
    said = " ".join(str(said).split())
    return "\n".join([f"{said}", "", f"Query used: {text}", outcome])

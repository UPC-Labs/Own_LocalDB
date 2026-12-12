"""'chat QUESTION': ask about your data in plain words and get a plain-words answer, with memory for follow-ups.

How it stays safe and correct:
  1. The AI sees only the schema (as in 'ask') plus your earlier questions and their queries (never result rows),
     and writes ONE read-only query. Nothing else can come back.
  2. We run that query ourselves, so numbers come from the database, not from the AI's guess.
  3. The answer sentence needs the result rows, so it is only done when the AI runs on your own computer (Ollama).
     For online AI it is skipped unless you set XDB_AI_SHARE_DATA=yes.
  4. The query and the result table are always shown, so you can check the answer.
  'chat reset' forgets the conversation. The web app has a chat panel with tables and charts (see converse.py).
"""
import os

from . import provider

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
    from . import converse
    if question.strip().lower() in ("reset", "new", "clear"):
        assistant.convo.reset()
        return "Chat memory cleared. Your next question starts fresh."
    got = converse.ask(assistant, assistant.convo, question)
    if "message" in got:
        return got["message"]
    lines = [f"> {got['query']}", got["rendered"]]
    if got["answer"] is None:
        if got["answer_note"].startswith("The answer sentence"):
            lines.append(f"({got['answer_note']})")
        elif got["answer_note"]:
            lines.append(f"({got['answer_note']})")
        return "\n".join(lines)
    return "\n".join([got["answer"], "", f"Query used: {got['query']}", got["rendered"]])

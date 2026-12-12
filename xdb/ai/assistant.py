"""Natural language -> database commands, always with a confirm step.

The AI's answer is treated as untrusted text. Before anything is shown it is parsed by our own parser, checked
against a list of allowed command kinds, checked against the user's role, and (for changes) previewed with the
number of rows it would touch. Nothing runs until the person types yes.
"""
import json
import re

from .. import engines
from ..core import permissions
from ..errors import XdbError
from ..parsing import parse_script
from ..parsing.nodes import Command
from . import prompts, provider
from .hints import add_hint

ASK_WORDS = {"ask", "kelu", "kelvi"}
YES_WORDS = {"yes", "y", "run", "aam", "aama", "sari", "ok"}
NO_WORDS = {"no", "n", "cancel", "venda", "vendam", "illai"}

READ_KINDS = {"select", "count", "show_tables", "show_indexes", "describe", "explain"}
ALLOWED_ASK = READ_KINDS | {"make", "include", "update", "exclude", "delete", "create_index", "drop_index"}
ALLOWED_DESIGN = {"make", "create_index"}
MAX_COMMANDS = 5
MAX_QUESTION = 1000
ATTEMPTS = 3


class _Retry(Exception):
    """The AI's answer was unusable; the message is fed back to it."""


def parse_reply(raw):
    """Lenient: JSON object, JSON inside code fences, a single 'command', or a fenced SQL block."""
    text = (raw or "").strip()
    data = None
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start:end + 1])
        except ValueError:
            data = None
    if isinstance(data, dict):
        cmds = data.get("commands")
        if cmds is None and data.get("command"):
            cmds = [data["command"]]
        if cmds is None:
            raise _Retry("The reply had no 'commands' list.")
        if not isinstance(cmds, list) or not all(isinstance(c, str) for c in cmds):
            raise _Retry("'commands' must be a list of strings.")
        return [c.strip().rstrip(";").strip() for c in cmds if c.strip()], str(data.get("explanation") or "")
    block = re.search(r"```(?:sql|xdb)?\s*(.*?)```", text, re.S)
    if block:
        parts = [p.strip() for p in block.group(1).split(";") if p.strip()]
        return parts, ""
    raise _Retry("The reply was not valid JSON. Reply with ONE JSON object only.")


_COLS = r"\w+(?:\s*,\s*\w+)*"
_INLINE_INDEX = re.compile(r",\s*(?:unique\s+)?(?:index|key)\b\s*(?:(?:\w+\s*)?\(\s*(?P<a>" + _COLS + r")\s*\)|(?P<b>\w+))\s*(?=[,)])", re.I)


def repair_design(texts):
    """Small models often write 'make t (id INT, a INT, index a)' or 'index t (a, b)'. Move such items out into separate
    one-column 'index t (a)' commands.
    Only this one well-understood mistake is repaired; the result is still fully checked by the normal parser afterwards."""
    fixed, extra = [], []
    for text in texts:
        m = re.match(r"^\s*make\s+(\w+)\s*\((.*)\)\s*$", text, re.S | re.I)
        if not m:
            fixed.append(text)
            continue
        table, body = m.group(1), m.group(2)
        cols = []
        for item in _INLINE_INDEX.finditer("," + body + ")"):
            cols += [c.strip() for c in (item.group("a") or item.group("b")).split(",") if c.strip()]
        if cols:
            body = _INLINE_INDEX.sub("", "," + body + ")")[1:-1]
            body = re.sub(r"^\s*,|,\s*$", "", body)
            fixed.append(f"make {table} ({body.strip()})")
            extra += [f"index {table} ({c})" for c in cols]
        else:
            fixed.append(text)
    out = []
    for text in fixed + extra:                       # one index per column: 'index t (a, b)' becomes two commands
        m = re.match(r"^\s*index\s+(\w+)\s*\(\s*(" + _COLS + r")\s*\)\s*$", text, re.I)
        parts = [f"index {m.group(1)} ({c.strip()})" for c in m.group(2).split(",")] if m else [text]
        out += [x for x in parts if not (m and x in out)]      # repeated index lines are dropped; repeated tables stay (and get refused)
    return out


class Assistant:
    def __init__(self, session):
        self.s = session
        self.max_commands = None     # App Builder raises this (several tables plus their indexes)
        self.pending = None      # {"commands": [Command], "texts": [str], "explanation": str}
        from .converse import Conversation
        self.convo = Conversation()      # memory for 'chat' follow-up questions

    # ---- entry point used by Session.execute ---------------------------
    def intercept(self, text):
        """Returns a reply when the input belongs to the AI layer, else None (and drops any waiting proposal)."""
        stripped = (text or "").strip().rstrip(";").strip()
        if not stripped:
            return None
        word, _, rest = stripped.partition(" ")
        low, word = stripped.lower(), word.lower()
        if low in YES_WORDS:
            return self._confirm()
        if low in NO_WORDS:
            if self.pending is None:
                return "Nothing is waiting for confirmation."
            self.pending = None
            return "Cancelled. Nothing was changed."
        if word in ASK_WORDS:
            self.pending = None
            return self._ask(rest.strip())
        if word == "design":
            self.pending = None
            return self._design(rest.strip())
        if low == "fix":
            self.pending = None
            return self._fix()
        if low in ("ai", "ai status"):
            return provider.status_text()
        if word == "semantic":
            self.pending = None
            from . import semantic
            return semantic.run_command(self.s, rest)
        if word == "check" and re.fullmatch(r"\w*", rest.strip()):
            self.pending = None
            from . import anomalies
            return anomalies.report(self.s, rest.strip() or None)
        if word == "smartimport":
            self.pending = None
            from . import smartimport
            return smartimport.run_command(self, rest)
        if word == "buildapp":
            self.pending = None
            from . import appbuilder
            return appbuilder.run_command(self, rest)
        if word == "aicolumn":
            self.pending = None
            from . import aicolumn
            return aicolumn.run_command(self, rest)
        if word == "chat":
            self.pending = None
            from . import chat
            return chat.answer(self, rest.strip())
        self.pending = None
        return None

    # ---- the three AI commands -----------------------------------------
    def _provider(self):
        return self.s.ai_provider or provider.get_provider()

    def _ask(self, question):
        if not question:
            return "Usage: ask <your question>   e.g.  ask show students with marks above 80"
        if len(question) > MAX_QUESTION:
            return f"That question is too long (limit {MAX_QUESTION} characters)."
        self.s.require_db()
        return self._propose("ask", question, ALLOWED_ASK)

    def _design(self, description):
        if self.s.mode != "sql":
            return "design works in SQL mode. In NoSQL mode, collections need no schema - just 'make name' and include documents."
        permissions.check(self.s.role, "make")
        if not description:
            return "Usage: design <describe your app>   e.g.  design a college app with students, courses and marks"
        if len(description) > MAX_QUESTION:
            return f"That description is too long (limit {MAX_QUESTION} characters)."
        self.s.require_db()
        return self._propose("design", description, ALLOWED_DESIGN)

    def _fix(self):
        failure = self.s.last_failure
        if not failure:
            return "Nothing to fix - no command has failed in this session yet."
        self.s.require_db()
        failed_text, message = failure
        question = f"Failed command: {failed_text[:MAX_QUESTION]}\nError message: {message[:500]}"
        return self._propose("fix", question, ALLOWED_ASK)

    # ---- ask the model, validate, show ----------------------------------
    def _generate(self, task, user_text, allowed):
        """Ask the model and validate. Returns (commands, texts, previews, explanation) or a message string."""
        prov = self._provider()
        system = prompts.system_prompt(self.s, task)
        messages = [{"role": "user", "content": user_text}]
        problem = ""
        for _ in range(ATTEMPTS):
            raw = prov.complete(system, messages)
            try:
                texts, explanation = parse_reply(raw)
                if task == "design":
                    texts = repair_design(texts)
                if not texts:
                    return "The AI could not turn that into a command." + (f"\nWhy: {explanation}" if explanation else "")
                commands, previews = self._validate(texts, allowed, task)
            except _Retry as e:
                problem = str(e)
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"That was rejected: {problem}\nReply again with corrected JSON only."}]
                continue
            return commands, texts, previews, explanation
        return f"The AI could not produce a valid command (last problem: {problem}). Try rephrasing, or write the command yourself."

    def _propose(self, task, user_text, allowed):
        got = self._generate(task, user_text, allowed)
        if isinstance(got, str):
            return got
        commands, texts, previews, explanation = got
        self.pending = {"commands": commands, "texts": texts, "explanation": explanation}
        return self._render(commands, texts, previews, explanation)

    def _validate(self, texts, allowed, task):
        limit = self.max_commands or (12 if task == "design" else MAX_COMMANDS)
        if len(texts) > limit:
            raise _Retry(f"Use at most {limit} commands. Use fewer tables and only the most useful indexes.")
        commands, previews, created = [], [], set()
        engine = engines.get_engine(self.s.mode)
        for text in texts:
            try:
                parsed = parse_script(text, self.s.mode)
            except XdbError as e:
                raise _Retry(f"'{text}' is not valid: {e}")
            if len(parsed) != 1:
                raise _Retry("Each list item must be exactly one command.")
            cmd = parsed[0]
            if cmd.kind not in allowed:
                raise _Retry(f"'{cmd.kind}' commands are not allowed here.")
            permissions.check(self.s.role, cmd.kind)       # a real error for the person, not something to retry
            db = self.s.db or {}
            if cmd.kind == "make":
                if cmd["table"] in db or cmd["table"] in created:
                    raise _Retry(f"Table '{cmd['table']}' already exists.")
                created.add(cmd["table"])
            preview = None
            if cmd.kind in ("update", "exclude", "delete") and cmd["table"] not in created:
                try:
                    preview = engine.affected_rows(self.s, cmd)
                except XdbError as e:
                    raise _Retry(str(e))
            commands.append(cmd)
            previews.append(preview)
        return commands, previews

    @staticmethod
    def _risk(cmd):
        if cmd.kind in READ_KINDS:
            return 0
        if cmd.kind in ("exclude", "delete"):
            return 2
        return 1

    def _render(self, commands, texts, previews, explanation):
        level = max(self._risk(c) for c in commands)
        label = ("READ-ONLY", "CHANGES DATA", "DELETES DATA")[level]
        lines = [f"AI suggests ({label}):"]
        for i, (cmd, text, prev) in enumerate(zip(commands, texts, previews), 1):
            lines.append(f"  {i}. {text}")
            if prev is not None:
                lines.append(f"       affects {prev[0]} of {prev[1]} record(s)")
            if cmd.kind == "exclude" and cmd["mode"] == "drop":
                lines.append("       WARNING: this removes the whole table and cannot be undone.")
            elif cmd.kind == "exclude" and cmd["mode"] == "truncate":
                lines.append("       WARNING: this removes ALL records and cannot be undone.")
        if explanation:
            lines.append(f"Why: {explanation}")
        if len(commands) > 1 and level:
            lines.append("These run together: if one fails, none are applied.")
        lines.append("Run it? Type yes or no.")
        return "\n".join(lines)

    # ---- run after confirmation ----------------------------------------
    def _confirm(self):
        if self.pending is None:
            return "Nothing is waiting for confirmation."
        pending, self.pending = self.pending, None
        if "apply" in pending:               # smart import: a prepared, already-checked action
            try:
                return pending["apply"]()
            except XdbError as e:
                return str(e)
        s, commands = self.s, pending["commands"]
        writes = any(self._risk(c) for c in commands)
        wrap = writes and len(commands) > 1 and not s.in_tx
        if wrap:
            s._do_begin(Command("begin"))
        out = []
        for text, cmd in zip(pending["texts"], commands):
            try:
                result = s._run(cmd)
            except XdbError as e:
                out.append(f"> {text}\n{add_hint(s, str(e))}")
                s.last_failure = (text, str(e))
                if wrap:
                    s._do_rollback(Command("rollback"))
                    out.append("Nothing was changed.")
                break
            except Exception as e:
                out.append(f"> {text}\nInternal error: {type(e).__name__}: {e}")
                if wrap:
                    s._do_rollback(Command("rollback"))
                    out.append("Nothing was changed.")
                break
            out.append(f"> {text}\n{result}")
        else:
            if wrap:
                s._do_commit(Command("commit"))
        return "\n".join(out)

"""XML export.

Column names are stored in a `name` attribute, not used as tag names, because
xdb allows names (and NoSQL keys) that are not legal XML tags.

    <database name="shop" mode="sql">
      <table name="users">
        <columns><column name="id" type="INT" primary_key="true"/> ...</columns>
        <row><field name="id" type="INT">1</field><field name="city" type="TEXT" null="true"/></row>
      </table>
    </database>
"""
import json
import re

from .common import write_file

# characters XML 1.0 cannot hold at all (control characters, lone surrogates, U+FFFE/U+FFFF)
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"}


def _text(value):
    value = _ILLEGAL.sub("�", value)
    return "".join(_ESC.get(ch, ch) for ch in value)


def _attr(value):
    return _text(str(value)).replace('"', "&quot;").replace("\n", "&#10;").replace("\t", "&#9;")


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def build_xml(db_name, mode, tables):
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<database name="{_attr(db_name)}" mode="{_attr(mode)}">']
    for t in tables:
        out.append(f'  <table name="{_attr(t.name)}">')
        out.append("    <columns>")
        rules = t.rules or {}
        for c in t.columns:
            flags = ""
            if rules.get("primary_key") == c:
                flags += ' primary_key="true"'
            if c in rules.get("unique", []):
                flags += ' unique="true"'
            if c in rules.get("not_null", []):
                flags += ' not_null="true"'
            out.append(f'      <column name="{_attr(c)}" type="{_attr(t.types.get(c, "TEXT"))}"{flags}/>')
        out.append("    </columns>")
        for row in t.rows:
            out.append("    <row>")
            for c, v in zip(t.columns, row):
                typ = _attr(t.types.get(c, "TEXT"))
                if v is None:
                    out.append(f'      <field name="{_attr(c)}" type="{typ}" null="true"/>')
                else:
                    out.append(f'      <field name="{_attr(c)}" type="{typ}">{_text(_value(v))}</field>')
            out.append("    </row>")
        out.append("  </table>")
    out.append("</database>")
    return "\n".join(out) + "\n"


def write_xml(path, db_name, mode, tables):
    write_file(path, build_xml(db_name, mode, tables))

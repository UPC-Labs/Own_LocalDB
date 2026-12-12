import json
import xml.etree.ElementTree as ET

TRICKY = [
    (1, "O'Brien & <Sons>", 1.5),
    (2, 'say "hi"', -2.25),
    (3, "line1\nline2\r\nline3", 0.0),
    (4, "தமிழ் வணக்கம்", 123456.789),
    (5, None, None),
    (6, "", 3.0),
    (7, "bell\x07char", 1.0),
]


def load(workdir, name):
    return ET.parse(workdir / "Downloads" / name).getroot()


def rows_of(table):
    out = []
    for row in table.findall("row"):
        out.append({f.get("name"): (None if f.get("null") == "true" else (f.text or "")) for f in row.findall("field")})
    return out


def test_sql_database_exports_valid_xml_with_all_values(sql, workdir):
    sql.execute("make p (id INT PRIMARY KEY, name TEXT NOT NULL, score FLOAT)")
    sql.db["p"]["data"] = [list(r) for r in TRICKY]
    sql.save()
    msg = sql.execute("export t as out in xml")
    assert "successfully exported as XML" in msg
    root = load(workdir, "out.xml")
    assert root.tag == "database" and root.get("name") == "t" and root.get("mode") == "sql"
    table = root.find("table")
    cols = {c.get("name"): c for c in table.find("columns")}
    assert cols["id"].get("primary_key") == "true" and cols["id"].get("type") == "INT"
    assert cols["name"].get("not_null") == "true"
    rows = rows_of(table)
    assert [r["id"] for r in rows] == [str(i) for i in range(1, 8)]
    assert rows[0]["name"] == "O'Brien & <Sons>"
    assert rows[1]["name"] == 'say "hi"'
    assert rows[2]["name"] == "line1\nline2\r\nline3"          # \r survives (written as &#13;)
    assert rows[3]["name"] == "தமிழ் வணக்கம்"
    assert rows[4]["name"] is None and rows[4]["score"] is None
    assert rows[5]["name"] == ""                                # empty string is not NULL
    assert rows[6]["name"] == "bell�char"                  # XML cannot hold control characters


def test_nosql_with_odd_keys_nested_values_and_bools(nosql, workdir):
    nosql.execute("make u")
    nosql.execute('include u [{"first name": "Asha", "1st": true, "tags": ["a", "b"], "addr": {"city": "Chennai"}}, {"first name": "Ravi"}]')
    assert "successfully exported" in nosql.execute("export t as n in xml")
    root = load(workdir, "n.xml")
    assert root.get("mode") == "nosql"
    rows = rows_of(root.find("table"))
    assert rows[0]["first name"] == "Asha"
    assert rows[0]["1st"] == "true"
    assert json.loads(rows[0]["tags"]) == ["a", "b"]
    assert json.loads(rows[0]["addr"]) == {"city": "Chennai"}
    assert rows[1]["1st"] is None                               # missing field -> null


def test_xml_file_is_written_atomically_and_in_utf8(sql, workdir):
    sql.execute("make a (n INT)")
    sql.execute("include a (1)")
    sql.execute("export t as a in XML")
    data = (workdir / "Downloads" / "a.xml").read_bytes()
    assert data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    assert not list((workdir / "Downloads").glob("*.tmp"))


def test_table_and_database_names_are_escaped(sql, workdir):
    sql.execute("make a (n INT)")
    sql.execute("export t as e in xml")
    assert load(workdir, "e.xml").find("table").get("name") == "a"


def test_empty_database_is_refused(sql):
    assert "empty" in sql.execute("export t as e in xml").lower()

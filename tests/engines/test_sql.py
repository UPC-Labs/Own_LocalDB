import json

from xdb import Session


def test_comma_inside_text_value(sql):
    sql.execute("make p (id INT, city TEXT)")
    assert "1 record" in sql.execute("include p (1, 'Chennai, India')")
    assert "Chennai, India" in sql.execute("select * from p")


def test_multiple_rows_and_null(sql):
    sql.execute("make p (id INT, name TEXT)")
    assert "2 record" in sql.execute("include p (1, 'a'), (2, null)")
    assert "NULL" in sql.execute("select * from p")


def test_bad_row_inserts_nothing(sql):
    sql.execute("make p (id INT, name TEXT)")
    out = sql.execute("include p (1, 'ok'), (abc, 'bad')")
    assert "Type mismatch" in out
    assert "No records found." == sql.execute("select * from p")


def test_column_count_mismatch(sql):
    sql.execute("make p (id INT, name TEXT)")
    assert "Column mismatch" in sql.execute("include p (1)")


def test_where_order_and_projection(sql):
    sql.execute("make p (id INT, name TEXT)")
    sql.execute("include p (1,'a'), (2,'b'), (3,'c')")
    out = sql.execute("select name from p where id = 2")
    assert "b" in out and "a" not in out.replace("name", "")
    out = sql.execute("select id from p order by id desc")
    assert out.index("3") < out.index("1")


def test_update_multiple_columns(sql):
    sql.execute("make p (id INT, name TEXT, age INT)")
    sql.execute("include p (1,'a',10)")
    assert "1 record(s) updated" in sql.execute("update p set name = 'z', age = 11 where id = 1")
    out = sql.execute("select * from p")
    assert "z" in out and "11" in out


def test_update_bad_type_is_an_error_not_a_crash(sql):
    sql.execute("make p (id INT, age INT)")
    sql.execute("include p (1, 5)")
    assert "Type mismatch" in sql.execute("update p set age = 'x' where id = 1")


def test_update_requires_where(sql):
    sql.execute("make p (id INT)")
    assert "needs a WHERE" in sql.execute("update p set id = 2")


def test_exclude_variants(sql):
    sql.execute("make p (id INT)")
    sql.execute("include p (1), (2), (3)")
    assert "Excluded 1" in sql.execute("exclude from p where id = 2")
    assert "All records" in sql.execute("exclude from p")
    assert "dropped" in sql.execute("exclude p")
    assert "not found" in sql.execute("exclude p")


def test_empty_and_unknown_commands_do_not_crash(sql):
    assert sql.execute("") == ""
    assert sql.execute(";;") == ""
    assert "Unknown command" in sql.execute("frobnicate now")


def test_no_database_selected_is_a_message_not_a_crash():
    s = Session("sql")
    assert "No database selected" in s.execute("select * from x")
    assert "No database selected" in s.execute("include x (1)")
    assert "No database selected" in s.execute("show tables")


def test_and_or_and_operators_work(sql):
    sql.execute("make p (id INT, name TEXT)")
    sql.execute("include p (1,'a'), (2,'b'), (3,'a')")
    assert "No records" not in sql.execute("select * from p where id = 1 and name = 'a'")
    out = sql.execute("select id from p where id > 1 and name = 'a'")
    assert "3" in out and "| 1 " not in out


def test_unquoted_multiword_value_hint(sql):
    sql.execute("make p (name TEXT)")
    assert "quotes" in sql.execute("select * from p where name = Ram Kumar")


def test_script_with_several_statements(sql):
    out = sql.execute("make p (id INT); include p (1); include p (2); select * from p")
    assert "2 | " not in out and "| 2" in out


def test_syntax_error_in_script_runs_nothing(sql):
    out = sql.execute("make p (id INT) ; include p (1) ; include p (")
    assert "ended too early" in out
    # not even the valid first statements ran, because the script was rejected up front
    assert "does not exist" in sql.execute("select * from p")


def test_bad_names_are_rejected(sql):
    assert "not a valid name" in sql.execute("create database ../evil")
    assert "not a valid name" in sql.execute("use ../../etc")


def test_corrupt_file_is_not_loaded_or_overwritten(workdir):
    (workdir / "broken.json").write_text("{not json")
    s = Session("sql")
    assert "corrupted" in s.execute("use broken")
    assert (workdir / "broken.json").read_text() == "{not json"


def test_old_format_file_still_loads(workdir):
    old = {"people": {"columns": ["id", "name"], "types": {"id": "INT", "name": "TEXT"},
                      "data": [[1, "Ram"]]}}
    (workdir / "legacy.json").write_text(json.dumps(old))
    s = Session("sql")
    s.execute("use legacy")
    assert "Ram" in s.execute("select * from people")


def test_sql_database_cannot_be_opened_in_nosql_mode(workdir):
    s = Session("sql")
    s.execute("create database a; use a; make p (id INT)")
    n = Session("nosql")
    assert "is a SQL database" in n.execute("use a")


def test_show_databases_labels(workdir):
    s = Session("sql")
    s.execute("create database a; use a; make p (id INT)")
    out = s.execute("show databases")
    assert "a (SQL)" in out


def test_export_files_are_created(sql, workdir):
    sql.execute("make p (id INT, name TEXT); include p (1, 'O''Brien')")
    for fmt in ("csv", "json", "sql"):
        assert "successfully exported" in sql.execute(f"export t as out_{fmt} in {fmt}")
        assert (workdir / "Downloads" / f"out_{fmt}.{fmt}").exists()


def test_export_of_other_database_is_refused(sql):
    assert "not the database in use" in sql.execute("export other as x in csv")


def test_null_text_exports_as_sql_null(sql, workdir):
    sql.execute("make p (id INT, name TEXT); include p (1, null)")
    sql.execute("export t as n in sql")
    text = (workdir / "Downloads" / "n.sql").read_text()
    assert "NULL" in text and "'None'" not in text

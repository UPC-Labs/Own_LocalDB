import json


def test_include_assigns_ids_and_handles_commas(nosql):
    nosql.execute("make users")
    out = nosql.execute("include users [{name: 'Ram, Kumar', age: 20}, {name: Sita, age: 22}]")
    assert "IDs [1, 2]" in out
    assert "Ram, Kumar" in nosql.execute("select * from users")


def test_nested_documents_and_arrays(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{name: 'a', tags: ['x', 'y'], address: {city: 'Chennai'}}]")
    rec = json.loads(nosql.execute("select * from u"))[0]
    assert rec["tags"] == ["x", "y"] and rec["address"]["city"] == "Chennai"


def test_duplicate_key_is_rejected(nosql):
    nosql.execute("make u")
    assert "Duplicate key" in nosql.execute("include u [{a: 1, a: 2}]")


def test_booleans_null_and_numbers_are_typed(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{ok: true, n: null, x: 2.5, y: 3}]")
    rec = json.loads(nosql.execute("select * from u"))[0]
    assert rec["ok"] is True and rec["n"] is None and rec["x"] == 2.5 and rec["y"] == 3


def test_select_fields_with_spaces_where_and_order(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{name: a, age: 30}, {name: b, age: 20}, {name: c, age: 25}]")
    rows = json.loads(nosql.execute("select name, age from u order by age desc"))
    assert [r["name"] for r in rows] == ["a", "c", "b"]
    rows = json.loads(nosql.execute("select name from u where age = 20"))
    assert rows == [{"name": "b"}]
    rows = json.loads(nosql.execute("select name from u where age = '20'"))
    assert rows == [{"name": "b"}]


def test_order_by_with_missing_or_mixed_values_does_not_crash(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{a: 1}, {a: 'x'}, {b: 2}]")
    assert "Internal error" not in nosql.execute("select * from u order by a")


def test_group_by(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{c: x}, {c: y}, {c: x}]")
    groups = json.loads(nosql.execute("select c, count(*) as n from u group by c"))
    assert {g["c"]: g["n"] for g in groups} == {"x": 2, "y": 1}
    assert "can't be combined" in nosql.execute("select * from u group by c")


def test_update_then_count(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{n: a, age: 1}, {n: b, age: 2}]")
    assert "1 record(s) updated" in nosql.execute("update u set age = 5 where n = a")
    assert json.loads(nosql.execute("select * from u where n = a"))[0]["age"] == 5
    assert "contains 2" in nosql.execute("count u")


def test_delete_record_without_field_name(nosql):
    # the old code read the wrong token here and deleted nothing sensible
    nosql.execute("make u")
    nosql.execute("include u [{n: a}, {n: a}, {n: b}]")
    assert "2 record(s) deleted" in nosql.execute("delete from u where n = a")
    assert "contains 1" in nosql.execute("count u")


def test_delete_field_sets_null(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{n: a, age: 3}]")
    nosql.execute("delete age from u where n = a")
    assert json.loads(nosql.execute("select * from u"))[0]["age"] is None


def test_exclude_variants(nosql):
    nosql.execute("make u")
    nosql.execute("include u [{n: a}, {n: b}]")
    assert "Excluded 1" in nosql.execute("exclude from u where n = a")
    assert "No matching" in nosql.execute("exclude from u where n = zzz")
    assert "All records" in nosql.execute("exclude from u")
    assert "excluded" in nosql.execute("exclude u")


def test_empty_command_does_not_crash(nosql):
    # the old code raised IndexError here
    assert nosql.execute("") == ""
    assert nosql.execute("   ;  ") == ""


def test_old_format_file_still_loads(workdir):
    from xdb import Session
    (workdir / "legacy.json").write_text(json.dumps({"u": [{"id": 1, "name": "Ram"}]}))
    s = Session("nosql")
    s.execute("use legacy")
    s.execute("include u [{name: Sita}]")  # ids continue from the highest existing id
    assert json.loads(s.execute("select * from u"))[-1]["id"] == 2


def test_export_files_are_created(nosql, workdir):
    nosql.execute("make u; include u [{n: a}]")
    for fmt in ("csv", "json", "sql"):
        assert "successfully exported" in nosql.execute(f"export t as out_{fmt} in {fmt}")
        assert (workdir / "Downloads" / f"out_{fmt}.{fmt}").exists()

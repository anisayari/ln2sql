import json

from ln2sql.ln2sql import Ln2sql
from ln2sql.query import Condition, From, GroupBy, OrderBy, Query, Select, Where, write_queries


def test_queries_escape_text_and_keep_every_clause(tmpdir):
    output = str(tmpdir.join("output.json"))
    selection = Select()
    selection.add_column("people.name", [])
    selection.add_column("age", ["AVG"])
    name = 'Zoë "Z"\n\\'
    where = Where(Condition("people.name", None, "=", name))
    where.add_condition("OR", Condition("age", None, ">", "20"))
    order = OrderBy()
    order.add_column("people.age", "DESC")
    query = Query(selection, From("people"), where=where, group_by=GroupBy("name"), order_by=order)
    query.print_json(output)
    with open(output, encoding="utf-8") as data:
        result = json.load(data)
    assert result["select"]["columns"][1] == {"column": "age", "type": "AVG"}
    assert result["order_by"] == {"column": "people.age", "order": "DESC"}
    assert result["where"]["conditions"][0]["value"] == name
    assert result["where"]["conditions"][1] == {"operator": "OR"}
    assert result["group_by"] == {"column": "name"}


def test_where_is_private_to_each_query():
    first = Where(Condition("id", None, "=", 1))
    second = Where(Condition("id", None, "=", 2))
    assert first.to_dict()["condition"][0]["value"] == 1
    assert second.to_dict()["condition"][0]["value"] == 2


def test_many_queries_share_one_document(tmpdir):
    output = str(tmpdir.join("output.json"))
    write_queries([Query(_from=From("x")), Query(_from=From("y"))], output)
    with open(output, encoding="utf-8") as data:
        assert [query["from"]["table"] for query in json.load(data)] == ["x", "y"]
    write_queries([], output)
    with open(output, encoding="utf-8") as data:
        assert json.load(data) == []


def test_query_export_round_trip(tmpdir):
    output = str(tmpdir.join("output.json"))
    engine = Ln2sql("database_store/city.sql", "lang_store/english.csv", json_output_path=output)
    sql = engine.get_query("What is the number of the city in this database?")
    assert "COUNT(*)" in sql
    with open(output, encoding="utf-8") as data:
        result = json.load(data)
    assert result["select"] == {"type": "COUNT", "column": "*"}
    assert result["from"] == {"table": "city"}
    assert result["order_by"] == {}

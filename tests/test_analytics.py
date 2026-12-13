"""Generate SQL from local sentences and check the returned rows, including ties and NULLs."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from ln2sql import Ln2sql
from ln2sql.main import main
from ln2sql.parsingException import ParsingException


EMP = """CREATE TABLE `emp` (
  `id` int NOT NULL,
  `name` varchar(32) NOT NULL,
  `dept` varchar(16) NOT NULL,
  `score` int
);"""
TEAM = """CREATE TABLE `team` (
  `code` varchar(16) NOT NULL,
  `label` varchar(16) NOT NULL
);"""
LINK = "ALTER TABLE `emp` ADD FOREIGN KEY (`dept`) REFERENCES `team` (`code`);"


@pytest.fixture
def schema(tmp_path):
    path = tmp_path / "schema.sql"
    path.write_text("\n".join([EMP, TEAM, LINK]), encoding="utf-8")
    return str(path)


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute(EMP)
        connection.execute(TEAM)
        connection.executemany("INSERT INTO team VALUES (?, ?)", [("a", "north"), ("b", "south")])
        connection.executemany("INSERT INTO emp VALUES (?, ?, ?, ?)", [
            (1, "alex", "a", 5), (2, "bob", "a", 5), (3, "alex", "b", 3),
            (4, "cara", "b", 9), (5, "bob", "b", 9), (6, "alex", "a", None),
        ])
        connection.execute("PRAGMA query_only=ON")
        yield connection


@pytest.mark.parametrize("sentence, expected", [
    ("Show minimum score and maximum score and average score of emp", [(3, 9, 6.2)]),
    ("Show average score and sum score and count score of emp", [(6.2, 31, 5)]),
    ("Show minimum and maximum score of emp", [(3, 9)]),
    ("Show sum distinct score of emp", [(17,)]),
    ("How many name of emp", [(6,)]),
    ("How many distinct name of emp", [(3,)]),
    ("Show distinct dept and distinct name of emp ordered by dept ascending and name descending",
     [("a", "bob"), ("a", "alex"), ("b", "cara"), ("b", "bob"), ("b", "alex")]),
    ("Show id of emp ordered by score descending and id ascending",
     [(4,), (5,), (1,), (2,), (3,), (6,)]),
    ("Show id of emp where score > 0 and score < 6 ordered by score desc and id asc", [(1,), (2,), (3,)]),
    ("Show dept and name and count id of emp grouped by dept and name ordered by dept and name",
     [("a", "alex", 2), ("a", "bob", 1), ("b", "alex", 1), ("b", "bob", 1), ("b", "cara", 1)]),
    ("Show dept and average score of emp where average score is greater than 6 grouped by dept",
     [("b", 7.0)]),
    ("Show dept and count distinct name of emp grouped by dept having count distinct name > 2",
     [("b", 3)]),
    ("Show dept and sum distinct score of emp grouped by dept having sum distinct score > 8",
     [("b", 12)]),
    ("Show name and sum score of emp grouped by name having sum score is greater than 10",
     [("bob", 14)]),
    ("Show average score of emp where average score is greater than 5", [(6.2,)]),
    ("Show label and count score of emp where score > 3 grouped by label having count score >= 2 ordered by label",
     [("north", 2), ("south", 2)]),
    ("Show name and count score of emp where count score between 1 and 2 grouped by name ordered by name",
     [("alex", 2), ("bob", 2), ("cara", 1)]),
    ("Show dept and maximum name of emp where maximum name is 'Cara' grouped by dept", [("b", "cara")]),
    ("Show dept and sum score of emp where sum score is less than 15 or sum score > 20 grouped by dept ordered by dept",
     [("a", 10), ("b", 21)]),
])
def test_query_results(schema, db, sentence, expected):
    sql = Ln2sql(schema, "lang_store/english.csv").get_query(sentence)
    assert db.execute(sql).fetchall() == expected


@pytest.mark.parametrize("comparison, expected", [
    ("score>=5.5", [4, 5]),
    ("score<=5", [1, 2, 3]),
    ("score<>5", [3, 4, 5]),
    ("score != 9", [1, 2, 3]),
    ("score between 3,5 and 8,5", [1, 2]),
    ("score is less than 5,5", [1, 2, 3]),
    ("score is less than or equal to 5", [1, 2, 3]),
    ("score is greater than or equal to 9", [4, 5]),
    ("score is not greater than or equal to 5", [3]),
    ("score>=9 or score<=3", [3, 4, 5]),
])
def test_inclusive_and_symbolic_comparisons(schema, db, comparison, expected):
    engine = Ln2sql(schema, "lang_store/english.csv")
    sql = engine.get_query("Show id of emp where " + comparison + " ordered by id")
    assert [row[0] for row in db.execute(sql)] == expected


@pytest.mark.parametrize("comparison, expected", [
    ("score est inférieur à 5,5", [1, 2, 3]),
    ("score est supérieur ou égal à 5", [1, 2, 4, 5]),
    ("score est plus grand que 4 et id est 1", [1]),
])
def test_french_decimal_and_comparisons(schema, db, comparison, expected):
    engine = Ln2sql(schema, "lang_store/french.csv", stopwords_path="stopwords/french.txt")
    sql = engine.get_query("Montre id de emp dont " + comparison + " ordonné par id")
    assert [row[0] for row in db.execute(sql)] == expected


def test_cli_sql_and_json_describe_the_same_groups(schema, db, tmp_path, capsys):
    output = tmp_path / "query.json"
    sentence = ("Show dept and name and sum score of emp where score >= 5 "
                "grouped by dept and name having sum score > 5 ordered by dept asc and name desc")
    main(["-d", schema, "-l", "lang_store/english.csv", "-i", sentence, "-j", str(output),
          "-s", "stopwords/english.txt"])
    sql = capsys.readouterr().out
    assert db.execute(sql).fetchall() == [("b", "cara", 9), ("b", "bob", 9)]
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["group_by"] == {"columns": [{"column": "dept"}, {"column": "name"}]}
    assert result["where"]["condition"] == [{"column": "score", "operator": ">=", "value": "'5'"}]
    assert result["having"]["condition"] == [
        {"column": "score", "type": "SUM", "operator": ">", "value": "5"}
    ]
    assert [item["order"] for item in result["order_by"]["columns"]] == ["ASC", "DESC"]


@pytest.mark.parametrize("question", [
    "Show id of emp where score > 3 or",
    "Show id of emp where score >> 3",
    "Show id of emp where score > 3 and unknown is 4",
    "Show id of emp where unknown is 4",
    "Show id of emp where average score > 3",
    "Show average score of emp where score > 3 or average score > 7",
    "Show average score of emp where average score is high",
    "Show name of emp grouped by",
    "Show id of emp ordered by",
    "Show name and average score of emp grouped by name having",
])
def test_invalid_or_ambiguous_clauses_leave_export_intact(schema, tmp_path, question):
    output = tmp_path / "query.json"
    output.write_text("previous", encoding="utf-8")
    engine = Ln2sql(schema, "lang_store/english.csv", json_output_path=output)
    with pytest.raises(ParsingException):
        engine.get_query(question)
    assert output.read_text(encoding="utf-8") == "previous"


def test_count_keyword_is_not_a_substring(schema):
    sql = Ln2sql(schema, "lang_store/english.csv").get_query("Show account information for emp")
    assert "SELECT *" in sql


def test_cli_cannot_replace_input_dump_with_json(schema, tmp_path, monkeypatch, capsys):
    source = Path(schema)
    previous = source.read_bytes()
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["-d", schema, "-l", "lang_store/english.csv", "-i", "Show score of emp", "-j", source.name])
    assert exc.value.code == 2
    assert "separate from input" in capsys.readouterr().err
    assert source.read_bytes() == previous


def test_output_rechecked_after_path_changes(schema, tmp_path):
    words = tmp_path / "words.txt"
    words.write_text("from", encoding="utf-8")
    engine = Ln2sql(schema, "lang_store/english.csv", stopwords_path=words)
    engine.json_output_path = words
    with pytest.raises(ParsingException, match="separate"):
        engine.get_query("Show name of emp")
    assert words.read_text(encoding="utf-8") == "from"


@pytest.mark.parametrize("predicate, expected", [
    ("score is null", [6]),
    ("score is not NULL", [1, 2, 3, 4, 5]),
    ("score = null or score < 5", [3, 6]),
    ("score != null and name is alex", [1, 3]),
    ("score <> null and score between 3 and 5", [1, 2, 3]),
    ("score is 'null'", []),
])
def test_null_predicate_results(schema, db, predicate, expected):
    engine = Ln2sql(schema, "lang_store/english.csv", stopwords_path="stopwords/english.txt")
    sql = engine.get_query("Show id of emp where " + predicate + " ordered by id")
    assert db.execute(sql).fetchall() == [(identifier,) for identifier in expected]


@pytest.mark.parametrize("predicate, operator, value, expected", [
    ("est null", "IS", None, [(6,)]),
    ("n'est pas null", "IS NOT", None, [(1,), (2,), (3,), (4,), (5,)]),
    ("est 'null'", "=", "'null'", []),
])
def test_null_json_and_french_predicate(schema, db, tmp_path, predicate, operator, value, expected):
    output = tmp_path / "query.json"
    engine = Ln2sql(schema, "lang_store/french.csv", json_output_path=output)
    sql = engine.get_query("Montre id de emp dont score " + predicate + " ordonné par id")
    assert db.execute(sql).fetchall() == expected
    assert json.loads(output.read_text())["where"]["condition"] == [
        {"column": "score", "operator": operator, "value": value}
    ]


def test_null_aggregate_can_match_a_group_with_no_measured_score(schema, db, tmp_path):
    output = tmp_path / "query.json"
    engine = Ln2sql(schema, "lang_store/english.csv", json_output_path=output)
    sql = engine.get_query("Show id and average score of emp grouped by id having average score is null")
    assert db.execute(sql).fetchall() == [(6, None)]
    assert json.loads(output.read_text())["having"]["condition"] == [
        {"column": "score", "type": "AVG", "operator": "IS", "value": None}
    ]


@pytest.mark.parametrize("predicate", ["score > null", "score between null and 5",
                                       "score between 1 and null", "name like null"])
def test_null_is_not_a_range_bound_or_pattern(schema, tmp_path, predicate):
    output = tmp_path / "query.json"
    output.write_text("previous")
    engine = Ln2sql(schema, "lang_store/english.csv", json_output_path=output)
    with pytest.raises(ParsingException, match="NULL"):
        engine.get_query("Show id of emp where " + predicate)
    assert output.read_text() == "previous"


def test_literal_null_does_not_match_missing_text(schema):
    engine = Ln2sql(schema, "lang_store/english.csv")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("CREATE TABLE emp(id INTEGER, name TEXT)")
        connection.executemany("INSERT INTO emp VALUES (?, ?)", [(1, "null"), (2, None), (3, "")])
        connection.execute("PRAGMA query_only=ON")
        for predicate, expected in [("is null", [(2,)]), ("is 'null'", [(1,)]),
                                    ("is not null", [(1,), (3,)])]:
            sql = engine.get_query("Show id of emp where name " + predicate + " ordered by id")
            assert connection.execute(sql).fetchall() == expected


@pytest.mark.parametrize("operation, expected", [
    ("average score", [("b", 7.0), ("a", 5.0)]),
    ("sum score", [("b", 21), ("a", 10)]),
    ("count score", [("b", 3), ("a", 2)]),
    ("count distinct name", [("b", 3), ("a", 2)]),
    ("maximum score", [("b", 9), ("a", 5)]),
    ("minimum score", [("a", 5), ("b", 3)]),
])
def test_order_by_aggregate_uses_each_group_result(schema, db, operation, expected):
    engine = Ln2sql(schema, "lang_store/english.csv", stopwords_path="stopwords/english.txt")
    sql = engine.get_query(f"Show dept and {operation} of emp grouped by dept ordered by {operation} desc")
    assert db.execute(sql).fetchall() == expected


def test_repeated_sort_column_keeps_each_operation_and_direction(schema, db, tmp_path):
    output = tmp_path / "query.json"
    engine = Ln2sql(schema, "lang_store/english.csv", json_output_path=output)
    sql = engine.get_query(
        "Show name and count score and average score of emp grouped by name "
        "ordered by count score descending and average score descending and name ascending"
    )
    assert db.execute(sql).fetchall() == [("bob", 2, 7.0), ("alex", 2, 4.0), ("cara", 1, 9.0)]
    assert json.loads(output.read_text())["order_by"]["columns"] == [
        {"column": "emp.score", "order": "DESC", "type": "COUNT"},
        {"column": "emp.score", "order": "DESC", "type": "AVG"},
        {"column": "emp.name", "order": "ASC"},
    ]


def test_french_order_by_distinct_aggregate_with_join(schema, db, tmp_path):
    output = tmp_path / "query.json"
    engine = Ln2sql(schema, "lang_store/french.csv", json_output_path=output,
                    stopwords_path="stopwords/french.txt")
    sql = engine.get_query(
        "Montre label et nombre distinct name de emp groupé par label ordonné par nombre distinct name décroissant"
    )
    assert db.execute(sql).fetchall() == [("south", 3), ("north", 2)]
    assert json.loads(output.read_text())["order_by"] == {
        "column": "emp.name", "type": "COUNT DISTINCT", "order": "DESC"
    }


def test_order_by_aggregate_needs_grouping_or_aggregate_selection(schema, tmp_path):
    output = tmp_path / "query.json"
    output.write_text("previous")
    engine = Ln2sql(schema, "lang_store/english.csv", json_output_path=output)
    with pytest.raises(ParsingException):
        engine.get_query("Show name of emp ordered by average score")
    assert output.read_text() == "previous"

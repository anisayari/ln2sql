from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3

import pytest

from ln2sql import Ln2sql
from ln2sql.main import main
from ln2sql.parsingException import ParsingException
from ln2sql.query import From, Query, write_queries


def english(output=None):
    return Ln2sql("database_store/city.sql", "lang_store/english.csv", json_output_path=output)


def result_ids(sentence):
    sql = english().get_query("Show id of emp where " + sentence)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE emp(id INTEGER, name TEXT, score REAL)")
        db.executemany("INSERT INTO emp VALUES (?, ?, ?)", [
            (1, "o'brien", -2.5), (2, "city is order", 0), (3, "hill and valley", 3),
            (4, "alpha", 8.5), (5, "beta", 12),
        ])
        db.execute("PRAGMA query_only=ON")
        return sorted(row[0] for row in db.execute(sql))


@pytest.mark.parametrize("condition,expected", [
    ("score between -2.5 and 8.5", [1, 2, 3, 4]),
    ("score is not between 0 and 8.5", [1, 5]),
    ("score between 0 and 3 or score between 12 and 13", [2, 3, 5]),
    ("score is greater than 8.5 or id is greater than 3", [4, 5]),
    ("score is not greater than 3", [1, 2, 3]),
    ("score is not less than 3", [3, 4, 5]),
    ("score between 0 and 3 and name is 'Hill and Valley'", [3]),
    ("name is O'Brien", [1]),
    ("name is 'O''Brien'", [1]),
    ('name is "City is Order"', [2]),
    ("name not like a", [1, 2]),
])
def test_predicate_results(condition, expected):
    assert result_ids(condition) == expected


def test_french_between_with_following_condition_and_json(tmp_path):
    output = tmp_path / "query.json"
    engine = Ln2sql("database_store/hotel.sql", "lang_store/french.csv", json_output_path=output)
    sql = engine.get_query("Montre le client dont age est entre 18 et 35 et nom est Martin")
    assert "client.age BETWEEN '18' AND '35'" in sql
    conditions = json.loads(output.read_text(encoding="utf-8"))["where"]["conditions"]
    assert conditions[0]["value"] == ["'18'", "'35'"]
    assert conditions[1] == {"operator": "AND"}
    assert conditions[2]["value"] == "'martin'"


@pytest.mark.parametrize("condition", ["score between", "score between 4", "score between 4 and",
                                      "score between 4 or 9", "name is", "name is 'broken"])
def test_missing_values_never_replace_a_valid_export(tmp_path, condition):
    output = tmp_path / "query.json"
    output.write_text("previous")
    with pytest.raises(ParsingException):
        english(output).get_query("Show emp where " + condition)
    assert output.read_text() == "previous"


def test_failed_replace_and_parallel_writers_leave_complete_json(tmp_path, monkeypatch):
    output = tmp_path / "query.json"
    output.write_text("previous")

    def fail(_source, _target):
        raise OSError("Storage unavailable")

    with monkeypatch.context() as context:
        context.setattr("ln2sql.query.os.replace", fail)
        with pytest.raises(OSError):
            write_queries([], output)
    assert output.read_text() == "previous"
    assert list(tmp_path.iterdir()) == [output]

    def export(name):
        write_queries([Query(_from=From(name))], output)
        return json.loads(output.read_text())["from"]["table"]

    names = ["table_" + str(i) for i in range(16)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert set(pool.map(export, names)) <= set(names)
    assert list(tmp_path.iterdir()) == [output]


def test_cli_reports_incomplete_ranges_without_a_traceback(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["-d", "database_store/city.sql", "-l", "lang_store/english.csv",
              "-i", "Show emp where score between 2"])
    assert exc.value.code == 2
    assert "BETWEEN needs two values" in capsys.readouterr().err


def test_optional_stopwords_keep_keywords_and_quoted_values():
    engine = Ln2sql("database_store/city.sql", "lang_store/english.csv",
                    stopwords_path="stopwords/english.txt")
    sql = engine.get_query("Show EMP where score is between 3 and 8 or name is 'To be or not to be'")
    assert "emp.score BETWEEN '3' AND '8'" in sql
    assert "OR emp.name = 'to be or not to be'" in sql
    french = Ln2sql("database_store/hotel.sql", "lang_store/french.csv",
                    stopwords_path="stopwords/french.txt")
    sql = french.get_query("Montre le client dont age est entre 18 et 35 et nom est Martin")
    assert "client.age BETWEEN '18' AND '35'" in sql
    assert "AND client.nom = 'martin'" in sql

import pandas as pd

from tools.structured_profile import _suggest_queries


def test_suggest_queries_accepts_pandas_index():
    queries = _suggest_queries(pd.Index(["name", "age"]))

    assert queries == [
        "SELECT COUNT(*) AS row_count FROM data",
        "SELECT name, age FROM data LIMIT 20",
        "SELECT * FROM data LIMIT 20",
    ]

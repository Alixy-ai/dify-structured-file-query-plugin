import io

import duckdb
import pandas as pd

from tools.duckdb_rel import (
    profile_relation,
    query_relation,
    relation_from_bytes,
)


def test_query_relation_truncates_to_max_rows():
    csv_bytes = b"a,b\n1,2\n3,4\n5,6\n"
    con = duckdb.connect(":memory:")
    try:
        rel = relation_from_bytes(con, csv_bytes, file_type="csv")
        rel.create_view("data")
        result_df, meta = query_relation(con, "SELECT * FROM data ORDER BY a", max_rows=2, enforce_select=True)
    finally:
        con.close()

    assert isinstance(result_df, pd.DataFrame)
    assert meta["truncated"] is True
    assert meta["returned_rows"] == 2
    assert result_df["a"].tolist() == [1, 3]


def test_profile_relation_row_count_and_nullable_are_exact():
    csv_bytes = b"a,b\n1,x\n, y\n3,\n"
    con = duckdb.connect(":memory:")
    try:
        rel = relation_from_bytes(con, csv_bytes, file_type="csv")
        rel.create_view("data")
        payload = profile_relation(con, sample_rows=2, compute_nullability=True)
    finally:
        con.close()

    assert payload["row_count"] == 3
    assert len(payload["sample"]) == 2

    cols = {c["name"]: c for c in payload["columns"]}
    assert cols["a"]["nullable"] is True
    assert cols["b"]["nullable"] is True


def test_profile_relation_handles_many_rows_quickly():
    # Keep this modest to avoid slow CI; validates correctness on larger input.
    n = 50_000
    out = io.StringIO()
    out.write("a,b\n")
    for i in range(n):
        out.write(f"{i},{i%10}\n")
    csv_bytes = out.getvalue().encode("utf-8")

    con = duckdb.connect(":memory:")
    try:
        rel = relation_from_bytes(con, csv_bytes, file_type="csv")
        rel.create_view("data")
        payload = profile_relation(con, sample_rows=5, compute_nullability=False)
    finally:
        con.close()

    assert payload["row_count"] == n
    assert len(payload["sample"]) == 5


def test_relation_from_bytes_handles_semicolon_delimited_csv():
    csv_bytes = b"a;b\n1;2\n3;4\n"
    con = duckdb.connect(":memory:")
    try:
        rel = relation_from_bytes(con, csv_bytes, file_type="csv")
        result = rel.fetchall()
    finally:
        con.close()

    assert rel.columns == ["a", "b"]
    assert result == [(1, 2), (3, 4)]

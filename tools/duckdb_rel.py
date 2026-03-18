from __future__ import annotations

import io
from typing import Any

import duckdb
import pandas as pd


def relation_from_bytes(
    con: duckdb.DuckDBPyConnection,
    content_bytes: bytes,
    *,
    file_type: str,
    delimiter: str | None = None,
    json_lines: bool | None = None,
) -> duckdb.DuckDBPyRelation:
    file_type = (file_type or "csv").strip().lower()
    buf = io.BytesIO(content_bytes)

    if file_type == "csv":
        if delimiter is not None:
            return con.read_csv(buf, delimiter=delimiter)
        return con.read_csv(buf)

    if file_type == "tsv":
        delim = delimiter if delimiter is not None else "\t"
        return con.read_csv(buf, delimiter=delim)

    if file_type == "parquet":
        return con.read_parquet(buf)

    if file_type in {"json", "jsonl"}:
        lines = file_type == "jsonl" if json_lines is None else bool(json_lines)
        return con.read_json(buf, lines=lines)

    raise ValueError(f"Unsupported file_type '{file_type}'.")


def profile_relation(
    con: duckdb.DuckDBPyConnection,
    *,
    table_name: str = "data",
    sample_rows: int = 20,
    compute_nullability: bool = True,
    max_nullability_columns: int = 100,
) -> dict[str, Any]:
    if sample_rows < 1:
        raise ValueError("sample_rows must be >= 1")

    row_count = int(con.execute(f"SELECT COUNT(*) FROM {quote_ident(table_name)}").fetchone()[0])
    sample_df = con.execute(f"SELECT * FROM {quote_ident(table_name)} LIMIT {int(sample_rows)}").fetchdf()
    sample = sample_df.where(pd.notnull(sample_df), None).to_dict(orient="records")

    desc = con.execute(f"DESCRIBE SELECT * FROM {quote_ident(table_name)}").fetchdf()
    # DuckDB returns columns like: column_name, column_type, null, key, default, extra (varies)
    col_name_key = "column_name" if "column_name" in desc.columns else desc.columns[0]
    col_type_key = "column_type" if "column_type" in desc.columns else desc.columns[1]

    column_names = [str(v) for v in desc[col_name_key].tolist()]
    column_types = [str(v) for v in desc[col_type_key].tolist()]

    nullable_map: dict[str, bool | None] = {name: None for name in column_names}
    if compute_nullability and column_names:
        limited_cols = column_names[: max_nullability_columns]
        parts = ["COUNT(*) AS __n"]
        for c in limited_cols:
            parts.append(f"COUNT({quote_ident(c)}) AS {quote_ident('__c__' + c)}")
        q = f"SELECT {', '.join(parts)} FROM {quote_ident(table_name)}"
        row = con.execute(q).fetchdf().iloc[0].to_dict()
        n = int(row["__n"])
        for c in limited_cols:
            non_null = int(row["__c__" + c])
            nullable_map[c] = non_null < n

    columns = []
    for name, typ in zip(column_names, column_types, strict=False):
        example = None
        if sample:
            example = sample[0].get(name)
        columns.append({"name": name, "dtype": typ, "nullable": nullable_map.get(name), "example": example})

    return {
        "table_name": table_name,
        "row_count": row_count,
        "columns": columns,
        "sample": sample,
    }


def query_relation(
    con: duckdb.DuckDBPyConnection,
    sql_query: str,
    *,
    max_rows: int,
    enforce_select: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if enforce_select:
        assert_safe_select_query(sql_query)

    max_rows = int(max_rows)
    if max_rows < 1:
        raise ValueError("max_rows must be >= 1")

    limited_sql = f"SELECT * FROM ({sql_query}) AS _q LIMIT {max_rows + 1}"
    result_df = con.execute(limited_sql).fetchdf()
    truncated = len(result_df) > max_rows
    if truncated:
        result_df = result_df.head(max_rows)

    meta = {"returned_rows": int(len(result_df)), "max_rows": max_rows, "truncated": truncated}
    return result_df, meta


def assert_safe_select_query(sql: str) -> None:
    s = (sql or "").strip()
    if not s:
        raise ValueError("SQL query cannot be empty.")
    if ";" in s.rstrip(";"):
        raise ValueError("Only a single SQL statement is allowed.")

    lowered = s.lstrip().lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise ValueError("Only SELECT/CTE queries are allowed.")

    forbidden = [
        "attach ",
        "detach ",
        "copy ",
        "create ",
        "drop ",
        "alter ",
        "insert ",
        "update ",
        "delete ",
        "truncate ",
        "call ",
        "install ",
        "load ",
        "pragma ",
        "set ",
        "export ",
        "import ",
    ]
    lowered_no_ws = " ".join(lowered.split())
    for kw in forbidden:
        if kw in lowered_no_ws:
            raise ValueError("Unsafe SQL detected; only read-only SELECT queries are permitted.")


def quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'

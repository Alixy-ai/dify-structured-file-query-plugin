from __future__ import annotations

from collections.abc import Generator
from typing import Any, Optional

import duckdb
import pandas as pd
from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.duckdb_rel import assert_safe_select_query, query_relation, relation_from_bytes
from tools.structured_loader import (
    LoadedTable,
    StructuredFileError,
    load_content_from_upload_or_url,
    load_table_from_upload_or_url,
)


class StructuredSqlQueryTool(Tool):
    """
    Executes SQL against a structured file registered as DuckDB table `data`.
    Supports uploaded files or public HTTPS URLs. Includes safety defaults (row limiting + query allowlist).
    """

    def _invoke(
        self,
        tool_parameters: dict[str, Any],
        user_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        app_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> Generator[ToolInvokeMessage]:
        file_url: str | None = (tool_parameters.get("file_url") or "").strip() or None
        file_ref: str | None = (tool_parameters.get("file_ref") or "").strip() or None

        sql_query: str = (tool_parameters.get("sql_query") or "").strip()
        if not sql_query:
            sql_query = (tool_parameters.get("sql") or "").strip()
        output_format: str = (tool_parameters.get("output_format") or "markdown").strip().lower()

        file_type: str = (tool_parameters.get("file_type") or "auto").strip().lower()
        sheet_name: str | None = (tool_parameters.get("sheet_name") or "").strip() or None
        sheet_index = tool_parameters.get("sheet_index")
        json_lines = tool_parameters.get("json_lines")

        max_rows = int(tool_parameters.get("max_rows") or 200)
        max_download_mb = float(tool_parameters.get("max_download_mb") or 20)
        enforce_select = str(tool_parameters.get("enforce_select") or "true").strip().lower() in {"1", "true", "yes"}

        if not sql_query:
            raise ValueError("SQL query cannot be empty.")
        if output_format not in {"json", "markdown"}:
            raise ValueError("output_format must be 'json' or 'markdown'.")
        if max_rows < 1 or max_rows > 5000:
            raise ValueError("'max_rows' must be between 1 and 5000.")
        if max_download_mb <= 0 or max_download_mb > 200:
            raise ValueError("'max_download_mb' must be between 0 and 200.")

        if sheet_index is not None:
            sheet_index = int(sheet_index)
        if json_lines is not None:
            json_lines = str(json_lines).strip().lower() in {"1", "true", "yes"}

        if enforce_select:
            assert_safe_select_query(sql_query)

        try:
            loaded_content = load_content_from_upload_or_url(
                uploaded_file=None,
                file_url=file_url,
                file_ref=file_ref,
                file_type=file_type,
                conversation_id=(conversation_id or user_id),
                max_bytes=int(max_download_mb * 1024 * 1024),
            )
        except StructuredFileError as e:
            yield self.create_json_message({"error": {"code": e.code, "message": str(e)}})
            return

        con = duckdb.connect(":memory:")
        try:
            if loaded_content.file_type == "excel":
                loaded_table: LoadedTable = load_table_from_upload_or_url(
                    uploaded_file=None,
                    file_url=None,
                    file_ref=loaded_content.meta.get("file_ref"),
                    file_type=file_type,
                    sheet_name=sheet_name,
                    sheet_index=sheet_index,
                    json_lines=json_lines,
                    conversation_id=(conversation_id or user_id),
                    max_bytes=int(max_download_mb * 1024 * 1024),
                )
                con.register("data", loaded_table.df)
            else:
                rel = relation_from_bytes(
                    con,
                    loaded_content.content_bytes,
                    file_type=loaded_content.file_type,
                    json_lines=json_lines,
                )
                rel.create_view("data")

            result_df, qmeta = query_relation(con, sql_query, max_rows=max_rows, enforce_select=False)
        finally:
            con.close()

        truncated = bool(qmeta.get("truncated"))

        if output_format == "json":
            records = result_df.where(pd.notnull(result_df), None).to_dict(orient="records")
            yield self.create_json_message(
                {
                    "result": records,
                    "meta": {
                        "table_name": "data",
                        "returned_rows": int(len(records)),
                        "max_rows": max_rows,
                        "truncated": truncated,
                        "source": (loaded_table.meta if loaded_content.file_type == "excel" else loaded_content.meta),
                    },
                    "file_ref": (loaded_table.meta.get("file_ref") if loaded_content.file_type == "excel" else loaded_content.meta.get("file_ref")),
                }
            )
        else:
            markdown = _to_markdown_table(result_df, truncated=truncated, max_rows=max_rows)
            yield self.create_text_message(markdown)


def _to_markdown_table(df: pd.DataFrame, *, truncated: bool, max_rows: int) -> str:
    if df.empty:
        return "_No results returned._"

    headers = "| " + " | ".join(str(col) for col in df.columns) + " |"
    separator = "| " + " | ".join("---" for _ in df.columns) + " |"
    rows = "\n".join("| " + " | ".join(_format_cell(cell) for cell in row) + " |" for row in df.values)
    body = "\n".join([headers, separator, rows])
    if truncated:
        return f"_Showing first {max_rows} rows._\n\n{body}"
    return body


def _format_cell(value: Any) -> str:
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass

    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    if len(text) > 200:
        text = text[:197] + "..."
    return text.replace("|", "\\|")

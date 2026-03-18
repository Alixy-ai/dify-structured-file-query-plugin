from __future__ import annotations

from collections.abc import Generator
from typing import Any, Optional

import duckdb
import pandas as pd
from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.duckdb_rel import profile_relation, relation_from_bytes
from tools.structured_loader import (
    LoadedTable,
    StructuredFileError,
    load_content_from_upload_or_url,
    load_table_from_upload_or_url,
)


class StructuredProfileTool(Tool):
    """
    Profiles an uploaded structured file (CSV/TSV/Excel/Parquet/JSON/JSONL) to help LLMs write correct SQL.
    Returns schema, row count, samples, and suggested queries. All processing is in-memory.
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

        file_type: str = (tool_parameters.get("file_type") or "auto").strip().lower()
        sheet_name: str | None = (tool_parameters.get("sheet_name") or "").strip() or None
        sheet_index = tool_parameters.get("sheet_index")
        json_lines = tool_parameters.get("json_lines")
        sample_rows = int(tool_parameters.get("sample_rows") or 20)
        max_download_mb = float(tool_parameters.get("max_download_mb") or 20)

        if sample_rows < 1 or sample_rows > 200:
            raise ValueError("'sample_rows' must be between 1 and 200.")
        if max_download_mb <= 0 or max_download_mb > 200:
            raise ValueError("'max_download_mb' must be between 0 and 200.")

        if sheet_index is not None:
            sheet_index = int(sheet_index)

        if json_lines is not None:
            json_lines = str(json_lines).strip().lower() in {"1", "true", "yes"}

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

        if loaded_content.file_type == "excel":
            try:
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
            except StructuredFileError as e:
                yield self.create_json_message({"error": {"code": e.code, "message": str(e)}})
                return

            df = loaded_table.df
            row_count = int(len(df))
            sample_df = df.head(sample_rows)
            sample = sample_df.where(pd.notnull(sample_df), None).to_dict(orient="records")

            columns = []
            for col in df.columns:
                series = df[col]
                example = None
                try:
                    non_null = series.dropna()
                    if len(non_null) > 0:
                        example = _json_safe_value(non_null.iloc[0])
                except Exception:
                    example = None
                columns.append(
                    {
                        "name": str(col),
                        "dtype": str(series.dtype),
                        "nullable": bool(series.isna().any()),
                        "example": example,
                    }
                )

            payload = {
                "table_name": "data",
                "row_count": row_count,
                "columns": columns,
                "sample": sample,
                "suggested_queries": _suggest_queries(df.columns),
                "file_ref": loaded_table.meta.get("file_ref"),
                "meta": loaded_table.meta,
            }
            yield self.create_json_message(payload)
            return

        con = duckdb.connect(":memory:")
        try:
            rel = relation_from_bytes(
                con,
                loaded_content.content_bytes,
                file_type=loaded_content.file_type,
                json_lines=json_lines,
            )
            rel.create_view("data")

            payload = profile_relation(con, sample_rows=sample_rows, compute_nullability=True)
        finally:
            con.close()

        payload["suggested_queries"] = _suggest_queries([c["name"] for c in payload.get("columns", [])])
        payload["file_ref"] = loaded_content.meta.get("file_ref")
        payload["meta"] = loaded_content.meta
        yield self.create_json_message(payload)


def _json_safe_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    return str(value)


def _suggest_queries(columns: Any) -> list[str]:
    cols = [str(c) for c in ([] if columns is None else columns)]
    first_cols = ", ".join(cols[:5]) if cols else "*"
    return [
        "SELECT COUNT(*) AS row_count FROM data",
        f"SELECT {first_cols} FROM data LIMIT 20",
        "SELECT * FROM data LIMIT 20",
    ]

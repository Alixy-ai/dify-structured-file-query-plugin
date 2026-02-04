from collections.abc import Generator
from typing import Any, Optional
import io

import pandas as pd
import duckdb
from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.duckdb_rel import assert_safe_select_query, query_relation
from tools.structured_loader import StructuredFileError, load_content_from_upload_or_url


class CSVSqlQueryTool(Tool):
    """
    A Dify tool that executes SQL on an uploaded CSV and returns results in either JSON or Markdown format.
    Uses DuckDB for fast in-memory querying (no disk I/O).
    """

    def _invoke(
        self,
        tool_parameters: dict[str, Any],
        user_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        app_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> Generator[ToolInvokeMessage]:
        # 获取参数
        file_url: str | None = (tool_parameters.get("file_url") or "").strip() or None
        file_ref: str | None = (tool_parameters.get("file_ref") or "").strip() or None
        sql_query: str = tool_parameters.get("sql_query", "").strip()
        output_format: str = (tool_parameters.get("output_format") or "markdown").lower()
        max_rows = int(tool_parameters.get("max_rows") or 200)
        enforce_select = str(tool_parameters.get("enforce_select") or "true").strip().lower() in {"1", "true", "yes"}

        if enforce_select:
            assert_safe_select_query(sql_query)
        if max_rows < 1 or max_rows > 5000:
            raise ValueError("'max_rows' must be between 1 and 5000.")

        if not sql_query:
            raise ValueError("SQL query cannot be empty.")

        try:
            loaded = load_content_from_upload_or_url(
                uploaded_file=None,
                file_url=file_url,
                file_ref=file_ref,
                file_type="csv",
                conversation_id=(conversation_id or user_id),
            )
        except StructuredFileError as e:
            yield self.create_json_message({"error": {"code": e.code, "message": str(e)}})
            return

        con = duckdb.connect(":memory:")
        try:
            rel = con.read_csv(io.BytesIO(loaded.content_bytes), delimiter=",")
            rel.create_view("data")
            result_df, qmeta = query_relation(con, sql_query, max_rows=max_rows, enforce_select=False)
        finally:
            con.close()

        # 根据 format 返回不同格式
        if output_format == "json":
            # 转换 NaN/NaT 等为 None，确保 JSON 兼容
            records = result_df.where(pd.notnull(result_df), None).to_dict(orient="records")
            yield self.create_json_message(
                {
                    "result": records,
                    "meta": {
                        "returned_rows": int(len(records)),
                        "max_rows": max_rows,
                        "truncated": bool(qmeta.get("truncated")),
                        "source": loaded.meta,
                    },
                    "file_ref": loaded.meta.get("file_ref"),
                }
            )
        else:  # 默认 markdown
            if result_df.empty:
                markdown = "_No results returned._"
            else:
                # 构建 Markdown 表格
                headers = "| " + " | ".join(str(col) for col in result_df.columns) + " |"
                separator = "| " + " | ".join("---" for _ in result_df.columns) + " |"
                rows = "\n".join(
                    "| " + " | ".join(_format_cell(cell) for cell in row) + " |"
                    for row in result_df.values
                )
                markdown = "\n".join([headers, separator, rows])
                if bool(qmeta.get("truncated")):
                    markdown = f"_Showing first {max_rows} rows._\n\n{markdown}"
            yield self.create_text_message(markdown)


def _format_cell(value) -> str:
    """将单元格值安全转为字符串，处理 None、NaN 等"""
    if pd.isna(value):
        return ""
    elif isinstance(value, (int, float)):
        # 避免科学计数法，保留合理精度
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    else:
        return str(value).replace("|", "\\|")  # 转义管道符防止破坏表格

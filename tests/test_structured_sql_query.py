import pandas as pd

from tools.structured_loader import LoadedContent, LoadedTable
from tools.structured_sql_query import StructuredSqlQueryTool
import tools.structured_sql_query as structured_sql_query_module


def test_structured_sql_query_accepts_sql_alias(monkeypatch):
    tool = StructuredSqlQueryTool.__new__(StructuredSqlQueryTool)
    tool.create_json_message = lambda payload: payload
    tool.create_text_message = lambda text: text

    monkeypatch.setattr(
        structured_sql_query_module,
        "load_content_from_upload_or_url",
        lambda **kwargs: LoadedContent(
            content_bytes=b"",
            file_type="excel",
            meta={"file_ref": "sha256:test"},
        ),
    )
    monkeypatch.setattr(
        structured_sql_query_module,
        "load_table_from_upload_or_url",
        lambda **kwargs: LoadedTable(
            df=pd.DataFrame({"Associated Cases": ["A", "A", "B"]}),
            meta={"file_ref": "sha256:test"},
        ),
    )

    messages = list(
        tool._invoke(
            {
                "file_type": "xlsx",
                "file_url": "http://example.com/file-preview",
                "sql": 'SELECT COUNT(DISTINCT "Associated Cases") AS unique_cases FROM data',
                "output_format": "json",
            }
        )
    )

    assert messages == [
        {
            "result": [{"unique_cases": 2}],
            "meta": {
                "table_name": "data",
                "returned_rows": 1,
                "max_rows": 200,
                "truncated": False,
                "source": {"file_ref": "sha256:test"},
            },
            "file_ref": "sha256:test",
        }
    ]

# Dify-Structured-File-Query-Plugin

A smart and efficient tool that lets you run SQL queries directly on structured files via HTTP/HTTPS URLs—and get results as structured JSON or clean Markdown tables.

## Overview

While Dify offers many database query plugins, they often require pre-configured database credentials (host, username, password, etc.), making it impractical for ad-hoc analysis of user-provided tabular data.

This plugin fills a critical gap: it enables zero-setup SQL querying on common structured files—no database, no credentials, no infrastructure. Provide a URL, write a query, and get instant results.

Perfect for analysts, product teams, or anyone who needs to explore or transform tabular data within a Dify workflow—without leaving the chat interface.

## Available Tools

### 1. CSV SQL Query Executor

Executes a SQL query on a CSV file (URL or file_ref) and returns formatted results.

**Parameters:**

- **file_url** / **file_ref**: Provide a HTTP/HTTPS URL or reuse `file_ref` returned by `structured_profile`
- **sql_query** (required): A SQL query string  
  - The virtual table name is **`data`**  
  - Example: `SELECT name, salary FROM data WHERE department = 'Engineering' ORDER BY salary DESC LIMIT 10`
- **output_format** (optional): Output format  
  - `json` → Returns a JSON object with a `result` array (ideal for downstream logic)  
  - `markdown` → Returns a formatted Markdown table (ideal for chat UI)  
  - Default: `markdown`

### 2. Structured File Profile (Recommended first step)

Profiles a structured file (URL or file_ref) and returns schema + sample rows, so the LLM can write correct SQL.

Supported types: `csv`, `tsv`, `excel` (`.xlsx/.xls`, sheet by name or index), `parquet`, `json`, `jsonl`.

### 3. Structured SQL Query

Runs a read-only SQL query against the structured file registered as DuckDB table `data`.

Includes safety defaults:
- SELECT/CTE only (configurable)
- Row limit + truncation metadata
- HTTP/HTTPS URL download support (no auth headers)

## Examples

### A) HTTP/HTTPS URL (no auth)

1) Profile first to get schema + sample:

Tool: `structured_profile`
- `file_url`: `https://example.com/data.csv`
- `file_type`: `auto`
- `sample_rows`: `20`

2) Then query with SQL (recommended: reuse `file_ref` from the profile result to avoid downloading twice):

Tool: `structured_sql_query`
- `file_ref`: `<file_ref from structured_profile result>`
- `sql_query`: `SELECT * FROM data LIMIT 10`
- `output_format`: `markdown`
- `max_rows`: `200`

> Note: **HTTP/HTTPS** URLs are supported. Auth headers/tokens are not supported. HTTPS is recommended.

### B) Excel with a specific sheet (by name or index)

Tool: `structured_profile`
- `file_url`: `http://intranet.example.local/data.xlsx`
- `file_type`: `excel`
- `sheet_name`: `Sheet1` (or use `sheet_index`: `0`)

Tool: `structured_sql_query`
- `file_ref`: `<file_ref from structured_profile result>`
- `file_type`: `excel`
- `sheet_name`: `Sheet1`
- `sql_query`: `SELECT COUNT(*) AS n FROM data`

### C) Parquet

Tool: `structured_sql_query`
- `file_url`: `http://intranet.example.local/data.parquet`
- `file_type`: `parquet`
- `sql_query`: `SELECT * FROM data LIMIT 20`

## Requirements

- `pandas`
- `duckdb`
- `fsspec` (enables DuckDB reading from in-memory buffers)
- `openpyxl` / `xlrd` (Excel support)
- Parquet support is provided by `duckdb` (no extra dependency required)

## Large Files

For large CSV/TSV files (e.g., hundreds of thousands of rows), the `structured_profile` / `structured_sql_query` tools use DuckDB's native readers instead of loading the entire file into a Pandas DataFrame first, which typically reduces peak memory usage and improves performance.

## Dify Agent Notes

If your Dify Agent tool node cannot pass `File` type parameters, use `file_url` for the first step and then pass the returned `file_ref` to subsequent steps in the same conversation to reuse the same downloaded bytes.

## Install (Tsinghua Mirror)

If your environment is in China and `pip install` is slow, you can use the Tsinghua mirror:

```bash
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn
```

## Author

Created by [Alixy_ai](https://github.com/Alixy_ai)

## Repository

https://github.com/Alixy-ai/Dify-Structured-File-Query-Plugin

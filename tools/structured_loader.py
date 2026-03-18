from __future__ import annotations

import io
import hashlib
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd


@dataclass(frozen=True)
class LoadedTable:
    df: pd.DataFrame
    meta: dict[str, Any]


class StructuredFileError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class LoadedContent:
    content_bytes: bytes
    file_type: str
    meta: dict[str, Any]


@dataclass(frozen=True)
class _CacheEntry:
    file_ref: str
    content_bytes: bytes
    file_type: str
    meta: dict[str, Any]
    created_at: float


_CACHE_LOCK = threading.Lock()
_CACHE_BY_REF: dict[str, _CacheEntry] = {}
_CACHE_URL_INDEX: dict[tuple[str, str], str] = {}
_MAX_CACHE_ENTRIES = 32


def _make_file_ref(content_bytes: bytes) -> str:
    digest = hashlib.sha256(content_bytes).hexdigest()
    return f"sha256:{digest}"


def _make_scoped_file_ref(content_bytes: bytes, conversation_id: str | None) -> str:
    base = _make_file_ref(content_bytes)
    cid = (conversation_id or "").strip()
    if not cid:
        return base
    return f"conv:{cid}:{base}"


def _extract_conversation_id_from_file_ref(file_ref: str) -> str | None:
    # Format: conv:<conversation_id>:sha256:<digest>
    if not file_ref.startswith("conv:"):
        return None
    marker = ":sha256:"
    idx = file_ref.find(marker)
    if idx == -1:
        return None
    return file_ref[len("conv:") : idx]


def _get_cache_key(conversation_id: str | None, url: str) -> tuple[str, str]:
    return ((conversation_id or "").strip(), url.strip())


def _cache_get_by_ref(file_ref: str) -> _CacheEntry | None:
    with _CACHE_LOCK:
        return _CACHE_BY_REF.get(file_ref)


def _cache_get_ref_for_url(conversation_id: str | None, url: str) -> str | None:
    with _CACHE_LOCK:
        return _CACHE_URL_INDEX.get(_get_cache_key(conversation_id, url))


def _cache_put(conversation_id: str | None, url: str | None, entry: _CacheEntry) -> None:
    with _CACHE_LOCK:
        _CACHE_BY_REF[entry.file_ref] = entry
        if url:
            _CACHE_URL_INDEX[_get_cache_key(conversation_id, url)] = entry.file_ref
        _evict_cache_if_needed()


def _evict_cache_if_needed() -> None:
    if len(_CACHE_BY_REF) <= _MAX_CACHE_ENTRIES:
        return
    oldest = min(_CACHE_BY_REF.values(), key=lambda e: e.created_at)
    _CACHE_BY_REF.pop(oldest.file_ref, None)
    for k, v in list(_CACHE_URL_INDEX.items()):
        if v == oldest.file_ref:
            _CACHE_URL_INDEX.pop(k, None)


def load_content_from_upload_or_url(
    *,
    uploaded_file: Any | None,
    file_url: str | None,
    file_ref: str | None = None,
    file_type: str = "auto",
    conversation_id: str | None = None,
    max_bytes: int = 20 * 1024 * 1024,
    timeout_s: float = 15.0,
    max_redirects: int = 3,
) -> LoadedContent:
    if file_ref and (uploaded_file is not None or file_url):
        raise StructuredFileError("AMBIGUOUS_SOURCE", "Provide only one of 'file_ref', 'uploaded_file', or 'file_url'.")
    if not file_ref and uploaded_file is None and not file_url:
        raise StructuredFileError("MISSING_SOURCE", "Provide one of 'file_ref', 'uploaded_file', or 'file_url'.")
    if uploaded_file is not None and file_url:
        raise StructuredFileError("AMBIGUOUS_SOURCE", "Provide only one of 'uploaded_file' or 'file_url'.")

    if file_ref:
        expected_cid = _extract_conversation_id_from_file_ref(file_ref)
        current_cid = (conversation_id or "").strip()
        if expected_cid is not None and current_cid and expected_cid != current_cid:
            raise StructuredFileError("CACHE_SCOPE_MISMATCH", "file_ref does not match current conversation_id.")

        cached = _cache_get_by_ref(file_ref)
        if cached is None:
            raise StructuredFileError("CACHE_MISS", "file_ref not found in cache for this plugin instance.")
        meta = dict(cached.meta)
        meta["file_type"] = _normalize_file_type(meta.get("file_type"))
        meta["file_ref"] = cached.file_ref
        return LoadedContent(
            content_bytes=cached.content_bytes,
            file_type=_normalize_file_type(cached.file_type),
            meta=meta,
            )

    if uploaded_file is not None:
        blob = getattr(uploaded_file, "blob", None)
        extension = (getattr(uploaded_file, "extension", "") or "").strip().lower()
        source_name = getattr(uploaded_file, "filename", None) or "uploaded_file"
        if not isinstance(blob, (bytes, bytearray)):
            raise StructuredFileError("INVALID_UPLOAD", "Invalid uploaded file payload.")
        if len(blob) > max_bytes:
            raise StructuredFileError(
                "FILE_TOO_LARGE",
                f"Uploaded file is too large ({len(blob)} bytes). Max is {max_bytes} bytes.",
            )
        content_bytes = bytes(blob)
        inferred_ext = _normalize_extension(extension)
    else:
        existing_ref = _cache_get_ref_for_url(conversation_id, file_url)
        if existing_ref:
            cached = _cache_get_by_ref(existing_ref)
            if cached is not None:
                meta = dict(cached.meta)
                meta["file_type"] = _normalize_file_type(meta.get("file_type"))
                meta["file_ref"] = cached.file_ref
                return LoadedContent(
                    content_bytes=cached.content_bytes,
                    file_type=_normalize_file_type(cached.file_type),
                    meta=meta,
                )

        content_bytes, inferred_ext, source_name = _download_public_url_bytes(
            file_url,
            max_bytes=max_bytes,
            timeout_s=timeout_s,
            max_redirects=max_redirects,
        )

    normalized_type = _normalize_file_type(file_type)
    if normalized_type == "auto":
        normalized_type = _infer_type_from_content_or_extension(content_bytes, inferred_ext)

    meta: dict[str, Any] = {
        "source_name": source_name,
        "file_type": normalized_type,
        "inferred_extension": inferred_ext,
    }

    new_ref = _make_scoped_file_ref(content_bytes, conversation_id)
    meta["file_ref"] = new_ref
    _cache_put(
        conversation_id,
        file_url,
        _CacheEntry(
            file_ref=new_ref,
            content_bytes=content_bytes,
            file_type=normalized_type,
            meta=meta,
            created_at=time.time(),
        ),
    )

    return LoadedContent(content_bytes=content_bytes, file_type=normalized_type, meta=meta)


def load_table_from_upload_or_url(
    *,
    uploaded_file: Any | None,
    file_url: str | None,
    file_ref: str | None = None,
    file_type: str = "auto",
    sheet_name: str | None = None,
    sheet_index: int | None = None,
    json_lines: bool | None = None,
    conversation_id: str | None = None,
    max_bytes: int = 20 * 1024 * 1024,
    timeout_s: float = 15.0,
    max_redirects: int = 3,
) -> LoadedTable:
    loaded = load_content_from_upload_or_url(
        uploaded_file=uploaded_file,
        file_url=file_url,
        file_ref=file_ref,
        file_type=file_type,
        conversation_id=conversation_id,
        max_bytes=max_bytes,
        timeout_s=timeout_s,
        max_redirects=max_redirects,
    )
    content_bytes = loaded.content_bytes
    normalized_type = loaded.file_type
    meta = loaded.meta

    df = _load_dataframe(
        content_bytes,
        file_type=normalized_type,
        sheet_name=sheet_name,
        sheet_index=sheet_index,
        json_lines=json_lines,
        meta=meta,
    )

    return LoadedTable(df=df, meta=meta)


def _normalize_extension(extension: str) -> str:
    ext = (extension or "").strip().lower()
    if not ext:
        return ""
    if not ext.startswith("."):
        ext = "." + ext
    return ext


def _normalize_file_type(file_type: str | None) -> str:
    normalized = (file_type or "auto").strip().lower()
    if normalized in {"xlsx", "xls"}:
        return "excel"
    return normalized


def _infer_type_from_extension(ext: str) -> str:
    ext = _normalize_extension(ext)
    if ext in {".csv"}:
        return "csv"
    if ext in {".tsv"}:
        return "tsv"
    if ext in {".xlsx", ".xls"}:
        return "excel"
    if ext in {".parquet"}:
        return "parquet"
    if ext in {".json"}:
        return "json"
    if ext in {".jsonl", ".ndjson"}:
        return "jsonl"
    return "csv"


def _infer_type_from_content_or_extension(content_bytes: bytes, ext: str) -> str:
    sniffed = _infer_type_from_content(content_bytes)
    if sniffed in {"excel", "parquet"}:
        return sniffed

    normalized_ext = _normalize_extension(ext)
    if normalized_ext in {".csv", ".tsv", ".xlsx", ".xls", ".parquet", ".json", ".jsonl", ".ndjson"}:
        return _infer_type_from_extension(normalized_ext)

    if sniffed is not None:
        return sniffed
    return "csv"


def _infer_type_from_content(content_bytes: bytes) -> str | None:
    head = content_bytes[:8192]
    if head.startswith(b"PK\x03\x04") and _looks_like_xlsx(content_bytes):
        return "excel"
    if head.startswith(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"):
        return "excel"
    if head[:4] == b"PAR1" or content_bytes[-4:] == b"PAR1":
        return "parquet"

    try:
        text_sample = head.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None

    stripped_text = text_sample.lstrip()
    if not stripped_text:
        return None

    non_empty_lines = [line.lstrip() for line in stripped_text.splitlines() if line.strip()]
    if len(non_empty_lines) >= 2 and not stripped_text.startswith("["):
        probe_lines = non_empty_lines[: min(3, len(non_empty_lines))]
        if all(line[:1] in {"{", "["} for line in probe_lines):
            return "jsonl"

    if stripped_text[:1] in {"{", "["}:
        return "json"
    return None


def _looks_like_xlsx(content_bytes: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False

    return "[Content_Types].xml" in names and "xl/workbook.xml" in names


def _load_dataframe(
    content_bytes: bytes,
    *,
    file_type: str,
    sheet_name: str | None,
    sheet_index: int | None,
    json_lines: bool | None,
    meta: dict[str, Any],
) -> pd.DataFrame:
    if file_type in {"csv", "tsv"}:
        sep = "," if file_type == "csv" else "\t"
        return _read_csv_bytes(content_bytes, sep=sep)

    if file_type == "excel":
        if sheet_name and sheet_index is not None:
            raise StructuredFileError("INVALID_SHEET_SELECTOR", "Provide only one of 'sheet_name' or 'sheet_index'.")
        sheet = sheet_name if sheet_name else (sheet_index if sheet_index is not None else 0)
        meta["sheet_used"] = sheet
        try:
            return pd.read_excel(io.BytesIO(content_bytes), sheet_name=sheet)
        except ValueError as e:
            if sheet_name and "Worksheet" in str(e):
                available = _list_excel_sheets(content_bytes)
                raise StructuredFileError(
                    "SHEET_NOT_FOUND",
                    f"Sheet '{sheet_name}' not found. Available sheets: {available}",
                ) from e
            raise

    if file_type == "parquet":
        try:
            return pd.read_parquet(io.BytesIO(content_bytes))
        except ImportError as e:
            raise StructuredFileError(
                "MISSING_DEPENDENCY",
                "Parquet support requires 'pyarrow' (or 'fastparquet') to be installed.",
            ) from e

    if file_type in {"json", "jsonl"}:
        lines = file_type == "jsonl" if json_lines is None else bool(json_lines)
        text = _decode_utf8_with_bom_fallback(content_bytes)
        try:
            return pd.read_json(io.StringIO(text), lines=lines)
        except ValueError as e:
            raise StructuredFileError(
                "INVALID_JSON",
                "Failed to parse JSON/JSONL. Ensure UTF-8 encoding and a records-like structure.",
            ) from e

    raise StructuredFileError("UNSUPPORTED_FORMAT", f"Unsupported file_type '{file_type}'.")


def _read_csv_bytes(content_bytes: bytes, *, sep: str) -> pd.DataFrame:
    try:
        return pd.read_csv(io.BytesIO(content_bytes), sep=sep)
    except UnicodeDecodeError:
        return pd.read_csv(io.BytesIO(content_bytes), sep=sep, encoding="utf-8-sig")
    except Exception as e:
        raise StructuredFileError(
            "INVALID_CSV",
            "Failed to parse CSV/TSV. Check delimiter, encoding (UTF-8 recommended), and file integrity.",
        ) from e


def _decode_utf8_with_bom_fallback(content_bytes: bytes) -> str:
    try:
        return content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return content_bytes.decode("utf-8-sig")


def _list_excel_sheets(content_bytes: bytes) -> list[str]:
    try:
        excel = pd.ExcelFile(io.BytesIO(content_bytes))
        return list(excel.sheet_names)
    except Exception:
        return []


def _download_public_url_bytes(
    url: str,
    *,
    max_bytes: int,
    timeout_s: float,
    max_redirects: int,
) -> tuple[bytes, str, str]:
    if not url:
        raise StructuredFileError("MISSING_URL", "Parameter 'file_url' cannot be empty.")

    opener = urllib.request.build_opener(_NoRedirectHandler())

    current_url = url.strip()
    for redirect_count in range(max_redirects + 1):
        parsed = urllib.parse.urlparse(current_url)
        if parsed.scheme.lower() not in {"https", "http"}:
            raise StructuredFileError("INVALID_URL_SCHEME", "Only http/https URLs are supported.")
        if not parsed.hostname:
            raise StructuredFileError("INVALID_URL", "Invalid URL hostname.")

        req = urllib.request.Request(
            current_url,
            headers={
                "User-Agent": "dify-structured-loader/1.0",
                "Accept-Encoding": "identity",
            },
            method="GET",
        )
        try:
            with opener.open(req, timeout=timeout_s) as resp:
                content_length = resp.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > max_bytes:
                            raise StructuredFileError(
                                "FILE_TOO_LARGE",
                                f"Remote file is too large ({content_length} bytes). Max is {max_bytes} bytes.",
                            )
                    except ValueError:
                        pass

                data = _read_stream_limited(resp, max_bytes=max_bytes)
                ext = _normalize_extension(_extension_from_url(current_url))
                source_name = current_url
                return data, ext, source_name
        except urllib.error.HTTPError as e:
            if e.code in {301, 302, 303, 307, 308}:
                if redirect_count >= max_redirects:
                    raise StructuredFileError("TOO_MANY_REDIRECTS", f"Too many redirects (max {max_redirects}).") from e
                location = e.headers.get("Location") if e.headers else None
                if not location:
                    raise StructuredFileError("INVALID_REDIRECT", "Redirect response missing Location header.") from e
                current_url = urllib.parse.urljoin(current_url, location)
                continue

            raise StructuredFileError("HTTP_ERROR", f"Failed to download URL (HTTP {e.code}).") from e
        except urllib.error.URLError as e:
            raise StructuredFileError("URL_ERROR", "Failed to download URL (network error or timeout).") from e

    raise StructuredFileError("TOO_MANY_REDIRECTS", f"Too many redirects (max {max_redirects}).")


def _read_stream_limited(stream, *, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise StructuredFileError("FILE_TOO_LARGE", f"Remote file exceeds max size ({max_bytes} bytes).")
        chunks.append(chunk)
    return b"".join(chunks)


def _extension_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path or ""
    dot = path.rfind(".")
    if dot == -1:
        return ""
    return path[dot:]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

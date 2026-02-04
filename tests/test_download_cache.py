from tools import structured_loader


def test_download_cache_reuses_bytes_within_conversation(monkeypatch):
    calls = {"n": 0}

    with structured_loader._CACHE_LOCK:
        structured_loader._CACHE_BY_REF.clear()
        structured_loader._CACHE_URL_INDEX.clear()

    def fake_download(url: str, *, max_bytes: int, timeout_s: float, max_redirects: int):
        calls["n"] += 1
        return (b"a,b\n1,2\n", ".csv", url)

    monkeypatch.setattr(structured_loader, "_download_public_url_bytes", fake_download)

    a = structured_loader.load_content_from_upload_or_url(
        uploaded_file=None,
        file_url="http://example.com/data.csv",
        file_type="auto",
        conversation_id="c1",
        max_bytes=1024 * 1024,
    )
    b = structured_loader.load_content_from_upload_or_url(
        uploaded_file=None,
        file_url="http://example.com/data.csv",
        file_type="auto",
        conversation_id="c1",
        max_bytes=1024 * 1024,
    )

    assert calls["n"] == 1
    assert a.content_bytes == b.content_bytes
    assert a.meta.get("file_ref") == b.meta.get("file_ref")


def test_download_cache_supports_file_ref(monkeypatch):
    calls = {"n": 0}

    with structured_loader._CACHE_LOCK:
        structured_loader._CACHE_BY_REF.clear()
        structured_loader._CACHE_URL_INDEX.clear()

    def fake_download(url: str, *, max_bytes: int, timeout_s: float, max_redirects: int):
        calls["n"] += 1
        return (b"a,b\n1,2\n", ".csv", url)

    monkeypatch.setattr(structured_loader, "_download_public_url_bytes", fake_download)

    first = structured_loader.load_content_from_upload_or_url(
        uploaded_file=None,
        file_url="http://example.com/data.csv",
        file_type="auto",
        conversation_id="c1",
        max_bytes=1024 * 1024,
    )

    second = structured_loader.load_content_from_upload_or_url(
        uploaded_file=None,
        file_url=None,
        file_type="auto",
        conversation_id="c1",
        file_ref=first.meta["file_ref"],
        max_bytes=1024 * 1024,
    )

    assert calls["n"] == 1
    assert second.content_bytes == first.content_bytes

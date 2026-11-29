"""arXiv retry + exponential backoff (regression: the export API intermittently
drops connections — RemoteDisconnected — and a single failure was treated as
a dead source)."""
import http.client
import urllib.request

import adapters.arxiv.arxiv_adapter as ax

ATOM = (b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        b'<title>arXiv</title><entry><title>EEG paper</title>'
        b'<link href="https://arxiv.org/abs/2611.00001v1"/>'
        b'<summary>S.</summary><published>2026-11-25T00:00:00Z</published>'
        b'</entry></feed>')


class _Resp:
    def __init__(self, data: bytes):
        self._data = data

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_two_disconnects_then_success(monkeypatch):
    calls = {"n": 0, "sleeps": []}

    def fake_urlopen(req, timeout=30):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise http.client.RemoteDisconnected("Remote end closed connection")
        return _Resp(ATOM)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ax.time, "sleep", lambda s: calls["sleeps"].append(s))
    items = ax.ArxivAdapter('all:"EEG"').fetch(limit=5)
    assert calls["n"] == 3
    assert calls["sleeps"] == [2.0, 4.0]  # exponential backoff
    assert len(items) == 1 and items[0].arxiv_id == "2611.00001"


def test_persistent_disconnect_raises_after_retries(monkeypatch):
    calls = {"n": 0}
    monkeypatch.setattr(ax.time, "sleep", lambda s: None)

    def fake_urlopen(req, timeout=30):
        calls["n"] += 1
        raise http.client.RemoteDisconnected("Remote end closed connection")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    try:
        ax.ArxivAdapter('all:"EEG"').fetch(limit=5)
    except http.client.RemoteDisconnected:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected RemoteDisconnected")
    assert calls["n"] == ax.MAX_RETRIES + 1


def test_feed_title_query_string_is_not_used_as_journal(monkeypatch):
    # The arXiv Atom feed title is the query string, not a journal.
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=30: _Resp(
        b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        b'<title>ArXiv Query: search_query=all:"EEG"</title>'
        b'<entry><title>EEG paper</title><link href="https://arxiv.org/abs/2611.00001v1"/>'
        b'<summary>S.</summary></entry></feed>'))
    monkeypatch.setattr(ax.time, "sleep", lambda s: None)
    items = ax.ArxivAdapter('all:"EEG"').fetch(limit=5)
    assert items[0].journal == "arXiv"
    assert items[0].extra["journal_source"] == "preprint_server"


def test_backoff_is_exponential():
    assert ax.backoff_delay(0) == 2.0
    assert ax.backoff_delay(1) == 4.0
    assert ax.backoff_delay(2) == 8.0
    assert ax.backoff_delay(0, retry_after="30") == 30.0


def test_id_list_fetch_uses_id_list_param(monkeypatch):
    # Regression: "id_list:2611.xxxxx" passed as search_query returned 0 items.
    seen = {}

    def fake_urlopen(req, timeout=30):
        seen["url"] = req.full_url
        return _Resp(ATOM)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ax.time, "sleep", lambda s: None)
    items = ax.ArxivAdapter("id_list:2611.34057").fetch(limit=1)
    assert "id_list=2611.34057" in seen["url"]
    assert "search_query" not in seen["url"]
    assert len(items) == 1 and items[0].arxiv_id == "2611.00001"

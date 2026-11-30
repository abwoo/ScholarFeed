"""POST /plugins/exa/search (iOS-agreed route, 2026-11-30 follow-up).

The iOS client already calls this route with body {"query"} and expects
{"results": [{title, url, text}]}; before this route existed it only got
a 404. All Exa calls are mocked (monkeypatch plugins.exa.search); no
real Exa call, no real key.
"""
import pytest
from fastapi.testclient import TestClient

import plugins.exa as exa_module
from api.main import app
from plugins.errors import PluginNotConnectedError

FAKE_KEY = "test-key-not-real-12345"


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _fake_search_factory(seen):
    def fake_search(query, num_results=5, api_key=None, use_autoprompt=True):
        seen.update(query=query, num_results=num_results)
        return {"results": [
            {"title": "EEG decoding", "url": "https://example.org/1",
             "score": 0.9, "text": "Neural decoding from scalp EEG."},
            {"title": "No text paper", "url": "https://example.org/2",
             "score": 0.5},
        ]}
    return fake_search


def test_exa_search_maps_results(client, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", FAKE_KEY)
    seen: dict = {}
    monkeypatch.setattr(exa_module, "search", _fake_search_factory(seen))
    r = client.post("/api/v1/plugins/exa/search",
                    json={"query": "EEG decoding"})
    assert r.status_code == 200
    body = r.json()
    assert seen == {"query": "EEG decoding", "num_results": 5}
    assert body == {"results": [
        {"title": "EEG decoding", "url": "https://example.org/1",
         "text": "Neural decoding from scalp EEG."},
        {"title": "No text paper", "url": "https://example.org/2",
         "text": ""},
    ]}
    # Bare route serves the same shape.
    r2 = client.post("/plugins/exa/search", json={"query": "EEG decoding"})
    assert r2.status_code == 200
    assert r2.json() == body


def test_exa_search_without_key_is_502_not_404(client, monkeypatch):
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    # Real plugins.exa.search (not mocked): no key → PluginNotConnectedError.
    r = client.post("/api/v1/plugins/exa/search", json={"query": "EEG"})
    assert r.status_code == 502
    assert r.status_code != 404
    assert "未连接" in r.json()["detail"]
    assert "设置" in r.json()["detail"] and "Exa" in r.json()["detail"]


def test_exa_search_without_key_502_even_when_search_would_raise(client, monkeypatch):
    """Same 502 path when the adapter raises PluginNotConnectedError
    directly (e.g. a pasted key was disconnected mid-flight)."""
    monkeypatch.delenv("EXA_API_KEY", raising=False)

    def boom(*a, **k):
        raise PluginNotConnectedError("未连接：未配置 Exa API Key。")

    monkeypatch.setattr(exa_module, "search", boom)
    r = client.post("/plugins/exa/search", json={"query": "EEG"})
    assert r.status_code == 502
    assert "未连接" in r.json()["detail"]


def test_exa_search_empty_query_is_400_and_does_not_call_exa(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("Exa must not be called for an empty query")

    monkeypatch.setattr(exa_module, "search", boom)
    for body in ({"query": ""}, {"query": "   "}, {}):
        r = client.post("/api/v1/plugins/exa/search", json=body)
        assert r.status_code == 400
        assert "为空" in r.json()["detail"]

"""Feed-health routing (regression: check_feed() on a JSON API endpoint
reported not_xml/stale/empty and looked like a dead source).

check_feed() now returns status "not_applicable" for JSON responses, and
check_source_health() routes API sources to their adapter's health_check.
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from adapters.europepmc.europepmc_client import search_rss_url
from adapters.rss.health import check_feed, check_source_health

JSON_BODY = b'{"resultList": {"result": []}}'
RSS = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
       b'<item><title>Fresh paper</title><link>https://example.org/1</link>'
       b'<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>'
       b'</channel></rss>')


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api.json":
            body, ctype = JSON_BODY, "application/json"
        else:
            body, ctype = RSS, "application/rss+xml"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_json_api_endpoint_is_not_applicable_not_a_failure():
    srv = _server()
    try:
        r = check_feed(f"http://127.0.0.1:{srv.server_port}/api.json")
        assert r.status == "not_applicable"
        assert "health_check" in r.detail
    finally:
        srv.shutdown()
        srv.server_close()


def test_rss_still_reports_ok_through_same_function():
    srv = _server()
    try:
        r = check_feed(f"http://127.0.0.1:{srv.server_port}/feed.xml")
        assert r.ok is True and r.status == "ok"
    finally:
        srv.shutdown()
        srv.server_close()


def test_dispatcher_routes_rss_to_check_feed():
    srv = _server()
    try:
        r = check_source_health("rss", f"http://127.0.0.1:{srv.server_port}/feed.xml")
        assert r.ok is True and r.status == "ok"
    finally:
        srv.shutdown()
        srv.server_close()


def test_dispatcher_routes_api_to_adapter_health_check(monkeypatch):
    # PubMed's adapter health_check hits the live einfo endpoint; stub it
    # so this test stays offline.
    import adapters.pubmed.pubmed_adapter as pm
    from adapters.base import HealthResult

    def fake_get(url: str) -> bytes:
        return b"<eInfoResult></eInfoResult>"

    monkeypatch.setattr(pm, "_get", fake_get)
    r = check_source_health("pubmed", "EEG decoding")
    assert r.ok is True and r.status == "ok"


def test_dispatcher_unknown_type_is_not_applicable():
    r = check_source_health("scopus", "some query")
    assert r.ok is False and r.status == "not_applicable"


def test_europepmc_search_rss_url_builder():
    url = search_rss_url('TITLE_ABS:"EEG"')
    assert url.startswith("https://europepmc.org/searchrss?")
    assert "mode=rss" in url
    assert "TITLE_ABS" in url

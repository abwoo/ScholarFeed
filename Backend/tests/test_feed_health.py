import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from adapters.rss.health import check_feed

RSS = (b'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>'
       b'<item><title>Fresh paper</title><link>https://example.org/1</link>'
       b'<pubDate>Mon, 24 Nov 2026 10:00:00 GMT</pubDate></item>'
       b'</channel></rss>')
BAD = b'<html><body>not xml</body></html>'


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/good.xml":
            body, code = RSS, 200
        elif self.path == "/bad.xml":
            body, code = BAD, 200
        else:
            body, code = b"missing", 404
        self.send_response(code)
        self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_healthy_feed_reports_ok():
    srv = _server()
    try:
        r = check_feed(f"http://127.0.0.1:{srv.server_port}/good.xml")
        assert r.ok is True and r.status == "ok" and r.items == 1 and r.http_status == 200
    finally:
        srv.shutdown()
        srv.server_close()


def test_404_reports_error_with_status():
    srv = _server()
    try:
        r = check_feed(f"http://127.0.0.1:{srv.server_port}/nope.xml")
        assert r.ok is False and r.http_status == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_non_xml_reports_not_xml():
    srv = _server()
    try:
        r = check_feed(f"http://127.0.0.1:{srv.server_port}/bad.xml")
        assert r.ok is False and r.status == "not_xml"
    finally:
        srv.shutdown()
        srv.server_close()

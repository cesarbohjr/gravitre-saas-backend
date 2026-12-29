"""The database client is shared by every workspace, so it never keeps or sends back a cookie."""
import http.server
import threading

from app.core.db import shared_http_options


def test_a_cookie_from_one_answer_is_not_sent_with_the_next_call():
    seen = []

    class Server(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            seen.append(self.headers.get("cookie"))
            self.send_response(200)
            self.send_header("Set-Cookie", "who=somebody; Path=/")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"[]")

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = shared_http_options().httpx_client
        for _ in range(2):
            answer = client.get(f"http://127.0.0.1:{server.server_port}/")
            assert answer.json() == [] and answer.headers["set-cookie"].startswith("who=")
        assert seen == [None, None] and not client.cookies
    finally:
        server.shutdown()
        server.server_close()

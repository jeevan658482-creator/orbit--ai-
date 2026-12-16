"""Safety checks with a disposable loopback server and synthetic credential."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest import TestCase

from app.models.contracts import AIProviderError, OfflineModeError
from app.models.http_transport import UrllibHttpTransport, validate_http_url


class EndpointTests(TestCase):
    def test_no_secrets_or_cleartext_remote_endpoint(self) -> None:
        for url in ("https://user:secret@example.invalid", "https://example.invalid/?key=secret",
                    "https://example.invalid/#secret", "http://example.invalid",
                    "https://localhost:bad", "https://[invalid"):
            with self.subTest(url=url), self.assertRaises(AIProviderError) as error:
                validate_http_url(url)
            self.assertNotIn("secret", str(error.exception))
        with self.assertRaises(OfflineModeError):
            validate_http_url("https://example.invalid", offline_mode=True)
        self.assertEqual(validate_http_url("http://[::1]:1234/"), "http://[::1]:1234")

    def test_redirects_blocked_for_json_and_streams(self) -> None:
        received: list[str] = []

        class Server(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                received.append(self.path)
                self.send_response(302 if self.path == "/first" else 200)
                self.send_header("Location", "/second")
                self.end_headers()
                self.wfile.write(b'{"message":"synthetic-secret"}')

            def log_message(self, format: str, *args: object) -> None:
                pass

        with HTTPServer(("127.0.0.1", 0), Server) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                transport = UrllibHttpTransport()
                url = f"http://127.0.0.1:{server.server_port}/first"
                for method in (transport.request_json, transport.stream_lines):
                    with self.assertRaises(AIProviderError) as error:
                        list(method("GET", url, headers={"Authorization": "Bearer synthetic-secret"}))
                    self.assertNotIn("synthetic-secret", str(error.exception))
                self.assertEqual(received, ["/first", "/first"])
            finally:
                server.shutdown()
                thread.join()

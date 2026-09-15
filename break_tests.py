#!/usr/bin/env python3
"""break_tests.py - deliberately break weather_cli and record what happens.

This sandbox's egress proxy blocks api.openweathermap.org (x-deny-reason:
host_not_allowed), so these tests run against a local HTTP server that mimics
OpenWeatherMap's documented status codes and JSON bodies. The timeout and
connection-refused cases are real network behaviour either way.
"""

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import requests

from weather_cli import WeatherError, fetch_weather

GOOD_KEY = "valid_key_for_the_mock"
KNOWN_CITIES = {"london", "kochi"}


class MockOWM(BaseHTTPRequestHandler):
    """Mimics api.openweathermap.org/data/2.5/weather status codes."""

    def log_message(self, *args):  # silence stderr access log
        pass

    def _send(self, status, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        key = (qs.get("appid") or [""])[0]
        city = (qs.get("q") or [""])[0].lower()

        if url.path == "/slow":
            time.sleep(5)  # longer than any timeout we test
            self._send(200, {"ok": True})
            return
        if url.path == "/ratelimit":
            self._send(429, {"cod": 429, "message": "rate limit exceeded"},
                       {"Retry-After": "60"})
            return
        if url.path == "/boom":
            self._send(503, {"cod": 503, "message": "service unavailable"})
            return

        if key != GOOD_KEY:
            self._send(401, {
                "cod": 401,
                "message": ("Invalid API key. Please see "
                            "https://openweathermap.org/faq#error401 for more info."),
            })
            return
        if city.split(",")[0] not in KNOWN_CITIES:
            self._send(404, {"cod": "404", "message": "city not found"})
            return

        self._send(200, {
            "name": "London",
            "sys": {"country": "GB"},
            "main": {"temp": 14.2, "feels_like": 13.6, "humidity": 71},
            "weather": [{"description": "light rain"}],
            "wind": {"speed": 4.1},
        })


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_case(label, **kwargs):
    """Run one call and report the outcome, including the underlying exception."""
    print(f"\n### {label}")
    try:
        data = fetch_weather(**kwargs)
    except WeatherError as exc:
        cause = exc.__cause__
        print(f"  raised     : WeatherError")
        print(f"  cause      : {type(cause).__module__}.{type(cause).__name__}")
        if isinstance(cause, requests.exceptions.HTTPError):
            print(f"  status     : {cause.response.status_code}")
            print(f"  body       : {cause.response.text[:110]}")
        mro = [c.__name__ for c in type(cause).__mro__[:4]]
        print(f"  cause MRO  : {' -> '.join(mro)}")
        print(f"  message    : {exc}")
    else:
        print(f"  returned   : {json.dumps(data)[:110]}")


def main():
    port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), MockOWM)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}/data/2.5/weather"

    print("=" * 68)
    print("FAILURE MODE LOG  (local mock of OpenWeatherMap)")
    print("=" * 68)

    run_case("Control: valid key, known city",
             city="London", api_key=GOOD_KEY, base_url=base)

    run_case("1. Wrong API key",
             city="London", api_key="totally-wrong-key", base_url=base)

    run_case("2. City that does not exist",
             city="Atlantis", api_key=GOOD_KEY, base_url=base)

    run_case("3a. timeout=0.001 against a server that sleeps 5s",
             city="London", api_key=GOOD_KEY,
             base_url=f"http://127.0.0.1:{port}/slow", timeout=0.001)

    # A listening socket that never accept()s, with its backlog filled, stalls
    # the TCP handshake - so the connect phase times out rather than the read.
    stalled = socket.socket()
    stalled.bind(("127.0.0.1", 0))
    stalled.listen(0)
    stalled_port = stalled.getsockname()[1]
    filler = []
    for _ in range(12):
        s = socket.socket()
        s.setblocking(False)
        s.connect_ex(("127.0.0.1", stalled_port))
        filler.append(s)
    time.sleep(0.3)

    run_case("3b. timeout=0.001 with the TCP handshake stalled (connect phase)",
             city="London", api_key=GOOD_KEY,
             base_url=f"http://127.0.0.1:{stalled_port}/data/2.5/weather",
             timeout=0.001)

    for s in filler:
        s.close()
    stalled.close()

    run_case("4. Rate limited",
             city="London", api_key=GOOD_KEY,
             base_url=f"http://127.0.0.1:{port}/ratelimit")

    run_case("5. Server-side 5xx",
             city="London", api_key=GOOD_KEY,
             base_url=f"http://127.0.0.1:{port}/boom")

    closed = free_port()  # bound then released -> nothing listening
    run_case("6. Connection refused (nothing listening)",
             city="London", api_key=GOOD_KEY,
             base_url=f"http://127.0.0.1:{closed}/data/2.5/weather")

    run_case("7. Unresolvable hostname (DNS failure)",
             city="London", api_key=GOOD_KEY,
             base_url="http://no-such-host.invalid/data/2.5/weather")

    server.shutdown()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""weather_cli.py - current conditions from OpenWeatherMap.

The API key is read from a .env file (never hard-coded, never committed) and
passed via params= so requests handles URL encoding. Every request has a
timeout, every failure mode gets its own message, and there is no bare except.
"""

from __future__ import annotations

import argparse
import os
import sys

import requests
from dotenv import load_dotenv

# OpenWeatherMap authenticates with an `appid` query parameter rather than a
# header. It still goes through params=, so requests builds and encodes the
# query string; we never concatenate the key into the URL ourselves.
API_URL = "https://api.openweathermap.org/data/2.5/weather"
ENV_VAR = "OWM_API_KEY"

# (connect timeout, read timeout). A bare float sets both.
DEFAULT_TIMEOUT = (3.05, 10.0)


class WeatherError(Exception):
    """Any failure we can explain to the user in one sentence."""


def load_api_key(env_var: str = ENV_VAR) -> str:
    """Load the key from .env / the environment. Never logged, never printed."""
    load_dotenv()  # no-op if .env is absent; real env vars win
    key = os.getenv(env_var, "").strip()
    if not key:
        raise WeatherError(
            f"No API key found. Copy .env.example to .env and set {env_var}=<your key>."
        )
    return key


def explain_http_error(response: requests.Response) -> str:
    """Map a failed response onto a message a human can act on."""
    status = response.status_code

    if status == 401:
        return (
            "401 Unauthorized: the API rejected your key. Check OWM_API_KEY in .env "
            "for typos, and note that a new OpenWeatherMap key can take up to a "
            "couple of hours to activate."
        )
    if status == 403:
        return (
            "403 Forbidden: the key is valid but not allowed to use this endpoint. "
            "Check your plan or subscription."
        )
    if status == 404:
        return (
            "404 Not Found: no city matched that name. Try adding a country code, "
            'e.g. "Springfield,US".'
        )
    if status == 429:
        retry_after = response.headers.get("Retry-After")
        wait = f" Retry after {retry_after}s." if retry_after else ""
        return (
            "429 Too Many Requests: you have hit the rate limit for your plan."
            f"{wait} Slow down or upgrade."
        )
    if 500 <= status <= 599:
        return (
            f"{status} Server error: the problem is on the provider's side, not yours. "
            "Wait a moment and try again."
        )
    return f"HTTP {status}: unexpected response from the weather service."


def fetch_weather(
    city: str,
    api_key: str,
    *,
    units: str = "metric",
    base_url: str = API_URL,
    timeout: float | tuple[float, float] = DEFAULT_TIMEOUT,
    session: requests.Session | None = None,
) -> dict:
    """Fetch current conditions for `city`. Raises WeatherError on any failure."""
    params = {"q": city, "appid": api_key, "units": units}
    http = session or requests

    try:
        response = http.get(base_url, params=params, timeout=timeout)
    # Timeout must be caught BEFORE ConnectionError: requests.ConnectTimeout
    # inherits from both, and the first matching clause wins.
    except requests.exceptions.Timeout as exc:
        raise WeatherError(
            f"Timed out after {timeout}s waiting for the weather service. "
            "Your connection may be slow, or the provider may be struggling."
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise WeatherError(
            "Could not reach the weather service. Check your internet connection, "
            "DNS, or any proxy or firewall in the way."
        ) from exc
    except requests.exceptions.TooManyRedirects as exc:
        raise WeatherError("The weather service redirected in a loop.") from exc
    except requests.exceptions.RequestException as exc:
        # Catch-all for the rest of the requests hierarchy - still not bare.
        raise WeatherError(f"Request failed: {exc.__class__.__name__}.") from exc

    try:
        response.raise_for_status()
    except requests.exceptions.HTTPError as exc:
        raise WeatherError(explain_http_error(response)) from exc

    try:
        return response.json()
    except ValueError as exc:  # includes json.JSONDecodeError
        raise WeatherError(
            "The weather service returned a response that was not valid JSON."
        ) from exc


def format_report(data: dict, units: str) -> str:
    """Render the payload, tolerating missing fields rather than crashing."""
    symbol = {"metric": "C", "imperial": "F", "standard": "K"}[units]
    name = data.get("name") or "Unknown location"
    country = (data.get("sys") or {}).get("country", "")
    where = f"{name}, {country}" if country else name

    main = data.get("main") or {}
    weather = (data.get("weather") or [{}])[0]
    wind = data.get("wind") or {}

    lines = [f"{where}"]
    if "temp" in main:
        line = f"  Temperature : {main['temp']:.1f} deg{symbol}"
        if "feels_like" in main:
            line += f" (feels like {main['feels_like']:.1f})"
        lines.append(line)
    if weather.get("description"):
        lines.append(f"  Conditions  : {weather['description']}")
    if "humidity" in main:
        lines.append(f"  Humidity    : {main['humidity']}%")
    if "speed" in wind:
        unit = "mph" if units == "imperial" else "m/s"
        lines.append(f"  Wind        : {wind['speed']} {unit}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="weather_cli.py",
        description="Show current weather for a city (OpenWeatherMap).",
    )
    parser.add_argument("city", help='City name, e.g. "Kochi" or "Springfield,US"')
    parser.add_argument(
        "--units",
        choices=("metric", "imperial", "standard"),
        default="metric",
        help="Unit system (default: metric)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Override the request timeout in seconds (applies to connect and read)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    timeout = args.timeout if args.timeout is not None else DEFAULT_TIMEOUT
    try:
        api_key = load_api_key()
        data = fetch_weather(args.city, api_key, units=args.units, timeout=timeout)
    except WeatherError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130

    print(format_report(data, args.units))
    return 0


if __name__ == "__main__":
    sys.exit(main())

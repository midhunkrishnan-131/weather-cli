# Weather CLI

A resilient Python command-line client for querying current weather conditions from the **OpenWeatherMap API**, built with clean error classification, explicit timeouts, secure `.env` credential loading, and a local failure-simulation test harness.

## Features

- **Safe Credential Loading:** Reads `OWM_API_KEY` from `.env` or environment variables via `python-dotenv` (never hardcoded or logged) and passes it through `requests`' `params=` dictionary.
- **Explicit Timeouts:** Uses a `(3.05, 10.0)` connect/read timeout tuple by default, overridable via `--timeout`.
- **Actionable Error Handling:** Maps `401`, `403`, `404`, `429` (including `Retry-After`), and `5xx` responses to clear user-facing messages.
- **Correct Exception MRO Ordering:** Catches `requests.exceptions.Timeout` before `requests.exceptions.ConnectionError` so `ConnectTimeout` is accurately reported as a timeout rather than a generic connection failure.
- **Local Failure Test Harness:** [`break_tests.py`](break_tests.py) spins up a local `MockOWM` HTTP server to exercise `401`, `404`, `429`, `503`, `ReadTimeout`, `ConnectTimeout`, connection-refused, and DNS failures.

## Repository Structure

```text
.
├── weather_cli.py     # Main CLI application
├── break_tests.py     # Local mock HTTP server & failure-mode test suite
├── FINDINGS.md        # Failure-mode test log and HTTP retry/auth write-up
├── requirements.txt   # requests>=2.31, python-dotenv>=1.0
├── .env.example       # OWM_API_KEY template
└── .gitignore         # Ignores .env and cache artifacts
```

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and add your OpenWeatherMap API key:

```env
OWM_API_KEY=your_api_key_here
```

## Usage

```bash
python weather_cli.py "Kochi"
python weather_cli.py "Springfield,US" --units imperial --timeout 5
```

**Options:**
- `city` — City name (e.g., `"Kochi"` or `"Springfield,US"`).
- `--units` — `metric` (default), `imperial`, or `standard`.
- `--timeout` — Request timeout in seconds.

## Running Failure-Mode Tests

```bash
python break_tests.py
```

See [`FINDINGS.md`](FINDINGS.md) for recorded test outputs, exception MRO analysis, and notes on HTTP idempotency and status codes.

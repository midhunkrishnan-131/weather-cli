# weather_cli.py — failure log and write-up

## How the failure cases were run

This sandbox's egress proxy does not allow `api.openweathermap.org`:

```
$ curl -D - https://api.openweathermap.org/data/2.5/weather?q=London&appid=x
HTTP/2 403
x-deny-reason: host_not_allowed
```

So the 401/404/429/5xx cases were run against a local server (`break_tests.py`)
that returns OpenWeatherMap's documented status codes and JSON bodies. The
timeout, connection-refused and DNS cases exercise the real network stack, so
those results are what you would see against any host. Run `break_tests.py`
yourself with a real key by pointing `base_url` at the live endpoint.

## Recorded results

| Case | Status / exception | Cause class | Exit |
|---|---|---|---|
| Valid key, known city | 200 | — | 0 |
| **Wrong API key** | **401** | `requests.exceptions.HTTPError` | 1 |
| **City does not exist** | **404** | `requests.exceptions.HTTPError` | 1 |
| **`timeout=0.001`, server slow to reply** | **`requests.exceptions.ReadTimeout`** | subclass of `Timeout` | 1 |
| **`timeout=0.001`, handshake stalled** | **`requests.exceptions.ConnectTimeout`** | subclass of `ConnectionError` *and* `Timeout` | 1 |
| Rate limited | 429 (`Retry-After: 60`) | `HTTPError` | 1 |
| Provider fault | 503 | `HTTPError` | 1 |
| Nothing listening on the port | `ConnectionError` (refused) | — | 1 |
| Unresolvable hostname | `ConnectionError` (DNS) | — | 1 |

Body returned for the bad key:
`{"cod": 401, "message": "Invalid API key. Please see .../faq#error401 ..."}`

Body returned for the unknown city: `{"cod": "404", "message": "city not found"}`

### The one real gotcha

`timeout=0.001` does not produce a single exception — it produces two,
depending on which phase is slow. `ReadTimeout` when the connection is made but
the body is slow; `ConnectTimeout` when the handshake itself stalls. The MRO
printed by the harness is the reason the `except` clauses in `fetch_weather`
are ordered the way they are:

```
ConnectTimeout -> ConnectionError -> Timeout -> RequestException
```

`ConnectTimeout` inherits from `ConnectionError` **before** `Timeout`, and
Python takes the first matching clause. Catching `ConnectionError` first would
silently swallow every connect timeout and report it as "check your internet
connection". `Timeout` must come first.

Not every provider agrees on these codes, either. OpenWeatherMap returns 404
for an unknown city; WeatherAPI.com returns **400** with its own `error.code`
in the body. Code against the provider you actually use.

---

## 1. Which HTTP methods are safe to retry, and why does it matter?

Retry the idempotent methods: GET, HEAD, OPTIONS, TRACE, PUT and DELETE. Each
produces the same server state whether it runs once or five times, so a
duplicate is harmless. POST and PATCH are not idempotent — retrying can create
a second order or apply a delta twice. This matters because a failed request is
ambiguous: a timeout tells you that no response arrived, not that nothing
happened. The server may have committed the write and lost the reply. For GET
that ambiguity is free; for POST it is a duplicate charge. Retry non-idempotent
calls only behind an idempotency key, and use exponential backoff with jitter
so retries do not synchronise into a thundering herd.

## 2. What is the difference between 401 and 403?

401 Unauthorized means the server does not know who you are: credentials are
missing, malformed, expired, or wrong. It is an authentication failure, and the
response must carry a `WWW-Authenticate` header telling the client how to
authenticate. Presenting valid credentials may fix it, so retrying with a
corrected key is sensible. 403 Forbidden means the server knows exactly who you
are and is refusing anyway: your identity lacks permission for this resource,
plan tier, region, or scope. It is authorisation, not authentication. Re-sending
credentials will not help — something must change on the account. Practically:
401 says "log in", 403 says "logging in again will not help you". In this CLI,
401 points at the .env key; 403 points at the subscription.

## 3. Why must you always set a timeout?

`requests` has no default timeout. Omit the argument and a call can block
forever — until the OS gives up, which on some kernels is hours. A single hung
socket takes the thread with it, and in a worker pool the pool drains one stuck
request at a time until nothing is left to serve healthy traffic. That turns a
slow dependency into your own outage, and slow is more common than down:
overloaded servers accept connections and then stall. A timeout converts an
unbounded hang into a catchable `Timeout` you can retry, fall back from, or
report. Set both halves — `(connect, read)` — because they fail for different
reasons, and keep the connect timeout short.

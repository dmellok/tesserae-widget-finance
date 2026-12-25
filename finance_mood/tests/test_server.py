"""Tests for finance_mood/server.py. No network, no real API key.

Run from the repo root: python -m pytest finance_mood/tests -q
"""

from __future__ import annotations

import datetime
import email.message
import importlib.util
import io
import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1] / "server.py"

# A week that ends the day before yesterday, which is what a new reply can
# look like. Invented numbers; the last two days of the week are a weekend.
END = datetime.date.today() - datetime.timedelta(days=2)
DAYS = [(END - datetime.timedelta(days=6 - i)).isoformat() for i in range(7)]
MENTIONS = [410, 395, 430, 120, 101, 388, 402]
MOODS = [44, 47, 51, 55, 53, 58, 62]


def load_server():
    spec = importlib.util.spec_from_file_location("finance_mood_server", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def chart(values=MENTIONS, days=DAYS):
    return {
        "success": True,
        "data": {
            "asset": {"class": "stock", "identifier": "AAPL", "name": "Apple Inc."},
            "kind": "mentions",
            "days": 7,
            "series": [{"date": d, "value": v} for d, v in zip(days, values, strict=True)],
        },
    }


def index(values=MOODS, days=DAYS):
    return {
        "success": True,
        "data": {
            "scope": "entity",
            "days": 7,
            "series": [
                {"day": d, "value": v, "label": None if v is None else "Neutral"}
                for d, v in zip(days, values, strict=True)
            ],
        },
    }


class Api:
    """Stands in for urllib.request.urlopen and remembers every request."""

    def __init__(self, mentions=None, mood=None, fail=None):
        self.mentions = mentions if mentions is not None else chart()
        self.mood = mood if mood is not None else index()
        self.fail = fail  # HTTP status, or an exception to raise
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if isinstance(self.fail, BaseException):
            raise self.fail
        if self.fail:
            raise urllib.error.HTTPError(
                request.full_url, self.fail, "nope", email.message.Message(), io.BytesIO(b"{}")
            )
        body = self.mentions if "get_chart_data" in request.full_url else self.mood
        return io.BytesIO(json.dumps(body).encode())


@pytest.fixture
def server(monkeypatch):
    monkeypatch.delenv("ASSETFEED_API_KEY", raising=False)
    return load_server()


def run(server, monkeypatch, tmp_path, api, options=None, settings=None, **ctx):
    monkeypatch.setattr(server.urllib.request, "urlopen", api)
    return server.fetch(
        options if options is not None else {"class": "stock", "tickers": "AAPL"},
        settings if settings is not None else {"api_key": "test-key"},
        ctx={"data_dir": str(tmp_path), **ctx},
    )


def query(request):
    parsed = urllib.parse.urlparse(request.full_url)
    return parsed.netloc + parsed.path, dict(urllib.parse.parse_qsl(parsed.query))


def test_asks_for_seven_days_with_a_bearer_key(server, monkeypatch, tmp_path):
    api = Api()
    run(server, monkeypatch, tmp_path, api)
    assert [query(r) for r in api.requests] == [
        (
            "api.assetfeed.com/api/v2/get_chart_data",
            {"class": "stock", "identifier": "AAPL", "kind": "mentions", "days": "7"},
        ),
        (
            "api.assetfeed.com/api/v2/get_market_index",
            {"class": "stock", "identifier": "AAPL", "days": "7"},
        ),
    ]
    assert api.requests[0].get_header("Authorization") == "Bearer test-key"
    # Not repeated to another host if the API ever redirects.
    assert "Authorization" not in api.requests[0].headers


def test_shows_the_latest_day_that_arrived(server, monkeypatch, tmp_path):
    result = run(server, monkeypatch, tmp_path, Api())
    (row,) = result["rows"]
    assert row["ticker"] == "AAPL"
    assert row["name"] == "Apple Inc."
    assert row["date"] == DAYS[-1]
    assert row["mentions"] == 402
    assert row["mood"] == 62
    assert row["mood_label"] == "Neutral"
    assert [d["mentions"] for d in row["days"]] == MENTIONS
    assert [d["mood"] for d in row["days"]] == MOODS


def test_a_null_day_stays_null(server, monkeypatch, tmp_path):
    moods = [44, 47, None, 55, 53, 58, None]
    api = Api(mood=index(moods))
    (row,) = run(server, monkeypatch, tmp_path, api)["rows"]
    assert row["mood"] is None
    assert row["mood_label"] is None
    assert [d["mood"] for d in row["days"]] == moods


def test_a_null_mention_count_is_not_zero(server, monkeypatch, tmp_path):
    api = Api(mentions=chart([410, 395, 430, 120, 101, 388, None]))
    (row,) = run(server, monkeypatch, tmp_path, api)["rows"]
    assert row["date"] == DAYS[-2]
    assert row["mentions"] == 388
    assert row["mood"] == 58
    assert row["days"][-1]["mentions"] is None


def test_key_from_the_environment(server, monkeypatch, tmp_path):
    monkeypatch.setenv("ASSETFEED_API_KEY", "env-key")
    api = Api()
    run(server, monkeypatch, tmp_path, api, settings={})
    assert api.requests[0].get_header("Authorization") == "Bearer env-key"


def test_no_key_means_no_request(server, monkeypatch, tmp_path):
    api = Api()
    result = run(server, monkeypatch, tmp_path, api, settings={})
    assert "ASSETFEED_API_KEY" in result["error"]
    assert api.requests == []


@pytest.mark.parametrize(
    "asset_class,typed,sent",
    [
        ("stock", "aapl", "AAPL"),
        ("etf", "spy", "SPY"),
        ("forex", "eur-usd", "EUR-USD"),
        ("crypto", "Bitcoin", "bitcoin"),
        ("commodity", "Gold", "gold"),
    ],
)
def test_ticker_case_per_class(server, monkeypatch, tmp_path, asset_class, typed, sent):
    api = Api()
    run(server, monkeypatch, tmp_path, api, options={"class": asset_class, "tickers": typed})
    assert query(api.requests[0])[1]["identifier"] == sent


def test_at_most_four_tickers_without_duplicates(server, monkeypatch, tmp_path):
    api = Api()
    result = run(
        server,
        monkeypatch,
        tmp_path,
        api,
        options={"class": "stock", "tickers": "aapl, MSFT,AAPL nvda, tsla, amzn"},
    )
    assert [r["ticker"] for r in result["rows"]] == ["AAPL", "MSFT", "NVDA", "TSLA"]
    assert len(api.requests) == 8


@pytest.mark.parametrize("tickers", ["", " , ", "../etc", "a&days=365"])
def test_bad_tickers_are_not_sent(server, monkeypatch, tmp_path, tickers):
    api = Api()
    result = run(server, monkeypatch, tmp_path, api, options={"class": "stock", "tickers": tickers})
    assert result["error"]
    assert api.requests == []


def test_a_day_of_cache(server, monkeypatch, tmp_path):
    api = Api()
    now = [1_000_000.0]
    monkeypatch.setattr(server.time, "time", lambda: now[0])
    first = run(server, monkeypatch, tmp_path, api)
    now[0] += 23 * 3600
    assert run(server, monkeypatch, tmp_path, api) == first
    assert len(api.requests) == 2
    now[0] += 2 * 3600
    run(server, monkeypatch, tmp_path, api)
    assert len(api.requests) == 4


def test_failed_refresh_keeps_the_older_reading(server, monkeypatch, tmp_path):
    now = [1_000_000.0]
    monkeypatch.setattr(server.time, "time", lambda: now[0])
    first = run(server, monkeypatch, tmp_path, Api())
    now[0] += 25 * 3600
    down = Api(fail=urllib.error.URLError("offline"))
    assert run(server, monkeypatch, tmp_path, down) == first
    # and it waits before asking again
    assert run(server, monkeypatch, tmp_path, down) == first
    assert len(down.requests) == 1


@pytest.mark.parametrize(
    "status,words",
    [
        (401, "key"),
        (403, "key"),
        (404, "AAPL"),
        (422, "AAPL"),
        (429, "requests"),
        (500, "AssetFeed"),
    ],
)
def test_errors_are_readable(server, monkeypatch, tmp_path, status, words):
    (row,) = run(server, monkeypatch, tmp_path, Api(fail=status))["rows"]
    assert words in row["error"]
    assert "HTTPError" not in row["error"]


def test_errors_are_cached_for_an_hour(server, monkeypatch, tmp_path):
    api = Api(fail=429)
    now = [1_000_000.0]
    monkeypatch.setattr(server.time, "time", lambda: now[0])
    run(server, monkeypatch, tmp_path, api)
    run(server, monkeypatch, tmp_path, api)
    assert len(api.requests) == 1
    now[0] += 3700
    run(server, monkeypatch, tmp_path, api)
    assert len(api.requests) == 2


def test_a_refused_key_is_not_cached(server, monkeypatch, tmp_path):
    run(server, monkeypatch, tmp_path, Api(fail=401))
    (row,) = run(server, monkeypatch, tmp_path, Api())["rows"]
    assert row["mentions"] == 402


@pytest.mark.parametrize(
    "body",
    [
        {"success": False},
        {"success": True, "data": None},
        {"success": True, "data": {"series": []}},
        {"success": True, "data": {"series": [{"date": "2026-01-01", "value": None}]}},
        [],
    ],
)
def test_reply_without_data(server, monkeypatch, tmp_path, body):
    (row,) = run(server, monkeypatch, tmp_path, Api(mentions=body))["rows"]
    assert row["error"]


def test_mentions_still_show_when_the_index_fails(server, monkeypatch, tmp_path):
    api = Api(mood={"success": False})
    (row,) = run(server, monkeypatch, tmp_path, api)["rows"]
    assert row["mentions"] == 402
    assert row["mood"] is None


@pytest.mark.parametrize(
    "status, code, words",
    [
        (401, "invalid_api_key", "refused the API key"),
        (403, "tier_restricted", "use 7 or fewer"),
        (403, "account_blocked", "refused the API key"),
        (429, "credits_exhausted", "no requests left"),
        (429, "insufficient_credits", "no requests left"),
        (429, "rate_limited", "no requests left"),
        (429, "too_many_invalid_keys", "refused the API key"),
    ],
)
def test_refusals_use_the_error_code(server, monkeypatch, tmp_path, status, code, words):
    body = {"success": False, "error": {"code": code, "message": "x"}}

    def refuse(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url,
            status,
            "nope",
            email.message.Message(),
            io.BytesIO(json.dumps(body).encode()),
        )

    out = run(server, monkeypatch, tmp_path, refuse)
    assert words in out["rows"][0]["error"]


@pytest.mark.parametrize("chosen, sent", [(None, 7), ("30", 30), ("365", 365), ("11", 7)])
def test_days_option(server, monkeypatch, tmp_path, chosen, sent):
    api = Api()
    options = {"tickers": "AAPL"}
    if chosen:
        options["days"] = chosen
    run(server, monkeypatch, tmp_path, api, options=options)
    assert [query(r)[1]["days"] for r in api.requests] == [str(sent), str(sent)]


def test_each_range_has_its_own_cache(server, monkeypatch, tmp_path):
    api = Api()
    for days in ("7", "30", "30"):
        run(server, monkeypatch, tmp_path, api, options={"tickers": "AAPL", "days": days})
    assert len(api.requests) == 4


def test_an_older_reading_says_why_it_was_not_refreshed(server, monkeypatch, tmp_path):
    run(server, monkeypatch, tmp_path, Api())
    (cache,) = tmp_path.rglob("stock_AAPL_7.json")
    entry = json.loads(cache.read_text(encoding="utf-8"))
    entry["ok_at"] = 0
    cache.write_text(json.dumps(entry), encoding="utf-8")

    refused = Api(fail=429)
    row = run(server, monkeypatch, tmp_path, refused)["rows"][0]
    assert row["mentions"] == MENTIONS[-1]
    assert "no requests left" in row["note"]

    later = Api()
    again = run(server, monkeypatch, tmp_path, later)["rows"][0]
    assert later.requests == []
    assert "no requests left" in again["note"]


def test_missing_sentiment_says_why(server, monkeypatch, tmp_path):
    ok = Api()

    def api(request, timeout=None):
        if "get_market_index" in request.full_url:
            raise urllib.error.HTTPError(
                request.full_url, 429, "nope", email.message.Message(), io.BytesIO(b"{}")
            )
        return ok(request, timeout)

    row = run(server, monkeypatch, tmp_path, api)["rows"][0]
    assert row["mentions"] == MENTIONS[-1]
    assert row["mood"] is None
    assert "no requests left" in row["note"]

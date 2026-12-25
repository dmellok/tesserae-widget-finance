"""finance_mood, daily mentions and sentiment via the AssetFeed API.

Needs an API key: the widget's "AssetFeed API key" setting, or the
ASSETFEED_API_KEY environment variable. The widget shows 7 days unless its
"History" option asks for more, which needs a key that includes it. Docs:
https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=tesserae-widget-finance

The figures are one value per UTC day and can be a couple of days behind,
so the widget shows whatever date actually arrived. Each ticker takes two
requests, cached for a day.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API = "https://api.assetfeed.com/api/v2/"
DEFAULT_DAYS = 7
ALLOWED_DAYS = (7, 14, 30, 90, 180, 365)
REFUSED_KEY = "AssetFeed refused the API key."
MAX_TICKERS = 4
CACHE_TTL_S = 24 * 3600
PARTIAL_TTL_S = 6 * 3600  # mentions arrived, sentiment didn't
ERROR_TTL_S = 3600
HTTP_TIMEOUT_S = 12
USER_AGENT = "tesserae/0.1 (+finance_mood)"
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,59}$")
CLASSES = ("stock", "etf", "crypto", "forex", "commodity")
SLUG_CLASSES = ("crypto", "commodity")  # lowercase slugs, the rest are symbols


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


def _error_code(err: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(err.read().decode("utf-8"))["error"]["code"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _get(endpoint: str, params: dict[str, Any], key: str) -> dict[str, Any]:
    req = urllib.request.Request(
        API + endpoint + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    req.add_unredirected_header("Authorization", f"Bearer {key}")
    ticker = params["identifier"]
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        code = _error_code(err)
        if code == "too_many_invalid_keys":
            raise ApiError(REFUSED_KEY, 401) from err
        if err.code == 403 and code == "tier_restricted":
            raise ApiError(
                "AssetFeed: this key does not include that many days, use 7 or fewer.",
                err.code,
            ) from err
        if err.code in (401, 403):
            raise ApiError(REFUSED_KEY, err.code) from err
        if err.code in (404, 422):
            raise ApiError(f"No data for {ticker}.", err.code) from err
        if err.code == 429:
            raise ApiError("AssetFeed: this key has no requests left for now.", err.code) from err
        raise ApiError("AssetFeed is not answering right now.", err.code) from err
    except (OSError, ValueError) as err:
        raise ApiError("Couldn't reach AssetFeed.") from err
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or payload.get("success") is not True:
        raise ApiError(f"No data for {ticker}.")
    return data


def _number(value: Any) -> int | float | None:
    """A null stays None: it means "no reading", never zero."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def _points(data: dict[str, Any], date_field: str, limit: int) -> list[dict[str, Any]]:
    series = data.get("series")
    if not isinstance(series, list):
        return []
    points = [p for p in series if isinstance(p, dict) and isinstance(p.get(date_field), str)]
    return sorted(points, key=lambda p: p[date_field])[-limit:]


def _load(asset_class: str, ticker: str, key: str, span: int) -> tuple[dict[str, Any], bool]:
    """Fetch one asset. Returns the row and whether sentiment arrived."""
    params: dict[str, Any] = {"class": asset_class, "identifier": ticker}
    chart = _get("get_chart_data", {**params, "kind": "mentions", "days": span}, key)
    days = [
        {"date": p["date"], "mentions": _number(p.get("value")), "mood": None}
        for p in _points(chart, "date", span)
    ]
    counted = [d for d in days if d["mentions"] is not None]
    if not counted:
        raise ApiError(f"No data for {ticker}.")

    moods: dict[str, tuple[Any, Any]] = {}
    complete = True
    note = ""
    try:
        index = _get("get_market_index", {**params, "days": span}, key)
        for point in _points(index, "day", span):
            moods[point["day"]] = (_number(point.get("value")), point.get("label"))
    except ApiError as err:
        complete = False
        if err.status in (401, 403, 429):
            note = str(err)
    for day in days:
        day["mood"] = moods.get(day["date"], (None, None))[0]

    latest = counted[-1]
    mood, label = moods.get(latest["date"], (None, None))
    asset = chart.get("asset")
    name = asset.get("name") if isinstance(asset, dict) else None
    row = {
        "ticker": ticker,
        "name": name or ticker,
        "date": latest["date"],
        "mentions": latest["mentions"],
        "mood": mood,
        "mood_label": label if mood is not None and isinstance(label, str) else None,
        "days": days,
    }
    if note:
        row["note"] = note
    return row, complete


def _row(
    asset_class: str, ticker: str, key: str, data_dir: Path, fresh: bool, span: int
) -> dict[str, Any]:
    cache = data_dir / f"{asset_class}_{ticker}_{span}.json"
    try:
        entry = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entry = {}

    now = time.time()
    row = entry.get("row")
    if not fresh:
        if row and now - entry.get("ok_at", 0) < entry.get("ttl", CACHE_TTL_S):
            return row
        if now - entry.get("err_at", 0) < entry.get("err_ttl", 0):
            if row:
                return {**row, "note": entry["error"]} if entry.get("limited") else row
            return {"ticker": ticker, "error": entry["error"]}

    try:
        row, complete = _load(asset_class, ticker, key, span)
    except ApiError as err:
        # A refused key has to be seen and fixed, so it is never cached or
        # covered up by an older reading.
        if err.status == 401 or str(err) == REFUSED_KEY:
            return {"ticker": ticker, "error": str(err)}
        entry["error"] = str(err)
        entry["err_at"] = now
        entry["err_ttl"] = CACHE_TTL_S if err.status in (404, 422) else ERROR_TTL_S
        entry["limited"] = err.status in (403, 429)
        row = entry.get("row")
        if row and entry["limited"]:
            row = {**row, "note": str(err)}
        row = row or {"ticker": ticker, "error": str(err)}
    else:
        entry = {"row": row, "ok_at": now, "ttl": CACHE_TTL_S if complete else PARTIAL_TTL_S}

    with contextlib.suppress(OSError):
        cache.write_text(json.dumps(entry), encoding="utf-8")
    return row


def fetch(
    options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]
) -> dict[str, Any]:
    asset_class = options.get("class", "stock")
    if asset_class not in CLASSES:
        asset_class = "stock"

    typed = [t for t in re.split(r"[,\s]+", str(options.get("tickers") or "")) if t]
    tickers = [t.lower() if asset_class in SLUG_CLASSES else t.upper() for t in typed]
    tickers = list(dict.fromkeys(tickers))[:MAX_TICKERS]
    if not any(SAFE.match(t) for t in tickers):
        return {"error": "Set a ticker, for example AAPL or bitcoin."}

    key = str(settings.get("api_key") or os.environ.get("ASSETFEED_API_KEY") or "").strip()
    if not key:
        return {"error": "Add an AssetFeed API key in the widget settings or ASSETFEED_API_KEY."}

    chosen = str(options.get("days") or DEFAULT_DAYS)
    span = int(chosen) if chosen in map(str, ALLOWED_DAYS) else DEFAULT_DAYS

    data_dir = Path(ctx["data_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    fresh = bool(ctx.get("fresh"))
    rows = [
        _row(asset_class, t, key, data_dir, fresh, span)
        if SAFE.match(t)
        else {"ticker": t[:12], "error": "Not a valid ticker."}
        for t in tickers
    ]
    return {"rows": rows}

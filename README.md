# finance widget bundle for Tesserae

Crypto, stock, FX, and mentions/sentiment widgets. Free data sources (CoinGecko, frankfurter.app, Twelve Data); some require an API key.

Drop into [Tesserae](https://github.com/dmellok/tesserae) via Settings → Widgets → Browse community widgets.

## Folders shipped

- `finance_crypto`
- `finance_currency`
- `finance_mood`
- `finance_stock`

## finance_mood

Daily mentions and the AssetFeed Sentiment Index (0 to 100) for up to four
tickers, with the last 7 days as bars. The "History" option of the widget
shows 14 to 365 days where your key includes them. Data from the
[AssetFeed API](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=tesserae-widget-finance), which needs an API key:
paste it into the widget's settings, or set `ASSETFEED_API_KEY` in the
environment Tesserae runs in.

The figures are one value per UTC day and can be a couple of days behind, so
the widget prints the date it is showing. A day with too few posts to score
has no sentiment value. Each ticker takes two requests, cached for a day. If
the key is refused, does not include the chosen history or has no requests
left, the widget says so.

It reports what people write about an asset, not market quotes, and it is not
a trading signal.

Tests (no network): `python -m pytest finance_mood/tests`

## License


AGPL-3.0-or-later. See [LICENSE](LICENSE).


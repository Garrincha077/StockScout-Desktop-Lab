# Audit — backend stanja i Faza 1 P0 nalazi/popravci

**Period audita:** 2026-05-18
**Snimka loga:** `logs/scout.log` (3,164 linije, raspon 2026-05-17T22:10 → 23:41)
**Snimka cachea:** `data/cache/yfinance/daily/*.parquet` (3,798 datoteka na disku)

---

## 1. Coverage nalazi (prije popravka)

| Mjera | Brojka | Bilješka |
|---|---|---|
| Universe size (run 2026-05-15) | 5,186 | iz `run_metadata.json` |
| yfinance "Too Many Requests" – ukupno linija | 2,762 | u logu |
| Jedinstveni tickeri pogođeni rate-limitom | 2,762 | 53% univerzuma |
| `Duplicate column names` errori – linije | 163 | uključuje AAPL, NVDA, MSFT, AMD, GOOGL, AMZN, AVGO, AMGN, BABA, BAC, BKNG, COST, CRM, DDOG, COIN, INTU, JPM, LLY, MCD, JD, HD, F, ISRG, FTNT, DKNG, HOOD, DIS, ANET, ABBV, BAC, AAPL i druge |
| Parquet datoteke trenutno na disku | 3,798 daily + 3,812 weekly | end_date svuda 2026-05-15 |
| Datoteke <100 redaka | 131 | vjerojatno recent IPOs ili failed fetches |
| Datoteke <250 redaka | 188 | insufficient_history za većinu setupova |
| `fallback_used` | 0 | jer je fallback bio `csv`, neupotrebljiv |
| Validation OK | 30/30 | samo top 30 po `top_n_to_validate`, nije reprezentativno |

Mega-cap parquet su prisutni u cacheu (`AAPL.parquet`, `NVDA.parquet` itd., svaki 502 retka, end=2026-05-15) — fetch je u nekom kasnijem pokušaju uspio kroz retry, ali generirao tisuće warninga prije toga.

**Realno pokriće zadnjeg full runa: ~73%** (3,798 cached / 5,186 universe), ne 100% kako sugerira `run_metadata.json::prefilter_passed`/`fallback_used`.

---

## 2. Glavni uzroci

1. **yfinance bot-detect rate-limit** s `max_workers=12` i `retry_backoff=2.0s` — Yahoo blokira nekoliko sekundi nakon ~3 paralelnih requesta.
2. **Duplicate column** bug: čak i kad se koristi `yf.Ticker().history()` (kako tvrdi HANDOFF #2), neke iteracije vraćaju MultiIndex columns koje legacy `normalize_ohlcv` nije flattenirao niti dedup-ao.
3. **`fallback_provider: csv`** ne može hvatati nepoznate tickere → kad yfinance padne, ticker je izgubljen.
4. **Cache index column** je pisan kao `'Date'` (yfinance default `DatetimeIndex.name`) umjesto očekivanog `'date'` — sekundarni alati nisu mogli čitati cache po imenu kolone.

---

## 3. Popravci (Faza 1 P0)

| Promjena | Mjesto | Učinak |
|---|---|---|
| Defensive MultiIndex flatten + duplicate dedup | [src/stock_scout/data/base.py](src/stock_scout/data/base.py)`::normalize_ohlcv` | duplicate-column bug eliminiran neovisno o izvoru |
| Token-bucket rate limiter (2 req/s global) | [src/stock_scout/data/providers/yfinance_provider.py](src/stock_scout/data/providers/yfinance_provider.py)`::_TokenBucket` | sustavna RPS granica, dijeljena između worker thread-ova |
| Pool-wide pause na N konsekutivnih rate-limita | `_PoolPause` | nakon 10 hitova zaredom cijeli pool spava 5 min |
| Rate-limit-aware retry (60s ± jitter) | `_download` retry loop | umjesto tipičnog 2s exponential backoff |
| `curl_cffi.requests.Session(impersonate="chrome")` | `YFinanceDataProvider._build_session` | TLS handshake izgleda kao Chrome → manji bot-block |
| `max_workers` snižen 12 → 4 | [config/config.yaml](config/config.yaml) | manje paralelnih hitova |
| `fallback_provider: csv` → `alpaca`, dodan `tertiary_fallback_provider: tiingo` | [config/config.yaml](config/config.yaml) + schema + orchestrator | tickeri koje yfinance odbije sad realno dobivaju spasioca |
| `RunStats` proširen: tickers_fetched_primary/fallback/tertiary, tickers_failed_all_providers, coverage_pct, data_status | [src/stock_scout/pipeline/orchestrator.py](src/stock_scout/pipeline/orchestrator.py) | eksplicitne fetch metrike u `run_metadata.json` |
| Hard gate `data_status` (OK/PARTIAL/FAILED) — AI ranker se preskače ako PARTIAL/FAILED | [src/stock_scout/cli.py](src/stock_scout/cli.py)`::_persist_and_rank` | ne troši se LLM cost na nepouzdanim podacima |
| Cache `'Date'` → `'date'` normalizacija pri pisanju + tolerant čitanje | [src/stock_scout/data/cache.py](src/stock_scout/data/cache.py) | sekundarni alati mogu čitati kolonu bez case-pogađanja |
| Pre-fetch negative-cache iz postojećih parqueta | [src/stock_scout/data/universe_filter.py](src/stock_scout/data/universe_filter.py) | 2,259 tickera (60%) eliminirano prije fetch-a (price<$5, volume<300k, dvol<$5M, bars<250) |
| `scout universe filter` / `scout universe health` / `scout cache verify` CLI | [src/stock_scout/cli.py](src/stock_scout/cli.py) | operativni alati |
| `DataQualityChecker` (frame + cross-provider) + 10 testova | [src/stock_scout/data/quality.py](src/stock_scout/data/quality.py), [tests/unit/test_quality.py](tests/unit/test_quality.py) | otkriva gaps, NaN, stale, suspicious_jumps, duplicate dates, cross-provider mismatch |
| Hypothesis property tests za no-lookahead | [tests/unit/test_no_lookahead_hypothesis.py](tests/unit/test_no_lookahead_hypothesis.py) | SMA / EMA / RSI / ATR / range_contraction / vcp_score svi prošli 20 random seedova |
| Integration testovi providera (yfinance / alpaca / tiingo / fmp) | [tests/integration/test_providers_health.py](tests/integration/test_providers_health.py) | svih 6 testova zelenih live (uključujući regression test za duplicate-column) |

`pyproject.toml` updejtan: dodan `curl_cffi>=0.7`. `hypothesis>=6.100` installiran u venv.

---

## 4. Provider stanje (live, 2026-05-18 17:30)

| Provider | Health | Limiti | Free tier ima | Free tier nema |
|---|---|---|---|---|
| **yfinance** | ✓ | unofficial; aggressive rate-limit | EOD daily, weekly, fast_info quote | bulk screener |
| **alpaca** | ✓ | 200 req/min free | EOD, intraday, quotes, paper trading | live news feed (paid) |
| **tiingo** | ✓ | 500 req/hr free | EOD, quotes | intraday bulk (paid) |
| **fmp** | ✓ | 250 req/dan free | quote, single-ticker historical, profile | bulk screener (vraća 402), stock-list (402), bulk sectors (402) |
| **ibkr** | – | TWS mora biti up | live + delayed quotes, positions, account | – |
| **csv** | – | lokalne datoteke | manual fixtures | dinamičke tickere |

**Zaključak za pre-fetch trimming:** FMP screener je paid; primarni mehanizam ostaje *negative-cache iz postojećih cached parqueta*. Future upgrade: ako user prijeđe na FMP Starter ($14/mj) ili Pro, dodati FMP bulk-screener pristup.

---

## 5. Verifikacija (poslije popravka, 2026-05-18)

| Test | Rezultat |
|---|---|
| Full unit suite | 48 zelenih (`pytest tests/unit/`) |
| Integration suite | 6 zelenih (`pytest tests/integration/ -m integration`) |
| Live mega-cap fetch (10 tickera, 30 dana) | 10/10 OK, 5.3s, zero rate-limit warninga, zero duplicate-column eventa |
| Smoke run (100 ticker hand-picked) | 100% coverage, data_status=OK, 99 primary + 1 fallback, 26 kandidata, 26 validation OK, ~100s scan |
| Cache verify (500 sample) | 225 clean / 275 warning-only / 0 errors (warninzi: 231 suspicious_jump = vjerojatno earnings gapovi, 45 insufficient_history, 12 trading_day_gap) |
| Universe filter dry-run | 3,798 cache files → 2,259 (59.5%) excluded; razlozi: 931 price, 915 volume, 319 bars, 94 dvol |

---

## 6. Otvorena pitanja / sljedeći koraci

1. **Pravi full run protiv 5,186 universe** s novim throttlingom i negative-cacheom — očekivano: ~3,000 fetchova, coverage ≥95%, trajanje 20–30 min (ne 90). Treba pokrenuti i validirati prije Faze 3.
2. **Suspicious_jump cluster (231 od 500)** — više nego očekivano. Provjeriti da li su to legitimni earnings gapovi (treba +volume detection razlikovati od split-divergence) ili nešto stvarno krivo u cacheu. Možda threshold tuning u `QualityCheckConfig`.
3. **Faza 1 ostatak gotov, Faza 2 može krenuti** — `docs/METHODOLOGY.md` spec za GLB / Minervini-VCP / Weinstein / Tight, kojeg će čitati Faza 3 rewrite.

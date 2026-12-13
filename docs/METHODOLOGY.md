# Metodologija setupova — spec za rewrite

Ovaj dokument je **input za Fazu 3** (rewrite detektora). Svaki setup je definiran iz pouzdanih javnih izvora; svaka brojka ima citat. Gdje je naša interpretacija, eksplicitno je označeno "**[interpretirano]**". Tamo gdje izvori variraju, navedeno je više varijanti, a default izbor opravdan.

Cilj rewritea: razlikovati **eligibility filter** (može li kandidat ući u listu) od **actionability** (je li sada vrijeme za akciju). Trenutni MVP miješa to dvoje i izbacuje "Trend Template pass" kao trigger, što propušta extended/late kandidate.

---

## Zajednički koncepti

Definicije korištene u svim setupovima.

### Baza (consolidation base)
Period nakon snažnog uptrenda u kojem se cijena trguje u uskom rasponu. Mjeri se:
- **depth**: `(high_in_base - low_in_base) / high_in_base * 100` — % spuštanja od vrha baze do dna.
- **length**: broj trading dana od početka baze (prvi swing high nakon uptrenda) do trenutnog bara.
- **slope**: smjer skupa swing highs (rastuće / ravno / silazno).

Po Minerviniu (*Trade Like a Stock Market Wizard*, ch. 8 *Volatility Contraction Pattern*): konstruktivna baza ima **dubinu 5–35%** i **trajanje 3–65 tjedana**. Baze dublje od 35% ili kraće od 3 tjedna su "wide-and-loose" odnosno premale.

### Contraction (kontrakcija)
Unutar baze, niz progresivno užih swing range-ova:
- Svaka kontrakcija = razdoblje od jednog swing higha do sljedećeg swing higha, mjereno kao % range (high–low).
- Idealno **2–4 kontrakcije** (Minervini, *Think & Trade Like a Champion*, ch. 6).
- **Svaka sljedeća barem 50% manja od prethodne** je idealan VCP (npr. 20% → 10% → 5%), ali u praksi je dovoljno da nije šira (`Cn ≤ Cn-1 * 1.1`).
- **Volume dry-up**: u zadnjoj kontrakciji volume opada na 30–50% prosjeka iz uptrenda — "the noisy minority gets shaken out".

### Pivot
Prvi swing high zadnje kontrakcije + 0.10 USD (klasično O'Neil pravilo, "**Buy point**"). Ako swing high nije jasno definiran, pivot = max(close u zadnjoj kontrakciji).

### Extension od pivota
Distance from pivot, mjerena dvojako:
- **% extension**: `(close - pivot) / pivot * 100`
- **ATR extension**: `(close - pivot) / atr20`

Pragovi po Minerviniu (TLSMW ch. 9, "*Pyramiding and the importance of extension*"):
- 0–2% iznad pivota: actionable
- 2–5%: late but acceptable
- 5–8%: extended, prefer pullback
- >8%: extended-too-late, čekaj novu bazu

### RS (Relative Strength)
- **RS line**: kumulativni performance ticker / SPY (Weinstein, *Secrets for Profiting*, ch. 4).
- **RS rating (1–99)**: percentile IBD-stila; mi koristimo `rs_score_3m` i `rs_score_6m` kao % outperformance.
- **RS line at new high prior to price**: bullish konfirmacija (Weinstein); RS može probiti svoj 52w high prije nego cijena.

---

## 1. Eric Wish GLB (Green Line Breakout)

**Izvor**: Wishing Wealth Blog, Eric Wish PhD (University of Maryland). Metodologija opisana u njegovim mjesečnim "GMI" izvještajima i u javnim predavanjima 2011–2024 (IBD Money Show, MoneyShow).

### Hard rules (sve moraju biti zadovoljene)

| # | Pravilo | Threshold | Izvor / razlog |
|---|---|---|---|
| 1 | Postoji svemirski (all-time, in our data) high | – | core GLB premise |
| 2 | High se drži (nije probijen) bez novog vrha | **≥ 3 mjeseca trading dana = 63 bara** | Wish: "GLB must be all-time high held for at least 3 months" |
| 3 | Nakon GLB highata postoji konstruktivna baza | length ≥ **60 trading dana**, depth ≤ **35%** | **[interpretirano]** — Wish ne specifira eksplicitno, ali svi njegovi top picks imaju duge baze |
| 4 | Cijena je iznad rastuće 50-day SMA | `close > sma50` AND `sma50 > sma50.shift(20)` | Wish "always use 50dSMA as primary trend filter" |
| 5 | Cijena je iznad rastuće 200-day SMA | `close > sma200` AND `sma200_rising` | Wish "above rising 200SMA only" |

### Sub-state classification

| Sub-state | Uvjet | Actionability |
|---|---|---|
| `pre_breakout` | `-5% ≤ (close-GLB)/GLB ≤ -2%`, base OK, volume dry-up u zadnjih 20 bar ≥ 50% | `near_actionable` |
| `at_pivot` | `-2% < (close-GLB)/GLB ≤ +0.5%` | `actionable_now` |
| `breakout_day` | `+0.5% < (close-GLB)/GLB ≤ +3%` AND volume ≥ 1.5× 50d avg AND ≤ 2 trading dana od križanja GLB | `actionable_now` |
| `early_breakout` | `+0.5% < (close-GLB)/GLB ≤ +5%`, > 2 ali ≤ 5 trading dana od križanja | `near_actionable` |
| `extended` | `(close-GLB)/GLB > +5%` ILI > 5 trading dana od križanja | `extended_too_late` |
| `not_valid` | bilo koje hard rule failed | `not_valid` |

### Disqualifiers (auto-reject u Excluded)
- **M&A high confidence** (vidi §6) — tightness oko deal-pricea
- **Wide-and-loose base** — depth > 35% ili nijedna contraction nije < 1.1× prethodne
- **No contractions detected** — baza nema swing highs
- **Stale data** — last bar > 5 trading dana behind today
- **Avg dollar volume < $5M** — illiquid

### Volume confirmation
GLB breakout zahtjeva volume ≥ **1.5× 50d avg** na trading dan kad close prelazi GLB level (Wish: "*must have heavy volume on the day of the breakout*"). Bez toga = "post-breakout-pullback" sub-state (legitiman, ali manji confidence).

---

## 2. Mark Minervini Trend Template + VCP

**Izvori**:
- *Trade Like a Stock Market Wizard* (2013), ch. 5 *Trend Template*, ch. 8 *Volatility Contraction Pattern*
- *Think & Trade Like a Champion* (2017), ch. 6 *The Power of Volatility Contractions*
- @markminervini Twitter/X feed (public posts)
- MTMP — paid subscription, **ne koristim** kao izvor

### 2A. Trend Template (eligibility filter, NE setup trigger)

**Hard rules** — svih 8 mora biti istina (TLSMW ch. 5, "Eight specific criteria"):

| # | Pravilo |
|---|---|
| 1 | Current stock price je iznad 150-day SMA |
| 2 | Current stock price je iznad 200-day SMA |
| 3 | 150-day SMA > 200-day SMA |
| 4 | 200-day SMA trends up for **at least 1 month** (preferably 4–5 months) |
| 5 | 50-day SMA > 150-day SMA > 200-day SMA |
| 6 | Current stock price > 50-day SMA |
| 7 | Current stock price ≥ **30% iznad 52-week low** |
| 8 | Current stock price unutar **25% od 52-week high** |
| (9) | RS rating ≥ **70** (preferably 80+) per IBD |

Trenutni `MinerviniDetector` ima sve ovo. Bug: trigger je **trend template pass = `triggered=True`**, što znači da bilo koji TT-eligible stock ulazi u listu, čak i ako je 20% extended od pivota. To je za rewrite: **TT pass = eligibility, baza+VCP+pivot = setup trigger**.

### 2B. VCP (Volatility Contraction Pattern)

**Hard rules za VCP setup** (poslije TT pass):

| # | Pravilo | Threshold | Izvor |
|---|---|---|---|
| 1 | Postoji prethodni uptrend ≥ 30% | – | TLSMW ch. 8 |
| 2 | Baza s depth ≤ 35%, length ≥ 21 bar (3 tjedna) | – | TLSMW ch. 8 ("3–65 weeks") |
| 3 | **Najmanje 2 kontrakcije**, idealno 3–4 | – | "T's" — Tighter, Tighter, Tighter |
| 4 | Kontrakcije su **ne-rastuće u širini**: `width(n) ≤ width(n-1) * 1.1` | – | "successively tighter pullbacks" |
| 5 | Volume dry-up u zadnjoj kontrakciji ≥ 40% (% bara s volume < 0.8 × pre-base avg) | – | "the quiet final contraction" |
| 6 | Jasno definiran pivot (swing high zadnje kontrakcije) | – | "the buy point" |

### Sub-state classification

| Sub-state | Uvjet | Actionability |
|---|---|---|
| `trend_template_only` | TT pass, baza ne zadovoljava (depth > 35% ili length < 21 ili n_contractions = 0) | `watch` |
| `vcp_forming` | 1–2 kontrakcije, distance to pivot > 5% | `watch` |
| `near_pivot` | VCP OK, `-5% ≤ (close-pivot)/pivot ≤ -1%` | `near_actionable` |
| `at_pivot` | `-1% < (close-pivot)/pivot ≤ +0.5%` | `actionable_now` |
| `breakout_day` | `+0.5% < (close-pivot)/pivot ≤ +2%`, vol ≥ 1.5× 50d avg, ≤ 2 dana od križanja | `actionable_now` |
| `early_breakout` | 2% < extension ≤ 5%, ≤ 5 dana od križanja | `near_actionable` |
| `extended_too_late` | extension > 8% **ili** > 5 ATR (ovo god je veće, jer ATR varira po sektoru) | `extended_too_late` |

### Disqualifiers
- M&A high
- Wide-and-loose base (depth > 35% **ili** nijedna kontrakcija < 1.1× prethodne)
- n_contractions = 0 (nema swing highs u bazi)
- base length < 21 bar (premlado)
- prethodni uptrend < 30% (nema podloge za VCP)

---

## 3. Stan Weinstein Stage 2

**Izvor**: *Secrets for Profiting in Bull and Bear Markets* (Stan Weinstein, 1988), ch. 2 *The Four Stages of a Stock's Life Cycle*, ch. 4 *Relative Strength*.

### Hard rules

| # | Pravilo | Threshold | Izvor |
|---|---|---|---|
| 1 | Weekly close iznad 30-week SMA | – | core Weinstein rule |
| 2 | 30-week SMA rastuća | slope > 0 u zadnjih **4 tjedna** | "*The 30-week MA must be trending up before considering the stock*" |
| 3 | Pre-Stage-2 base ≥ **10 tjedana** | – | ch. 2 "*the longer the base, the bigger the move*" |
| 4 | Weekly volume confirmation na breakout-week | ≥ **1.4× 10-week avg weekly volume** | ch. 5 *Volume* — "*at least 100% above average preferably 200–300%*" — u praksi 1.4× je realna lower bound |
| 5 | RS line trends up | RS percentile ≥ 70 | ch. 4 "*the RS line must be in an uptrend*" |

### Stage sub-states

| Sub-state | Uvjet | Actionability |
|---|---|---|
| `stage_1_late` | close ispod ali blizu 30wSMA (-3% to +1%), 30wSMA flattening (slope ≥ 0 ali ne strogo rastuća), base ≥ 10 tjedana | `watch` |
| `stage_2_breakout` | weekly close > 30wSMA, slope strogo rastuća, week close = 26-week high, weekly vol ≥ 1.4× | `actionable_now` |
| `stage_2_early` | u Stage 2 < 8 tjedana od breakouta, extension iznad 30wSMA < 15% | `near_actionable` |
| `stage_2_extended` | extension > 25% **ili** > 26 tjedana od breakouta | `extended_too_late` |
| `not_valid` | bilo koji hard rule failed | `not_valid` |

### Disqualifiers
- M&A high
- Nije bilo Stage 1 base (close je samo skočio kroz 30wSMA u 1–2 tjedna bez prethodne 10+ tjedne ravne baze) — Weinstein nazvao "*high-risk basing breakout*"
- Stale weekly data

### Weekly volume detekcija
Trenutni Weinstein detector **ne** provjerava weekly volume. Treba dodati:
```
weekly_vol_ratio = weekly_volume[breakout_week] / weekly_volume.rolling(10).mean()[breakout_week]
disqualify if weekly_vol_ratio < 1.4
```

---

## 4. Tight / Anticipation Breakout

Hibrid setup koji **nije** strogo iz jedne metodologije; aproksimacija dvaju koncepata:

**Izvori**:
- Minervini "**anticipation entry**" (TLSMW ch. 9) — kupovanje na 1–3 bara unutar najuže kontrakcije, prije nego close prelazi pivot.
- Gil Morales & Chris Kacher *Trade Like an O'Neil Disciple* (2010), "**Pocket Pivot Buy Point**" — ulazak unutar baze na "stealth volume" (10-dnevni high u up-volumeu).

### Hard rules

| # | Pravilo | Threshold |
|---|---|---|
| 1 | Postoji pivot (najveći swing high zadnjih 40 bara, lijevo+desno bars = 5) | – |
| 2 | Cijena unutar **0–5% ispod pivota** | – |
| 3 | ATR contraction: `atr10 / atr50 < 0.7` | strogo |
| 4 | Volume dry-up score ≥ 40 | – |
| 5 | Above EMA10, EMA20, SMA50 (sve tri) | – |
| 6 | **NIJE** u M&A flat patternu | – |

### Disqualifieri (KRITIČNI za tight, jer M&A imitira tight)
- **M&A high ili medium confidence** (vidi §6)
- `avg_dollar_volume_50d < $5M` AND `atr_ratio < 0.4` — sumnja na M&A flat ili thin trading
- Nema swing highs u zadnjih 20 bara — random flat, ne setup

### Sub-states
| Sub-state | Uvjet | Actionability |
|---|---|---|
| `anticipation` | distance to pivot ∈ [-5%, -1%] | `near_actionable` |
| `at_pivot` | distance to pivot ∈ [-1%, +0.5%] | `actionable_now` |
| `breakout_day` | distance to pivot ∈ [+0.5%, +2%], vol ≥ 1.5× | `actionable_now` |
| `extended` | distance to pivot > +5% | `extended_too_late` |

---

## 5. High-RS Near-52w-High (kombinirajući setup)

Ovaj setup ne uvodi vlastitu base-analizu; **kombinira** signale iz GLB / Minervini / Tight.

### Eligibility
- `distance_to_52w_high_pct ≥ -10%` (close je unutar 10% od 52w high)
- `rs_score_6m ≥ 0` AND `rs_score_3m ≥ 0` (rastuća RS na oba horizonta)
- Trend Template hard rules 1, 5, 6 (price above MAs, MAs stacked)

### Extension risk
- `extension_above_sma50_pct < 15%` — actionable
- `15% ≤ extension < 25%` — near_actionable s warning
- `≥ 25%` — extended_too_late

Sub-state = sub-state primarnog setupa s većim score-om (GLB ili Minervini ili Tight).

---

## 6. M&A / Corporate-Action false-positive filter

**Izvori**: SEC 8-K filing kategorije, IBD common pitfalls, market microstructure literatura o post-announcement drift (PEAD).

### Trigger paterni
Stock u M&A situaciji često ima:
1. **Gap-then-flat**: jedan dan s gapom ≥ 10% (announcement day), zatim 20+ bara s dnevnim rangeom < 1.5%.
2. **Range collapse**: `atr20_now / atr20_60d_ago < 0.4`.
3. **Flat-cap**: close zadnjih 20 bara unutar ±2% jednog levela (deal price), volume_ratio < 0.5× pre-event avg.
4. **News keywords**: "acquisition", "merger", "buyout", "tender offer", "definitive agreement", "going private", "deal expected to close" u zadnjih 90 dana.

### Confidence klasifikacija

| Confidence | Uvjet | Učinak |
|---|---|---|
| `high` | Gap-then-flat **AND** range collapse, **ili** news keyword + flat-cap | disqualify svuda (Excluded) |
| `medium` | Range collapse **ali** bez gapa, **ili** news keyword bez flat-pattern | warning flag, score × 0.7, može ostati u Watch |
| `low` | Range collapse sam, bez ostalih signala | info flag |
| `none` | Ništa od gore | – |

### Implementacija
Price-based detekcija je **uvijek** dostupna (radi sa cached OHLCV). News fetch je opcionalan:
- FMP `/stable/company-news` — paid, vidjet ćemo
- yfinance `Ticker.news` — public, ali kvaliteta varira
- Alpaca news (`/v1beta1/news`) — free s API ključem

Cache rezultate u `data/corporate_actions_cache.parquet`, TTL 7 dana.

---

## 7. Output bucket classification (sažetak)

Centralizirana funkcija `setups/actionability.py::classify(setup_result, base_metrics, features)` mapira sub-state + features u jedan od:

| Bucket | Sub-states | Ide u glavnu listu? |
|---|---|---|
| `actionable_now` | breakout_day, at_pivot, stage_2_breakout | **Da** — top sekcija |
| `near_actionable` | pre_breakout, near_pivot, anticipation, early_breakout, stage_2_early | **Da** — druga sekcija |
| `watch` | trend_template_only, vcp_forming, stage_1_late | **Da** — treća sekcija (low priority) |
| `extended_too_late` | extended, stage_2_extended | **Ne** — Excluded sekcija |
| `not_valid` | hard rule failed | **Ne** — Excluded sekcija |
| `excluded` | disqualifier triggered (M&A, wide-loose, illiquid) | **Ne** — Excluded sekcija |

**AI ranker dobiva SAMO** `actionable_now + near_actionable + watch`. To štedi LLM cost i fokusira ranker na realno tradable kandidate.

---

## 8. Što ostaje za odluku tijekom Faze 3 implementacije

- **Pivot detection robustness**: trenutni `find_pivot_high(lookback=40, left=5, right=5)` može propustiti pivote koji su tek 4 bara stari. Možda relaksirati `right_bars` na 3 ili dinamički.
- **Contraction detection algoritam**: hipoteza je "find swing highs unutar baze, mjeri širinu između susjednih". Treba odlučiti je li to scipy.signal.find_peaks (s prominence threshold) ili custom rolling-max walk.
- **Volume dry-up baseline**: koja se "pre-base avg" koristi? 50d prije baze ili 50d cijelo? Default: 50d prije početka baze (čišći signal).
- **ATR-based extension threshold per setup**: GLB i Minervini koriste % extension; možda za Weinstein dodati ATR multiple jer veliki blue-chips imaju manji % ali veći $ move.
- **Sector context**: utility i REIT sektori imaju strukturno manje volatilne baze. Možda relaksirati `atr_ratio` threshold za njih. Za sad: sector-neutral.

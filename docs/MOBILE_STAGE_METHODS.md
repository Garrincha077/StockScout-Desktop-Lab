# Deepvue stage estimate

The mobile selector offers the scanner's original StockScout stage, an estimate of Deepvue's four headline stages, and a 50/50 breadth calculation. The last view gives each classifier half a vote per stock on their common universe. All three count stocks before the candidate filter.

## Published rules and StockScout's choices

Deepvue says its screener, chart indicator and table use the same stage field. It describes 10- and 40-week averages, their direction and the prior trend. Its article with annotated examples also shows Weinstein's 30-week average. The technical dictionary distinguishes eight states. The dashboard lets users select the four main stages and the substages separately. These public sources describe the method without specifying every numerical transition or the exact Health thresholds. [Stage 2 screener](https://deepvue.com/screener/stock-screener-by-trader/stan-weinstein-stage-2-screener/) · [Indicator and annotated charts](https://deepvue.com/indicators/stan-weinstein-stage-analysis-when-to-buy/) · [Technical dictionary](https://docs.deepvue.com/articles/technical) · [Stage Analysis dashboard](https://deepvue.com/features/research/stage-analysis/)

StockScout estimates one headline stage per stock. The corrected rule uses the last available close in each trading week and at least 41 weeks of observations. An unfinished week uses the latest completed session. The 30-week average helps distinguish a failed rally from an emerging base.

| Phase | Rule for the week |
| --- | --- |
| S2 | The close exceeds all three simple averages and at least one of the 10- and 40-week averages rises from the prior week. |
| S4 | The close is below the 30- and 40-week averages. It is also below the 10-week average, or the 40-week average is falling. |
| S1 or S3 | With neither directional condition, the last observed decline gives S1 and the last advance gives S3. Without a prior directional observation, the 10-week average above the 40-week average gives S3, otherwise S1. |

The price rules, the four-stage grouping and the Health thresholds are StockScout choices. The replica does not require a fresh volume breakout each week. Deepvue discusses volume as evidence for a breakout and distinguishes its breakout scan from the list of stocks already advancing. [Stage 2 screener](https://deepvue.com/screener/stock-screener-by-trader/stan-weinstein-stage-2-screener/)

## Check against the published indicator

The comparison uses the weekly color strip in each of Deepvue's nine published stock charts. Each candle was aligned by its weekly direction against split-adjusted Yahoo Finance open and close prices. Every chart matched at least 98% of candle directions at its selected dates. A stock contributed a label only for a colored, non-edge candle with at least 41 price observations. Green shades count as S2, yellow as S3, red as S4 and the visible gray band as S1. White background was excluded. This checks the four color families seen on the charts. The platform's eight individual labels and the screenshot's filter settings are outside the comparison. [Source charts](https://deepvue.com/indicators/stan-weinstein-stage-analysis-when-to-buy/) · [Indicator settings](https://docs.deepvue.com/articles/deepvue-custom-indicators-stage-analysis)

NVDA, TSLA, PTON and CVNA supplied the development examples. The rule was then checked on five other stocks, using only prices available through each candle. The numbers below are agreements with Deepvue's chart per stock-week. Neighboring weeks belong to the same price series.

| Held-out ticker | Weeks | Previous estimate | Corrected estimate |
| --- | ---: | ---: | ---: |
| COIN | 110 | 82 | 101 |
| DKNG | 120 | 84 | 108 |
| DOCU | 145 | 120 | 138 |
| GOOG | 128 | 106 | 125 |
| ZM | 175 | 123 | 168 |
| **Total** | **678** | **515 (76.0%)** | **640 (94.4%)** |

Of the 38 remaining disagreements, 21 were declining stocks the replica labeled S1. Of the 31 S1 predictions, seven matched a visible gray week. This is the least reliable part of the comparison. The result applies to these published examples.

The NVDA fixture covers 28 January 2022 through 13 January 2023. The reference chart marks the weeks ending 4 November, 11 November and 13 January as S4, S1 and S2 respectively. The regression test replays the last regular-session close of each week through each date. [NVDA chart and annotations](https://deepvue.com/indicators/stan-weinstein-stage-analysis-when-to-buy/) · [Yahoo Finance price history](https://finance.yahoo.com/quote/NVDA/history/)

## Market check on 19 November 2026

The screenshot supplied a separate check after the rule was chosen. Its 5,633 stocks and StockScout's 5,536 paired classifications are different cohorts. StockScout retained 219 stocks with unknown sector in the market total. Forty-eight of the original 5,585 classified stocks had insufficient chart history for the replica and one lacked the session's close.

| Share | Supplied Deepvue screenshot | StockScout replica |
| --- | ---: | ---: |
| Market S1 | 1.3% | 2.2% |
| Market S2 | 22.5% | 18.9% |
| Market S3 | 14.0% | 11.0% |
| Market S4 | 62.2% | 67.9% |
| Utilities in S2 | 33% | 30.0% |
| Technology in S2 | 15% | 16.8% |
| Energy in S2 | 6% | 6.1% |

Market percentages for the screenshot use the displayed counts. Its sector percentages are rounded as shown. StockScout computes the mobile snapshot entirely from its archived charts. No Deepvue feed or extra Yahoo request is required for publication.

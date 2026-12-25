# GrokBot swing family D (SMC+PA+BB) on Freqtrade: port and parity

**DO NOT MERGE. Backtest only. No API keys, no orders, no dry-run, no live run.**

Date: 2026-12-25. Branch `grokbot/family-d-smc`, base `upstream-develop-mirror` (`a9daebaaa`, Freqtrade `2026.11-dev`).
Source: GrokBot branch `research/swing-family-d-smc`, commit `17e6087` (GrokBot PR #33, verdict **NO-GO**).
This port does not change that verdict and is not evidence for or against the strategy.

## สรุปภาษาไทย

- **งานที่ทำ:** ย้ายตรรกะของบอทสวิงตระกูล D (indicator Pine "SMC+PA+BB [WindowsROOT]") มาเป็น strategy ของ Freqtrade
  แล้วตรวจว่าให้สัญญาณและรายการเทรดตรงกับโค้ดของ GrokBot บนชุดข้อมูลล็อกชุดเดียวกัน
- **สิ่งที่ย้ายมา:** ครบทั้ง 7 จุดของกริดที่ลงทะเบียนไว้ (swing 50, swing 20, internal, internal+confluence, EMA21/55, BB+RSI, FVG)
  คูณ 2 ชุด stop (F = fixed SL 2.0 x ATR, D = breakeven ที่ +1R + trailing 3.0 x ATR) รวม 14 class
  เป็น futures แบบ long และ short, isolated, เพดาน 3x, เสี่ยง 0.25% ต่อไม้ ตามที่ลงทะเบียนไว้
- **สัญญาณ:** เทียบทีละแท่ง 468,188 แท่ง (10 เหรียญ x 7 จุดกริด) **ตรงกัน 100% ไม่ต่างแม้แต่แท่งเดียว**
  ระดับ stop และตัวกรอง stop 133,768 ค่า ตรงกันทั้งหมด
- **รายการเทรด:** backtest ของ Freqtrade เทียบกับ engine ของ GrokBot (รันทีละเหรียญ ช่วง 2024-01-01 ถึง 2026-02-01)
  **ตรงกัน 13,851 จาก 13,852 ไม้ = 99.993%** (แท่งเข้า แท่งออก ฝั่ง และเหตุผลที่ออก ต้องตรงทั้งหมด tolerance 0)
  ไม้เดียวที่ไม่ตรงมีคำอธิบาย: GrokBot เข้าที่แท่งสุดท้ายของช่วงทดสอบ ซึ่ง backtester ของ Freqtrade ไม่เปิดไม้ในแท่งสุดท้าย
- **ราคาที่ได้:** ราคาเข้าตรงกันทุกไม้ ราคาออกตรงกันทุกไม้ที่ออกที่ราคาเปิด ส่วนไม้ที่ออกด้วย stop ต่างกันไม่เกิน 1 tick (สูงสุด 2.9 bps)
- **เทียบกับผลที่ตีพิมพ์ (walk-forward 6 โฟลด์):** ชุด D ทำซ้ำได้ 523 จาก 525 ไม้ (99.6%) ชุด F ทำซ้ำได้ 330 จาก 350 ไม้ (94.3%)
  ส่วนต่างที่เหลือมาจากกฎ "งบความเสี่ยงรายวัน" ของ engine GrokBot ที่ปฏิเสธคำสั่งเข้า (F ถูกปฏิเสธ 297 ครั้ง, D 3 ครั้ง)
  กฎนี้ **ไม่ได้ย้ายมา** เพราะขึ้นกับเส้น equity ภายในของ engine เอง Freqtrade จึงเปิดไม้มากกว่า GrokBot ในชุด F
- **ตรวจ look-ahead:** ตัดข้อมูลที่แท่ง i แล้วคำนวณใหม่ ได้ค่าเท่ากับข้อมูลเต็มทุกค่า (3.4 ล้านค่า ไม่ต่างเลย)
  และ `freqtrade lookahead-analysis` รายงาน "no bias" ทั้ง 6 class ที่ตรวจ
- **ข้อควรระวัง:** (1) strategy นี้ปฏิเสธการรัน dry-run และ live โดยตั้งใจ เพราะตระกูล D เป็น NO-GO
  (2) ตัวเลขกำไรที่ Freqtrade แสดงไม่ใช่ผลของงานวิจัย เพราะไม่มีงบความเสี่ยงรายวัน ไม่มี walk-forward และรวมช่วง in-sample
  (3) กฎ FVG ใช้ค่าเฉลี่ยสะสมตั้งแต่แท่งแรก ต้องคำนวณจากแท่งแรกของชุดข้อมูล (config `full_history`) จึงจะตรง
  (4) ไม่ได้เปิด holdout (2026-02-01 เป็นต้นไป) ข้อมูลที่แปลงมาถูกตัดก่อนถึงช่วงนั้น
- **Test:** 104 ผ่าน 0 ไม่ผ่าน (ของเดิม 54 + ของงานนี้ 50)

## 1. What is in this branch

| File | Role |
|---|---|
| `user_data/strategies/grokbot_famd_core.py` | Pure Python: the Pine signals on closed bars (seven grid members), ATR stop, stop filter, sizing math, the setup D stop step, tick handling. Imports nothing from Freqtrade. |
| `user_data/strategies/grokbot_famd.py` | `GrokBotFamD` (IStrategy) and 14 frozen classes, one per member and stop setup. |
| `user_data/config.grokbot.famd-parity.json` | Parity backtest config: futures, isolated, ten pairs, fee 7 bps, no keys. |
| `scripts/grokbot/famd_prepare_data.py` | Locked GrokBot dataset to Freqtrade feather files. Verifies every file hash, stops before the holdout. |
| `scripts/grokbot/famd_parity.py` | The four checks: signals, look-ahead, trades (references A, B, C), warm-up. |
| `scripts/grokbot/famd_parity_tables.py` | Markdown tables from the result file. |
| `tests/grokbot/test_grokbot_famd.py` | 50 tests. Those that need the GrokBot snapshot and the locked data skip when these are absent. |
| `docs/grokbot/parity-results/famd-parity.json` | Raw result of the parity run. |
| `docs/grokbot/parity-results/famd-lookahead-analysis.csv` | Output of `freqtrade lookahead-analysis`. |

Strategy classes (grid order of the pre-registration, section 2.5):

| # | Member | Setup F (fixed stop) | Setup D (breakeven + trail) | Selected by the study's walk-forward |
|---|---|---|---|---|
| 0 | `swing`, length 50 (Pine default) | `GrokBotFamDSwing50F` | `GrokBotFamDSwing50D` | F: folds 0, 1, 5 |
| 1 | `swing`, length 20 | `GrokBotFamDSwing20F` | `GrokBotFamDSwing20D` | D: folds 1, 3, 4, 5 |
| 2 | `internal`, confluence off | `GrokBotFamDInternalF` | `GrokBotFamDInternalD` | never |
| 3 | `internal`, confluence on | `GrokBotFamDInternalConfF` | `GrokBotFamDInternalConfD` | F: folds 2, 3, 4 |
| 4 | `ema` 21 / 55 | `GrokBotFamDEmaF` | `GrokBotFamDEmaD` | D: folds 0, 2 |
| 5 | `bbrsi` | `GrokBotFamDBbRsiF` | `GrokBotFamDBbRsiD` | never |
| 6 | `fvg` | `GrokBotFamDFvgF` | `GrokBotFamDFvgD` | never |

## 2. Decisions (made by Fable on Kit's behalf), with reasons

1. **All seven registered members and both stop setups are ported**, not only the four members the walk-forward selected.
   One signal function per rule makes the others nearly free, parity is then shown for every rule, and nothing is chosen by looking at results.
2. **Futures, long and short, isolated margin, 3x cap.** This is what the pre-registration tests, so parity can be measured against the GrokBot engine under the same rules.
   **No spot long-only variant.** The registration has no long-only member: such a variant would be a new, unregistered strategy with nothing in GrokBot to compare it with, and family D is closed by its one-shot rule.
3. **The parity verdict uses the GrokBot engine run one symbol at a time (reference A).**
   The engine refuses entries when the day's risk budget is used up. That check reads the engine's own mark-to-market equity and the give-back of open profit on all ten coins.
   Freqtrade's accounting cannot reproduce that path exactly, and an approximate copy would produce mismatches nobody could attribute.
   Running the unmodified engine per symbol removes the coupling between coins and nothing else: same strategy class (`bot_d.BotD`), same engine, same costs.
   In those runs the engine refused **zero** entries, so reference A is a clean comparison of the rules.
   The portfolio run (reference B) and the published walk-forward artifacts (reference C) are reported next to it with every difference attributed.
4. **GrokBot's portfolio rules are not ported:** the 2.5% daily kill-switch, the pre-entry daily risk budget and the 3x portfolio gross cap.
   Reason as in 3. Consequence: with setup F the port opens more trades than GrokBot's portfolio run. This is also why the strategy refuses dry-run and live (decision 11).
   The existing `GrokBotRiskBase` could not be used: it forbids `use_custom_stoploss`, which the ATR stop and the setup D trail need.
5. **Slippage is charged through the fee** (`fee = 0.0007` = 5 bps taker + 2 bps slippage), as in the earlier parity work. Freqtrade has no slippage setting.
   The strategy adds the slippage back wherever GrokBot compares against a fill price: breakeven level, the +1R trigger, sizing, fill refusals.
6. **Window 2024-01-01 to 2026-02-01, indicators from 2023-01-01, holdout not opened.**
   The converted data stops at the last candle before 2026-02-01, so no Freqtrade run can read a holdout bar.
   Indicators start at the first candle of the data (config `grokbot_famd.full_history`) and entries are gated by `trade_start`.
   `startup_candle_count` is not used for this: Freqtrade drops that many candles per pair by count, which would delay SUIUSDT (listed 2023-05-03) by a year.
7. **The stop is Freqtrade's own stoploss, fed through `custom_stoploss`; every other exit goes through `custom_exit`** in the engine's order: time stop, opposite signal, setup D close, gap through the stop.
   Three details were needed for exact parity:
   - Freqtrade rounds a long stop up to the price tick, which triggers one tick early. The port hands over the stop rounded down (up for a short), which has the same trigger set as GrokBot's unrounded stop on tick-grid prices.
   - Freqtrade only asks `custom_stoploss` while the candle has not reached the stop it already holds. A candle running through the old and the tightened level would fill at the old one. The port moves the level at the candle open (`bot_loop_start`), from closed candles only.
   - The stop on the entry candle is set through the after-fill call, so the entry candle is checked against the real stop, as in GrokBot.
8. **Data is stored as feather, not json.** Freqtrade reads json candles with a fast float parser that is one ulp off on about a quarter of the low-priced coins' prices (`0.2453` becomes `0.24530000000000002`).
   In the first run this moved 3 signal bars (ADAUSDT, confluence filter) and 5 trades. Feather round-trips the values bit for bit; the converter checks this.
9. **Match rule:** same symbol, side, entry candle, exit candle and exit reason, tolerance 0.
   Reason names are GrokBot's. Freqtrade's `stop_loss` and `trailing_stop_loss` both map to `stop`, `force_exit` maps to `window_end`.
10. **Funding:** the real funding prints are written as Freqtrade funding data, with the open of the 4h candle as mark price (the price the GrokBot engine uses).
    GrokBot's synthetic fallback prints and its "pay but never receive in ambiguous cases" rule are not reproduced. This changes PnL slightly and no trade.
11. **The strategy refuses to start in dry-run and live mode.** Family D is NO-GO and the port lacks the portfolio risk rules.
12. **GrokBot code is not vendored into this fork.** The parity script reads a snapshot made with `git archive` in a gitignored folder. Only the signal and stop rules were ported.

## 3. How GrokBot's rules map onto Freqtrade

| GrokBot (`bot_d.py`, `stops.py`, `engine.py`) | Freqtrade port |
|---|---|
| Signal at a 4h close, market fill at the next open | `enter_long` / `enter_short` on the signal candle; Freqtrade fills at the next candle's open |
| Signal skipped when the stop is closer than 5 x 14 bps or further than 25% | no entry signal on that candle (`famd_stop_long` / `famd_stop_short` is NaN) |
| Engine drops an entry whose bar opens through the stop, or more than 25% from it | `confirm_trade_entry` returns False |
| Opposite signal: close at the next open and enter the other side at the same open | `custom_exit` returns `opposite_signal`; the backtester then enters the other side on the same candle |
| Opposite signal whose reverse entry fails the stop filter: close only | same: the exit does not depend on the entry signal |
| Same-side signal while in position: ignored | Freqtrade does not stack positions |
| Stop hit inside a bar: fill at the stop | native stoploss, level from `custom_stoploss` |
| Bar opens through the stop: fill at the open (`stop_gap`) | `custom_exit` returns `stop_gap` (fills at the open) |
| Setup D: level recomputed at each close, in force from the next bar, never loosens | level rebuilt from closed candles; pushed at the candle open |
| Setup D: recomputed level already through the close: close at next open (`trail_stop` / `breakeven_stop`) | `custom_exit` returns the same reason |
| Time stop after 180 bars, queued before the strategy's own close | `custom_exit` returns `time_stop` first |
| 0.25% of equity at the stop, fees and stop slippage included; isolated 3x | `custom_stake_amount` + `leverage` |
| Window end: open positions closed at the last close | Freqtrade `force_exit` at the last candle's open (price differs, trade does not) |
| Daily kill-switch, daily risk budget, 3x portfolio gross cap | **not ported** (decision 4) |

## 4. Parity results

Data: GrokBot's locked dataset, SHA-256 `91d63b262e67f28cb53faa767981fa31da18d8162a390abf01dd59b5291e1663`, verified file by file before conversion and again when the GrokBot loader reads it.
Ten USDT perpetuals, 4h, 2023-01-01 to 2026-01-31 20:00 (66,884 bars; SUIUSDT from 2023-05-03).

### 4.1 Signals, bar by bar

Every 4h bar before the holdout, every symbol, every member. "Port" is the `famd_signal` column the Freqtrade strategy computes on the Freqtrade data files; "GrokBot" is `bot_d.SymbolSignals`.

Long / short signal bars per symbol and member (GrokBot counts; the port's are identical), and mismatching bars:

| Symbol | Bars | swing50 | swing20 | internal | internal+conf | ema | bbrsi | fvg | Mismatch |
|---|---|---|---|---|---|---|---|---|---|
| ADAUSDT | 6,762 | 22 / 24 | 48 / 55 | 165 / 177 | 117 / 176 | 55 / 56 | 19 / 19 | 310 / 268 | 0 |
| AVAXUSDT | 6,762 | 19 / 22 | 50 / 58 | 171 / 156 | 117 / 154 | 49 / 50 | 13 / 33 | 293 / 259 | 0 |
| BNBUSDT | 6,762 | 26 / 19 | 54 / 51 | 185 / 150 | 138 / 147 | 59 / 60 | 16 / 32 | 256 / 244 | 0 |
| BTCUSDT | 6,762 | 27 / 24 | 60 / 52 | 192 / 153 | 143 / 151 | 59 / 60 | 21 / 30 | 297 / 301 | 0 |
| DOGEUSDT | 6,762 | 21 / 25 | 45 / 43 | 170 / 164 | 127 / 164 | 55 / 56 | 16 / 15 | 293 / 281 | 0 |
| ETHUSDT | 6,762 | 27 / 23 | 55 / 51 | 194 / 150 | 148 / 149 | 59 / 60 | 17 / 21 | 345 / 328 | 0 |
| LINKUSDT | 6,762 | 19 / 23 | 52 / 47 | 176 / 160 | 120 / 157 | 61 / 62 | 18 / 21 | 298 / 263 | 0 |
| SOLUSDT | 6,762 | 22 / 24 | 56 / 46 | 175 / 171 | 117 / 170 | 54 / 55 | 15 / 41 | 233 / 229 | 0 |
| SUIUSDT | 6,026 | 18 / 20 | 40 / 51 | 140 / 156 | 85 / 153 | 55 / 55 | 23 / 23 | 241 / 216 | 0 |
| XRPUSDT | 6,762 | 19 / 22 | 53 / 51 | 158 / 161 | 123 / 161 | 59 / 60 | 15 / 20 | 245 / 256 | 0 |
| **All** | 66,884 | 220 / 226 | 513 / 505 | 1726 / 1598 | 1235 / 1582 | 565 / 574 | 173 / 255 | 2811 / 2645 | **0** |

| Member | Bars compared | GrokBot long / short | Port long / short | Mismatch | Match |
|---|---|---|---|---|---|
| 0 `swing50` | 66,884 | 220 / 226 | 220 / 226 | 0 | 100.00% |
| 1 `swing20` | 66,884 | 513 / 505 | 513 / 505 | 0 | 100.00% |
| 2 `internal` | 66,884 | 1726 / 1598 | 1726 / 1598 | 0 | 100.00% |
| 3 `internal+conf` | 66,884 | 1235 / 1582 | 1235 / 1582 | 0 | 100.00% |
| 4 `ema` | 66,884 | 565 / 574 | 565 / 574 | 0 | 100.00% |
| 5 `bbrsi` | 66,884 | 173 / 255 | 173 / 255 | 0 | 100.00% |
| 6 `fvg` | 66,884 | 2811 / 2645 | 2811 / 2645 | 0 | 100.00% |
| **All** | 468,188 | 7243 / 7385 | | **0** | **100.00%** |


**Result: 468,188 bars compared, 0 mismatches, long and short. 100%.**
The ATR(14) stop and the stop filter were compared on every bar and both sides as well: 133,768 values, 0 mismatches.


### 4.2 Trades, reference A (the verdict): GrokBot engine per symbol

Freqtrade: one backtest per class, all ten pairs in one account, `--timerange 20230101-20260201`, entries from 2024-01-01.
GrokBot: unmodified `engine.Engine` with `bot_d.BotD`, baseline costs, 2024-01-01 to 2026-02-01, one run per symbol.
The engine refused no entry in these runs (no `daily_risk_budget`, `kill_switch` or `leverage_cap` rejection) and Freqtrade rejected no signal.

| Member | Setup | Strategy class | Freqtrade trades (long / short) | GrokBot trades | Matched | Match | Mismatches |
|---|---|---|---|---|---|---|---|
| 0 `swing50` | F | `GrokBotFamDSwing50F` | 281 (134 / 147) | 281 | 281 | 100.000% | 0 |
| 0 `swing50` | D | `GrokBotFamDSwing50D` | 310 (146 / 164) | 310 | 310 | 100.000% | 0 |
| 1 `swing20` | F | `GrokBotFamDSwing20F` | 555 (271 / 284) | 555 | 555 | 100.000% | 0 |
| 1 `swing20` | D | `GrokBotFamDSwing20D` | 702 (340 / 362) | 702 | 702 | 100.000% | 0 |
| 2 `internal` | F | `GrokBotFamDInternalF` | 1380 (718 / 662) | 1380 | 1380 | 100.000% | 0 |
| 2 `internal` | D | `GrokBotFamDInternalD` | 1785 (916 / 869) | 1785 | 1785 | 100.000% | 0 |
| 3 `internal+conf` | F | `GrokBotFamDInternalConfF` | 1160 (556 / 604) | 1160 | 1160 | 100.000% | 0 |
| 3 `internal+conf` | D | `GrokBotFamDInternalConfD` | 1521 (659 / 862) | 1521 | 1521 | 100.000% | 0 |
| 4 `ema` | F | `GrokBotFamDEmaF` | 801 (398 / 403) | 801 | 801 | 100.000% | 0 |
| 4 `ema` | D | `GrokBotFamDEmaD` | 801 (398 / 403) | 801 | 801 | 100.000% | 0 |
| 5 `bbrsi` | F | `GrokBotFamDBbRsiF` | 258 (118 / 140) | 258 | 258 | 100.000% | 0 |
| 5 `bbrsi` | D | `GrokBotFamDBbRsiD` | 261 (120 / 141) | 261 | 261 | 100.000% | 0 |
| 6 `fvg` | F | `GrokBotFamDFvgF` | 1827 (921 / 906) | 1827 | 1827 | 100.000% | 0 |
| 6 `fvg` | D | `GrokBotFamDFvgD` | 2209 (1087 / 1122) | 2210 | 2209 | 99.955% | 1 |
| **All** | | | | | **13851 of 13852** | **99.993%** | **1** (unexplained: 0) |


**Result: 13,851 of 13,852 trades match = 99.993%. One mismatch, explained (section 5). Unexplained: 0.**

Exit reasons, Freqtrade / GrokBot per symbol:

| Member | Setup | breakeven_stop | opposite_signal | stop | time_stop | trail_stop | window_end |
|---|---|---|---|---|---|---|---|
| `swing50` | F | 0 / 0 | 13 / 13 | 211 / 211 | 49 / 49 | 0 / 0 | 8 / 8 |
| `swing50` | D | 5 / 5 | 0 / 0 | 286 / 286 | 0 / 0 | 11 / 11 | 8 / 8 |
| `swing20` | F | 0 / 0 | 114 / 114 | 388 / 388 | 43 / 43 | 0 / 0 | 10 / 10 |
| `swing20` | D | 4 / 4 | 0 / 0 | 670 / 670 | 0 / 0 | 19 / 19 | 9 / 9 |
| `internal` | F | 0 / 0 | 681 / 681 | 684 / 684 | 5 / 5 | 0 / 0 | 10 / 10 |
| `internal` | D | 8 / 8 | 73 / 73 | 1657 / 1657 | 0 / 0 | 37 / 37 | 10 / 10 |
| `internal+conf` | F | 0 / 0 | 526 / 526 | 615 / 615 | 9 / 9 | 0 / 0 | 10 / 10 |
| `internal+conf` | D | 9 / 9 | 52 / 52 | 1412 / 1412 | 0 / 0 | 38 / 38 | 10 / 10 |
| `ema` | F | 0 / 0 | 329 / 329 | 433 / 433 | 29 / 29 | 0 / 0 | 10 / 10 |
| `ema` | D | 2 / 2 | 59 / 59 | 722 / 722 | 0 / 0 | 18 / 18 | 0 / 0 |
| `bbrsi` | F | 0 / 0 | 22 / 22 | 190 / 190 | 41 / 41 | 0 / 0 | 5 / 5 |
| `bbrsi` | D | 0 / 0 | 0 / 0 | 253 / 253 | 0 / 0 | 8 / 8 | 0 / 0 |
| `fvg` | F | 0 / 0 | 1145 / 1145 | 670 / 670 | 2 / 2 | 0 / 0 | 10 / 10 |
| `fvg` | D | 4 / 4 | 552 / 552 | 1606 / 1606 | 0 / 0 | 38 / 38 | 9 / 10 |


Fill prices of the matched trades. GrokBot's fills carry 2 bps of slippage against the trade; it is removed before comparing because Freqtrade charges it in the fee.

| Exit reason | Trades | Largest entry price difference | Largest exit price difference |
|---|---|---|---|
| breakeven_stop | 32 | 0.0000 bps | 0.0000 bps |
| opposite_signal | 3566 | 0.0000 bps | 0.0000 bps |
| stop | 9797 | 0.0000 bps | 2.9112 bps |
| time_stop | 178 | 0.0000 bps | 0.0000 bps |
| trail_stop | 169 | 0.0000 bps | 0.0000 bps |
| window_end | 109 | 0.0000 bps | 390.6440 bps |


- Entry prices are identical on all 13,851 trades.
- Exits at a candle open (`opposite_signal`, `time_stop`, `trail_stop`, `breakeven_stop`) are identical.
- Stop exits differ by at most one price tick (2.9 bps at most), from the tick rounding of decision 7.
- `window_end`: GrokBot closes at the last candle's close, Freqtrade force-exits at its open. Same candle, different price. 109 trades.
- No `stop_gap` and no liquidation occurred in either engine on this data.


### 4.3 Trades, reference B: GrokBot's ten-coin portfolio run

Same window and members, but the GrokBot engine holds all ten coins in one account, as in the study. Its daily risk budget then refuses entries.
Reference A already shows the port equals the engine per symbol, so every difference here is the portfolio rule at work. Two kinds:
"port trades GrokBot refused" are trades the port took on the exact candle where the engine refused the entry;
"knock-on" are the trades that follow while one side holds a position and the other is flat.
The same counts come out when the GrokBot portfolio run is compared with the GrokBot per-symbol run, without Freqtrade involved.

| Member | Setup | Freqtrade trades | GrokBot portfolio trades | Matched | Match | GrokBot refusals (daily risk budget) | Port trades GrokBot refused | Knock-on differences |
|---|---|---|---|---|---|---|---|---|
| `swing50` | F | 281 | 205 | 194 | 66.4% | 88 | 87 | 11 |
| `swing50` | D | 310 | 310 | 310 | 100.0% | 0 | 0 | 0 |
| `swing20` | F | 555 | 326 | 297 | 50.9% | 286 | 253 | 34 |
| `swing20` | D | 702 | 698 | 698 | 99.4% | 4 | 4 | 0 |
| `internal` | F | 1380 | 770 | 643 | 42.7% | 952 | 707 | 157 |
| `internal` | D | 1785 | 1705 | 1694 | 94.3% | 88 | 87 | 15 |
| `internal+conf` | F | 1160 | 622 | 526 | 41.9% | 817 | 617 | 113 |
| `internal+conf` | D | 1521 | 1484 | 1478 | 96.8% | 40 | 39 | 10 |
| `ema` | F | 801 | 429 | 429 | 53.6% | 367 | 367 | 5 |
| `ema` | D | 801 | 797 | 797 | 99.5% | 4 | 4 | 0 |
| `bbrsi` | F | 258 | 217 | 217 | 84.1% | 49 | 41 | 0 |
| `bbrsi` | D | 261 | 261 | 261 | 100.0% | 0 | 0 | 0 |
| `fvg` | F | 1827 | 1119 | 929 | 46.1% | 1468 | 891 | 197 |
| `fvg` | D | 2209 | 2045 | 1931 | 83.1% | 306 | 273 | 119 |


Setup F is hit hardest because a fixed stop far below a winning position counts the whole open profit as risk for the day (pre-registration, change log M3). Setup D's stop follows price, so it is refused rarely.


### 4.4 Trades, reference C: the published walk-forward artifacts

`trading/swing/results/bot_d_F_wf.json` and `bot_d_D_wf.json` are the registered results (350 and 525 trades).
Each fold was re-run in Freqtrade as its own backtest with the member the study selected for that fold: indicators from 2023-01-01, entries from the fold start, data ending with the fold, flat at the start.

| Setup | Fold (OOS window) | Member selected by the study | Published trades | Freqtrade trades | Reproduced | Only Freqtrade (of which refused by the engine) | Only GrokBot (of which last-candle entries) |
|---|---|---|---|---|---|---|---|
| F | 0 (2024-08-01 to 2024-11-01) | `swing50` | 29 | 39 | 29 | 10 (10) | 0 (0) |
| F | 1 (2024-11-01 to 2025-02-01) | `swing50` | 32 | 42 | 32 | 10 (10) | 0 (0) |
| F | 2 (2025-02-01 to 2025-05-01) | `internal+conf` | 80 | 142 | 70 | 72 (69) | 10 (0) |
| F | 3 (2025-05-01 to 2025-08-01) | `internal+conf` | 111 | 170 | 106 | 64 (60) | 5 (0) |
| F | 4 (2025-08-01 to 2025-11-01) | `internal+conf` | 69 | 139 | 64 | 75 (72) | 5 (0) |
| F | 5 (2025-11-01 to 2026-02-01) | `swing50` | 29 | 37 | 29 | 8 (8) | 0 (0) |
| **F** | all six | | **350** | **569** | **330 (94.3% of published)** | 239 (229) | 20 (0) |
| | engine re-run reproduces the published trades | yes, all six folds | | | | | |
| | published refusals | {"daily_risk_budget": 297} | | | | | |
| D | 0 (2024-08-01 to 2024-11-01) | `ema` | 90 | 90 | 89 | 1 (1) | 1 (1) |
| D | 1 (2024-11-01 to 2025-02-01) | `swing20` | 92 | 92 | 92 | 0 (0) | 0 (0) |
| D | 2 (2025-02-01 to 2025-05-01) | `ema` | 84 | 84 | 84 | 0 (0) | 0 (0) |
| D | 3 (2025-05-01 to 2025-08-01) | `swing20` | 92 | 91 | 91 | 0 (0) | 1 (1) |
| D | 4 (2025-08-01 to 2025-11-01) | `swing20` | 82 | 83 | 82 | 1 (1) | 0 (0) |
| D | 5 (2025-11-01 to 2026-02-01) | `swing20` | 85 | 86 | 85 | 1 (1) | 0 (0) |
| **D** | all six | | **525** | **526** | **523 (99.6% of published)** | 3 (3) | 2 (2) |
| | engine re-run reproduces the published trades | yes, all six folds | | | | | |
| | published refusals | {"daily_risk_budget": 3} | | | | | |


The fold re-run on the unmodified engine (equity carried from fold to fold) reproduces the published trade list exactly in all twelve folds, so the snapshot used here is the code that produced the artifacts.

- **Setup D: 523 of the 525 published trades are reproduced (99.6%).** The two missing ones are entries on the last candle of a fold (section 5). The three extra Freqtrade trades are exactly the three entries the engine refused.
- **Setup F: 330 of the 350 published trades are reproduced (94.3%).** Freqtrade has 239 trades GrokBot does not have: 229 of them sit on the exact candle where the engine refused the entry (297 refusals in total), the other 10 are knock-on. The 20 published trades Freqtrade lacks are knock-on as well: GrokBot was flat after a refusal and took a later signal that the port, still in position, ignored.


### 4.5 Warm-up sensitivity (information for anyone running these classes on other data)

Signals from 2024-06-01 on, computed with indicators started 600 candles before that date, against the full-history signals:

| Member | Bars compared | Signal bars (full history) | Bars whose signal changes |
|---|---|---|---|
| `swing50` | 36,600 | 261 | 0 |
| `swing20` | 36,600 | 581 | 0 |
| `internal` | 36,600 | 1783 | 0 |
| `internal+conf` | 36,600 | 1508 | 0 |
| `ema` | 36,600 | 626 | 0 |
| `bbrsi` | 36,600 | 230 | 0 |
| `fvg` | 36,600 | 3087 | 548 |


Six rules have forgotten their start after 600 candles. `fvg` has not: its threshold is the running mean of all bar returns since the first loaded candle (the Pine's `ta.cum(...) / n`), so 548 bars change.
The parity config therefore computes from the first candle of the dataset, as the study does. A run on a different history start will not reproduce the `fvg` signals exactly.

## 5. Every mismatch, explained

Reference A has one mismatch in 13,852 trades:

| Class | Symbol | Side | Entry candle (UTC) | GrokBot | Freqtrade | Explanation |
|---|---|---|---|---|---|---|
| `GrokBotFamDFvgD` | BNBUSDT | short | 2026-01-31 20:00 | enters at the open, closes at the same candle's close (`window_end`) | no trade | The entry candle is the last candle of the window. Freqtrade's backtester never opens a trade on the last candle of its data. The port's signal on the previous candle is there (section 4.1). Giving Freqtrade one more candle would mean reading the first holdout bar, which is not allowed. |

The same edge explains the two published setup D trades missing in reference C (last candle of folds 0 and 3).

Differences that do not change the trade list, and where they come from:

| Difference | Size | Cause |
|---|---|---|
| Stop fill price | at most one tick (2.9 bps at most) | Freqtrade stores the stop on the price tick; GrokBot keeps the exact number and subtracts 2 bps slippage |
| `window_end` price | up to 3.9% on 109 trades | GrokBot closes at the last candle's close, Freqtrade at its open |
| Fee and slippage | none on entry and exit candles | Freqtrade charges 7 bps on the notional; GrokBot charges 5 bps and moves the price by 2 bps. Nearly the same money, booked differently |
| Funding | small | real prints only; GrokBot's fallback prints and conservative crediting rule are not reproduced |
| Position size | grows apart over time | both size 0.25% of equity, but each engine's equity follows its own account: Freqtrade's one ten-pair account, or GrokBot's per-symbol accounts in reference A. Freqtrade also rounds the amount to the exchange step |
| Stop type label | 2 of 6,606 setup D stop exits | Freqtrade labels a stop "trailing" only when the level moved by at least one tick |
| Trades GrokBot's portfolio refuses | 0 to 891 per class (reference B) | daily risk budget, not ported (decision 4) |

Because of the last four rows the profit numbers of a Freqtrade backtest of these classes are **not** the study's numbers.
They come from a continuous run without walk-forward selection, they include the in-sample months, and they lack the engine's daily risk budget.
Do not read them as a result. The registered result is GrokBot PR #33: NO-GO.

## 6. Look-ahead checks

| Check | Result |
|---|---|
| Prefix invariance of the signal functions on the locked data: 12 random cuts per symbol and member, the whole prefix compared (ATR included) | 3,449,606 values, **0 mismatches** |
| The same through the strategy (`populate_indicators` + `populate_entry_trend` on a truncated dataframe; signal, ATR, both stops, both entry columns; last 200 rows of each cut) | 252,000 values, **0 mismatches** |
| `freqtrade lookahead-analysis`, six classes covering all five rules, 2023-01-01 to 2025-01-01, 20 signals each | **no bias detected** in all six (`famd-lookahead-analysis.csv`) |
| Unit tests on synthetic walks: truncation, and replacing every later bar with different data | pass for all seven members |
| Callbacks (`custom_exit`, `custom_stoploss`, `bot_loop_start`): tests multiply every not-yet-closed candle by 3 or 5 and require an unchanged result | pass |
| Trade parity with the GrokBot engine, whose strategy interface cannot reach a later bar | 13,851 of 13,852 |

`freqtrade lookahead-analysis` inspects the indicator and signal columns. It does not see inside callbacks; rows 5 and 6 cover those.
A swing level is used from its confirmation bar, `length` bars after the pivot, never from the pivot bar (tested).

## 7. Reproduce

```bash
cd ~/GrokBot-freqtrade-famd
PY=~/GrokBot-freqtrade/.venv-upstream/bin/python     # reused as it is; nothing is installed into it
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD

# GrokBot reference snapshot (read-only export; gitignored)
mkdir -p user_data/grokbot_ref
git -C ~/GrokBot-swingD archive 17e6087 \
    trading/swing/{smc,bot_d,prereg_d,prereg,stops,engine,costs,dataset,harness,metrics,benchmark}.py \
    trading/swing/dataset_lock.json | tar -x -C user_data/grokbot_ref

# locked dataset -> Freqtrade feather files (gitignored), cut at the holdout start
$PY -B scripts/grokbot/famd_prepare_data.py --source ~/GrokBot-swingD/trading/swing/data \
    --lock ~/GrokBot-swingD/trading/swing/dataset_lock.json --out user_data/data/grokbot_famd

# the parity run (several minutes; backtest processes run one at a time)
$PY -B scripts/grokbot/famd_parity.py --ref user_data/grokbot_ref/trading/swing \
    --locked-data ~/GrokBot-swingD/trading/swing/data --out docs/grokbot/parity-results/famd-parity.json
$PY -I -B scripts/grokbot/famd_parity_tables.py docs/grokbot/parity-results/famd-parity.json

# Freqtrade's own look-ahead tool
$PY -B -m freqtrade lookahead-analysis --userdir user_data -c user_data/config.grokbot.famd-parity.json \
    --datadir user_data/data/grokbot_famd --strategy-path user_data/strategies -i 4h \
    --strategy-list GrokBotFamDSwing50F GrokBotFamDSwing20D GrokBotFamDInternalConfF \
                    GrokBotFamDEmaD GrokBotFamDBbRsiF GrokBotFamDFvgD --timerange 20230101-20250101

# one backtest by hand
$PY -B -m freqtrade backtesting --userdir user_data -c user_data/config.grokbot.famd-parity.json \
    --datadir user_data/data/grokbot_famd --strategy-path user_data/strategies -i 4h \
    --strategy-list GrokBotFamDSwing20D --timerange 20230101-20260201 --cache none

# tests
$PY -B -m pytest tests/grokbot -q -p no:cacheprovider
```

Backtesting loads the Binance market list over the public API (no key). Nothing else touches the network.

## 8. Limits and open points

- **Not for paper or live.** The classes raise in dry-run and live mode. Removing that guard would also need the portfolio risk rules of decision 4, an exchange-side stop and a decision by Kit; none of that is part of this work.
- **History start matters for `fvg`** (section 4.5). The other six rules converge within 600 candles.
- **Only baseline costs were compared.** GrokBot's stress scenario (7 bps slippage, funding x1.5 / x0.5) was not run in Freqtrade.
- **The holdout (2026-02-01 onwards) was not opened**, as registered. No statement here is about that period.
- **Pine fidelity** is GrokBot's claim, not re-examined here: this port matches GrokBot's `smc.py`, not TradingView.
- **Lint:** the new files follow the style of the existing `grokbot_*` files; like those, they are not clean under the repo's full ruff rule set (typing-style rules mostly).
- **Liquidation and `stop_gap`** paths exist in the port and are unit-tested, but did not occur on this data in either engine, so parity for them is untested on real bars.

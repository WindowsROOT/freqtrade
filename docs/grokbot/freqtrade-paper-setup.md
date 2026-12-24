# GrokBot บน Freqtrade: ตั้งค่า paper mode และตรวจ parity กับ PR #23

> เอกสารนี้อธิบายการติดตั้งบน **base ปี 2022** (สาขา `grokbot/paper-setup`, Python 3.10, `.venv`) คำสั่งและชื่อคู่เหรียญในนี้ใช้กับสาขานั้น สำหรับ base ปัจจุบัน (สาขานี้) ให้อ่าน [`freqtrade-upstream-port.md`](freqtrade-upstream-port.md) สคริปต์ `parity_check.py` ที่เอกสารนี้อ้างถึงถูกแทนด้วย `parity_verdict.py` แล้ว

**DO NOT MERGE. Backtest / dry-run เท่านั้น ไม่มี API key ไม่มีคำสั่งซื้อขายจริง**

วันที่ทำ: 2026-12-25 เครื่อง Mac mini ของ Kit (macOS arm64) สาขา `grokbot/paper-setup` ใน fork `WindowsROOT/freqtrade`

## 1. สรุปสั้น

- ติดตั้ง Freqtrade จาก fork ของ Kit ได้แล้ว: `freqtrade develop-6fd003c65` บน Python 3.10.19
- Freqtrade ให้ผลตรงกับ GrokBot PR #23 ทุกรอบซื้อขาย: ETH 4H ปิดครบ 91 จาก 91 รอบ เวลาเข้าออกตรงกันทุกรอบ ETH 1D 8 จาก 8 รอบ
- ตัวเลขผลตอบแทนต่างกัน 0.16 ถึง 0.21 จุด เพราะ Freqtrade บังคับขายถุงที่ยังถืออยู่ตอนจบและคิดค่าธรรมเนียมขาย ส่วน GrokBot ตีราคาถุงโดยไม่คิดค่าขาย พอตีราคาแบบเดียวกันตัวเลขตรงกัน (ตารางข้อ 4)
- กฎความเสี่ยงของ GrokBot อยู่ใน base class `GrokBotRiskBase` แล้ว มี test 52 ข้อ ผ่านทั้งหมด
- PR #23 สรุปว่า NO-GO และงานนี้ไม่ได้เปลี่ยนข้อสรุปนั้น กลยุทธ์นี้ใช้เพื่อตรวจว่า Freqtrade คำนวณตรงกับ GrokBot เท่านั้น
- เรื่องใหญ่ที่ Kit ต้องตัดสินใจ: **fork นี้เป็นโค้ดเดือนพฤษภาคม 2022 ตามหลัง upstream 17,220 commit** (ข้อ 8)

## 2. สิ่งที่ติดตั้ง

| รายการ | ค่า |
|---|---|
| Repo | `~/GrokBot-freqtrade` clone จาก `https://github.com/WindowsROOT/freqtrade` สาขาตั้งต้น `develop` (commit `6fd003c65`, 2022-05-17) |
| Python | 3.10.19 ที่ uv จัดการ อยู่ใน `.venv` (gitignored) |
| Freqtrade | `develop-6fd003c65` ติดตั้งแบบ editable (เลขท้ายคือ hash ของ commit ที่ checkout อยู่ จึงเปลี่ยนตาม commit ของสาขานี้) |
| ccxt | 1.83.1 |
| ไฟล์ dependency | `docs/grokbot/requirements-py310-macos.txt` |

เหตุผลที่ใช้ Python 3.10 ไม่ใช่ 3.11+: โจทย์บอกว่า Freqtrade ต้องการ Python 3.11 ขึ้นไป ซึ่งจริงสำหรับ Freqtrade รุ่นปัจจุบัน
แต่โค้ดใน fork เป็นรุ่นปี 2022 ที่รองรับ 3.8 ถึง 3.10 และ pin `numpy 1.22.3` / `pandas 1.4.2` ซึ่งไม่มี wheel สำหรับ 3.11

dependency ที่ต้องเปลี่ยนจาก `requirements.txt` เดิมเพื่อให้ติดตั้งได้ในวันนี้ (ไม่ได้แก้ `requirements.txt` ของ repo):

| Package | เดิม | ที่ใช้ | เหตุผล |
|---|---|---|---|
| ccxt | 1.82.61 | 1.83.1 | รุ่นเดิมถูกลบออกจาก PyPI แล้ว ใช้รุ่นใกล้ที่สุดที่ยังเหลือ |
| pandas-ta | 0.3.14b | ไม่ติดตั้ง | ถูกลบออกจาก PyPI มีแค่ template ตัวอย่างที่ import |
| TA-Lib | 0.4.24 | 0.6.4 ขึ้นไป | wheel ใหม่รวม C library มาให้ รุ่นเดิมต้องมี ta-lib 0.4 ในเครื่อง |
| tables, blosc | 3.7.0, 1.10.6 | ไม่ติดตั้ง | ไม่มี wheel arm64 ใช้เฉพาะ data format hdf5 ซึ่งเราใช้ json |
| py_find_1st | 1.1.5 | 1.1.6 ขึ้นไป | รุ่นเดิม build ไม่ผ่านกับ setuptools ปัจจุบัน |

ไม่ได้ติดตั้ง dependency ของ hyperopt (scikit-learn, scikit-optimize) จึงใช้ `freqtrade hyperopt` ไม่ได้ และ test เดิมที่ import hyperopt รันไม่ได้

### คำสั่งติดตั้งซ้ำ

```bash
cd ~/GrokBot-freqtrade
~/.local/bin/uv venv --python 3.10 .venv
~/.local/bin/uv pip install --python .venv/bin/python -r docs/grokbot/requirements-py310-macos.txt
~/.local/bin/uv pip install --python .venv/bin/python "pip==22.3.1" "setuptools==63.4.3" wheel
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/freqtrade --version        # freqtrade develop-6fd003c65
```

ต้องใช้ pip กับ setuptools รุ่นเก่าในขั้น editable install เพราะเลขรุ่น `develop-6fd003c65` ไม่ผ่านกฎ PEP 440
ที่ setuptools และ uv รุ่นใหม่บังคับ หลังติดตั้ง freqtrade แล้ว ให้ใช้ `.venv/bin/python -m pip` แทน `uv pip` (uv อ่าน metadata ของ freqtrade ไม่ได้)

## 3. ไฟล์ที่เพิ่ม

| ไฟล์ | หน้าที่ |
|---|---|
| `user_data/config.grokbot.json` | Paper config: `dry_run: true`, Binance USDT-M futures, isolated, key/secret ว่าง, strategy `GrokBotSbdRisk` |
| `user_data/config.grokbot.parity-spot.json` | Config สำหรับ parity run: spot, เงินต้น 10,000 USDT, fee 0.15% |
| `user_data/strategies/grokbot_risk_base.py` | `GrokBotRiskBase`: กฎความเสี่ยงของ GrokBot ให้ strategy อื่น inherit |
| `user_data/strategies/grokbot_sbd_core.py` | Indicator และสัญญาณของ PR #23 (port ตรงจาก `sbd_core.py`) |
| `user_data/strategies/grokbot_sbd.py` | `GrokBotSbdEth4h`, `GrokBotSbdEth1d` (parity, spot, DCA) และ `GrokBotSbdRisk` (ใช้กฎความเสี่ยง) |
| `scripts/grokbot/parity_check.py` | เทียบผล Freqtrade กับ simulator ของ GrokBot ทีละรอบ |
| `tests/grokbot/test_grokbot_risk.py` | Test 52 ข้อ |
| `scripts/grokbot/parity_verdict.py` | คำตัดสิน PASS / FAIL ตามกติกา 4 ข้อ (ดู `parity-verdict.md`) |
| `scripts/grokbot/make_api_secrets.py` | สร้างไฟล์รหัสของ FreqUI (`user_data/config.grokbot.secrets.json`, gitignored) |
| `.gitignore` | เปิดให้ commit เฉพาะ config สองไฟล์และ `user_data/strategies/grokbot_*.py` ข้อมูลราคา ผล backtest และ database ยัง ignore เหมือนเดิม |

## 4. Parity กับ GrokBot PR #23

### วิธีรัน

Config ที่ freeze ไว้และช่วง holdout มาจาก `results.json` ของ PR #23 (holdout คือ 1/3 สุดท้ายของข้อมูล เริ่มที่ bar ลำดับ `n * 2 // 3`):

| ชุดข้อมูล | Config ที่ freeze | Holdout (UTC) | จำนวนแท่ง |
|---|---|---|---|
| ETH 4H | pivot / ไม่ขายขาดทุน / 5 ไม้ / 2 ATR | 2023-10-27 20:00 ถึง 2026-11-30 20:00 | 6,781 |
| ETH 1D | BB / ไม่ขายขาดทุน / 5 ไม้ / 2 ATR | 2023-10-27 ถึง 2026-11-30 | 1,131 |

```bash
# ข้อมูล spot จาก Binance (ไม่ใช้ key) เริ่ม 2022-01-01 เพื่อให้มีแท่ง warm-up ก่อน holdout
.venv/bin/freqtrade download-data -c user_data/config.grokbot.parity-spot.json \
    --pairs ETH/USDT BTC/USDT -t 4h 1d --timerange 20220101-20261201

# ETH 4H: 1698436800 = 2023-10-27 20:00 UTC, 1796083200 = 2026-12-01 00:00 UTC
.venv/bin/freqtrade backtesting -c user_data/config.grokbot.parity-spot.json -s GrokBotSbdEth4h \
    --pairs ETH/USDT --timerange 1698436800-1796083200 \
    --export trades --export-filename user_data/backtest_results/parity-eth-4h.json

# ETH 1D: 1698364800 = 2023-10-27 00:00 UTC
.venv/bin/freqtrade backtesting -c user_data/config.grokbot.parity-spot.json -s GrokBotSbdEth1d \
    --pairs ETH/USDT --timerange 1698364800-1796083200 \
    --export trades --export-filename user_data/backtest_results/parity-eth-1d.json

# เทียบทีละรอบกับ simulator ของ GrokBot (อ่าน ~/GrokBot-simple อย่างเดียว)
.venv/bin/python -I scripts/grokbot/parity_check.py \
    --sbd-core ~/GrokBot-simple/trading/scalping/research/simple_bb_atr_dca/sbd_core.py \
    --export "$(ls user_data/backtest_results/parity-eth-4h-*[0-9].json | tail -1)" \
    --strategy GrokBotSbdEth4h --data user_data/data/binance/ETH_USDT-4h.json \
    --config pivot/noloss/5/2 --start 1698436800 --end 1796083200 --reference 0.4365
```

### ผล

| ชุดข้อมูล | GrokBot PR #23 | Freqtrade | ต่าง | Freqtrade เมื่อตีราคาถุงแบบ GrokBot | รอบที่ปิด (เวลาเข้าออกตรงกัน) | กำไรที่ปิดแล้ว GrokBot / Freqtrade (USDT) | ถุงตอนจบ GrokBot / Freqtrade (USDT) |
|---|---|---|---|---|---|---|---|
| ETH 4H | +43.65% | +43.44% | -0.21 จุด | +43.66% | 91 / 91 | 5,837.34 / 5,837.81 | -1,472.25 / -1,493.74 |
| ETH 1D | +6.67% | +6.51% | -0.16 จุด | +6.67% | 8 / 8 | 3,270.37 / 3,270.43 | -2,603.61 / -2,619.54 |
| BTC 4H (ตรวจเพิ่ม) | -2.18% | -2.33% | -0.14 จุด | -2.18% | 81 / 81 | 4,515.04 / 4,515.37 | -4,733.30 / -4,748.06 |

BTC 4H ไม่อยู่ในโจทย์ รันเพิ่มเพราะใช้ config เดียวกับ ETH 4H จึงตรวจได้โดยไม่ต้องเขียนอะไรเพิ่ม

### ทำไมตัวเลขไม่ตรงเป๊ะ

1. **การตีราคาถุงตอนจบ (เกือบทั้งหมดของส่วนต่าง)** GrokBot คิด equity = เงินสด + เหรียญ x ราคาปิดแท่งสุดท้าย ไม่หักค่าขาย
   Freqtrade บังคับขายทุก position ที่ยังเปิดอยู่ตอนจบ backtest และหัก fee ขาย 0.15% ของมูลค่าถุง:
   21.55 USDT (ETH 4H), 16.00 USDT (ETH 1D), 14.67 USDT (BTC 4H) ตรงกับส่วนต่างในตาราง
   ตัวเลขของ Freqtrade ถูกต้องกว่าถ้าจะขายจริง ตัวเลขของ GrokBot ถูกต้องถ้ายังถือต่อ
2. **ราคาที่ใช้ตีถุง** Freqtrade บังคับขายที่ราคาเปิดของแท่ง 2026-12-01 00:00 (1,665.50) GrokBot ใช้ราคาปิดของแท่งก่อนหน้า (1,665.49) ต่างกัน 0.01 USDT ต่อเหรียญ
   ผมตั้งวันจบเป็น 2026-12-01 00:00 เพื่อให้สองราคานี้ใกล้กันที่สุด ถ้าจบที่แท่ง 2026-11-30 20:00 Freqtrade จะขายที่ราคาเปิดของแท่งนั้น ซึ่งเร็วกว่า GrokBot หนึ่งแท่ง
3. **Slippage** Freqtrade ไม่มีค่า slippage GrokBot ใช้ fee 0.10% + slippage 0.05% ต่อข้าง ผมรวมเป็น fee 0.15% ใน config
   ผลต่างทางคณิตศาสตร์คือ (1 - 0.001) / 1.0005 เทียบกับ 1 - 0.0015 หรือราว 1 ในล้านต่อไม้ รวมแล้วกำไรที่ปิดต่างกัน 0.06 ถึง 0.47 USDT ต่อชุดข้อมูล รอบที่ต่างมากสุด 0.02 USDT
   จุดที่ GrokBot เทียบราคากับ "ราคาที่ซื้อได้ล่าสุด" (ระยะถัว k x ATR) strategy บวก slippage 0.05% กลับเข้าไปในราคา fill ก่อนเทียบ เพื่อให้เงื่อนไขเดียวกัน
4. **Fee ตอนซื้อ** GrokBot หัก fee ออกจากจำนวนเหรียญ Freqtrade คิด fee เพิ่มจาก stake ผมหาร stake ด้วย (1 + fee) เพื่อให้เงินที่จ่ายต่อไม้เท่ากัน
5. **ข้อมูล** แท่งราคาที่ Freqtrade ดาวน์โหลดตรงกับ cache ของ GrokBot ทุกแท่งในช่วงที่ซ้อนกัน (10,770 แท่ง 4H, 1,795 แท่ง 1D, ราคาต่างกัน 0 แท่ง)
   ช่องว่างข้อมูล 8 ช่วงของ Binance อยู่ในปี 2018 ถึง 2020 ก่อนช่วงที่ใช้
6. **Warm-up ของ indicator** GrokBot คำนวณ ATR ตั้งแต่ปี 2017 Freqtrade เริ่มจาก 400 แท่งก่อน holdout ผลต่างของ ATR แบบ Wilder หลัง 400 แท่งเล็กเกินกว่าจะเปลี่ยนสัญญาณ (ทุกรอบตรงกัน)
7. **จังหวะ fill และ DCA** ไม่มีส่วนต่าง Freqtrade เลื่อนสัญญาณไปหนึ่งแท่งและ fill ที่ราคาเปิดแท่งถัดไปเหมือน GrokBot
   DCA ทำผ่าน `adjust_trade_position` ซึ่ง backtest เรียกที่ราคาเปิดของแท่ง โดยตัดสินจากแท่งที่ปิดไปแล้ว

ไม่ได้ปรับพารามิเตอร์ใดเพื่อบีบให้ตัวเลขตรง รันครั้งแรกได้ผลตามตาราง

### การจัดการความขัดแย้งระหว่าง strategy นี้กับกฎความเสี่ยง

Strategy ของ PR #23 เป็น spot ไม่ใช้ leverage และแบบที่ถูก freeze คือ "ไม่ขายขาดทุน" ซึ่งไม่มี stop เลย ขัดกับกฎ hard stop และ 0.5% ต่อไม้โดยตรง ผมแยกเป็นสองส่วน:

- **Parity run** ใช้ `GrokBotSbdEth4h` / `GrokBotSbdEth1d` ใน spot mode ไม่ inherit `GrokBotRiskBase` (stoploss ตั้งไว้ -99% คือไม่ทำงาน) เพื่อให้เทียบกับ PR #23 ได้ตรง
- **แสดงกฎความเสี่ยง** ใช้ `GrokBotSbdRisk` ซึ่งใช้สัญญาณเข้าออกชุดเดียวกัน (pivot) แต่เข้าไม้เดียว ไม่ถัว มี hard stop 2% จากราคาเข้า (stoploss -6% ของ stake ที่ 3x) และขนาดไม้ 0.5% ของ equity

ผล backtest ของ `GrokBotSbdRisk` บน Binance USDT-M futures (BTC, ETH, SOL, 4H, ช่วงเดียวกับ holdout, 3x isolated, เปิด protections):

| | ค่า |
|---|---|
| จำนวนไม้ | 550 |
| ผลตอบแทน | -3.32% (10,000 เป็น 9,667.69 USDT) |
| โดน stop | 252 ไม้ เฉลี่ย -6.12% ของ stake (45.71 ถึง 50.92 USDT ต่อไม้ คือราว 0.5% ของ equity ขณะนั้น) |
| วันที่แย่ที่สุด | -234.02 USDT |
| Max drawdown | 10.68% |
| stop ที่ถูกเลื่อน | 0 จาก 550 ไม้ |

ตัวเลขนี้ยืนยันว่ากฎทำงาน ไม่ได้บอกว่า strategy มี edge ผลเป็นลบและสอดคล้องกับ NO-GO ของ PR #23

### คำตัดสิน PASS / FAIL

ตามกติกา 4 ข้อของ Fable: **ETH 4H = PASS, ETH 1D = PASS** รายละเอียดทุกเกณฑ์ นิยาม max drawdown และ profit factor อยู่ใน [`parity-verdict.md`](parity-verdict.md)

## 5. กฎความเสี่ยงใน `GrokBotRiskBase`

ที่มา: `RULES.md` และ `trading/scalping/risk_guard.py` ของ GrokBot

| กฎของ GrokBot | ใน Freqtrade | การตีความ |
|---|---|---|
| เสี่ยง 0.5% ของ equity ต่อไม้ คิดจากระยะ stop | `custom_stake_amount`: `risk = 0.005 x equity`, `stake = risk / ((ระยะ stop + ต้นทุนไปกลับ) x leverage)` | equity = ทุนตั้งต้น + กำไรขาดทุนที่ปิดแล้ว ต้นทุนไปกลับตั้งไว้ 0.10% เพื่อให้ขาดทุนรวมค่าธรรมเนียมไม่เกินงบ เหมือน `unit_worst_loss` ของ GrokBot ถ้า stake ต่ำกว่าขั้นต่ำของ exchange จะไม่เข้าไม้ (ไม่ปัดขึ้น) |
| Isolated, leverage ไม่เกิน 3x | `leverage()` คืนค่าไม่เกิน 3 เสมอ และ `bot_start` ปฏิเสธ config ที่ไม่ใช่ isolated | spot ใช้ 1x |
| Hard stop ไม่ trailing | `trailing_stop = False`, `use_custom_stoploss = False`, `stoploss_on_exchange = True` | `bot_start` ปฏิเสธการรันถ้า subclass หรือ config เปิด trailing, custom stoploss, position adjustment, Edge, ปิด `stoploss_on_exchange` หรือตั้ง `dry_run: false` |
| ขาดทุนรายวัน 2.5% หยุดเปิดไม้ใหม่ รีเซ็ต 00:00 UTC | `confirm_trade_entry` และ `custom_stake_amount` ตรวจทุกครั้งก่อนเข้า `bot_loop_start` ตรวจทุกรอบใน dry-run | ขาดทุนของวัน = กำไรขาดทุนที่ปิดวันนี้ + ขาดทุนที่ยังไม่ปิดของไม้ที่เปิดอยู่ กำไรที่ยังไม่ปิดไม่นำมาหักล้าง เมื่อถึง 2.5% ของ equity ต้นวันจะล็อกจนถึง 00:00 UTC แม้ราคาฟื้น |
| แพ้ติดกัน 3 ไม้ พัก 30 นาที | `confirm_trade_entry` ดู 3 ไม้ล่าสุดที่ปิด | GrokBot รีเซ็ตตัวนับหลังเริ่มพัก ที่นี่ดูจาก 3 ไม้ล่าสุดโดยตรง ผลเหมือนกันในกรณีปกติ |
| ไม่มีสัญญาณ ถือเงินสด | base class ไม่สร้างคำสั่งเข้าเอง และปฏิเสธ `force_entry_enable` | |

ข้อแตกต่างจาก GrokBot ที่ควรรู้:

- **Kill-switch หยุดเฉพาะไม้ใหม่** ไม้ที่เปิดอยู่ยังวิ่งไปถึง stop ของตัวเอง ขาดทุนของวันจึงเกิน 2.5% ได้ ถ้าหลายไม้โดน stop หลังสวิตช์ทำงาน
  `RiskGuard.can_open` ของ GrokBot เข้มกว่า: ปฏิเสธไม้ใหม่ถ้าขาดทุนกรณีแย่สุดของไม้นั้นรวมกับไม้ที่เปิดอยู่จะเกินงบของวัน ส่วนนี้ยังไม่ได้ port
- **ขาดทุนที่ยังไม่ปิดนับทั้งก้อน** รวมส่วนที่เกิดก่อนเที่ยงคืนด้วย เพราะไม่ได้เก็บราคา ณ ต้นวัน ผลคือเข้มกว่าเล็กน้อย
- **ไม่ใช้ protection `MaxDrawdown` ของ Freqtrade กับกฎ 2.5%** เพราะมันรวมอัตรากำไรต่อ stake ของแต่ละไม้ ไม่ใช่ equity ของบัญชี ไม้ที่โดน stop หนึ่งไม้ (-6% ของ stake) จะทำให้มันทำงานทันทีทั้งที่บัญชีเสียแค่ 0.5%
  ใช้ `StoplossGuard` (โดน stop 3 ครั้งใน 24 ชั่วโมง ล็อก 30 นาที) เป็นชั้นที่สองแทน
- ระหว่างทำพบบั๊กของตัวเองหนึ่งจุดและแก้แล้ว: ตัวกรอง `close_date` ของ Freqtrade เป็นแบบ "มากกว่า" ไม้ที่ปิดตรง 00:00 UTC จึงหลุดจากการนับ ทำให้ kill-switch พลาดหนึ่งครั้งใน backtest มี test กันไว้แล้ว

### ผลจาก reviewer (subagent อ่านอย่างเดียว)

Reviewer ตรวจ 4 เรื่อง: look-ahead, ความปลอดภัย, ความถูกต้องของ risk base, และเส้นทาง live/dry-run

- **Look-ahead: ไม่พบ** สัญญาณบน ETH 4H จริง 10,913 แท่ง ตัดที่ 60 จุดสุ่มต่อ detector ไม่มีสัญญาณเปลี่ยน
- **ความปลอดภัย: ไม่พบปัญหา** `dry_run` เป็น true ทั้งสอง config, key / secret / token ว่าง, ไม่มีข้อมูลส่วนตัวในไฟล์ใหม่
- **Risk base: สูตรขนาดไม้ เพดาน leverage ขอบวัน และ timezone ถูกต้อง** แต่พบช่องโหว่ที่แก้แล้วใน commit ที่สอง:
  - ถ้าโค้ดตรวจความเสี่ยง error Freqtrade จะถือว่า "ยืนยันเข้าไม้" และใช้ stake เต็มที่เสนอ ตอนนี้ทั้ง `confirm_trade_entry` และ `custom_stake_amount` ปฏิเสธไม้เมื่อ error (fail closed)
  - `edge.enabled`, `order_types` จาก config, `dry_run: false`, และค่าพัก 30 นาทีที่ถูกลด ไม่เคยถูกตรวจ ตอนนี้ `grok_validate` ปฏิเสธทั้งหมด และถูกเรียกก่อนเข้าไม้ครั้งแรกด้วย เผื่อ subclass เขียนทับ `bot_start`
  - ราคาที่ใช้ตี unrealized ถูกกรองตามเวลาแล้ว (กันกรณีคู่เหรียญมีข้อมูลเริ่มไม่พร้อมกันใน backtest)
  - ตัวล็อก kill-switch รีเซ็ตเมื่อเวลาเดินถอยหลัง (เริ่ม backtest รอบใหม่)
- **ยังไม่ได้แก้:**
  - บน Binance ใน fork รุ่นนี้ stop บน exchange วางได้เฉพาะแบบ stop-limit (limit ห่างจากราคา stop ราว 1%) ราคาที่กระโดดข้ามช่วงนั้นจะไม่ถูก fill มีผลเฉพาะ live ใน dry-run bot บังคับ stop เอง
  - ตัวล็อก kill-switch อยู่ในหน่วยความจำ restart bot แล้วหาย ถ้าขาดทุนของวันยังเกิน 2.5% จะล็อกใหม่เอง แต่ถ้าล็อกเพราะขาดทุนค้างที่ฟื้นแล้ว จะไม่ล็อกซ้ำ
  - ใน backtest kill-switch ถูกประเมินเฉพาะตอนมีสัญญาณเข้า ใน dry-run ประเมินทุกรอบ backtest จึงหลวมกว่าเล็กน้อย

ผล backtest ของ `GrokBotSbdRisk` หลังแก้เท่าเดิมทุกตัวเลข (550 ไม้, -3.32%)

## 6. วิธีรัน dry-run

```bash
cd ~/GrokBot-freqtrade

# ตรวจ config และ strategy แบบ offline
.venv/bin/freqtrade list-strategies -c user_data/config.grokbot.json

# ข้อมูล futures สำหรับ backtest (ไม่ใช้ key)
.venv/bin/freqtrade download-data -c user_data/config.grokbot.json -t 4h 8h --timerange 20230601-20261201

# backtest strategy ที่ใช้กฎความเสี่ยง
.venv/bin/freqtrade backtesting -c user_data/config.grokbot.json -s GrokBotSbdRisk \
    --timerange 1698436800-1796083200 --enable-protections

# dry-run (จำลองทั้งหมด ไม่ต้องมี key) หยุดด้วย Ctrl+C
.venv/bin/freqtrade trade -c user_data/config.grokbot.json \
    --db-url sqlite:///user_data/tradesv3.grokbot.dryrun.sqlite
```

Fork รุ่นนี้ไม่มีคำสั่ง `freqtrade show-config` (เพิ่มเข้ามาใน Freqtrade รุ่นหลัง) ใช้ `list-strategies` และ `backtesting` ตรวจ config แทน

ทดสอบ dry-run แล้ว 50 วินาที (และอีก 25 วินาทีหลังแก้ตาม reviewer): bot ขึ้นสถานะ RUNNING, log แจ้ง "Dry run is enabled. All trades are simulated.", ไม่มี error, ปิดด้วย SIGINT ได้ปกติ ไม่มีไม้เปิดในช่วงนั้น

### FreqUI (หน้าเว็บของ Freqtrade) เฉพาะ localhost

ติดตั้งแล้วด้วย `.venv/bin/freqtrade install-ui` (FreqUI 3.3.1 รุ่นล่าสุด ติดตั้งผ่านโดยไม่ต้องแก้อะไร ไฟล์อยู่ใน `freqtrade/rpc/api_server/ui/installed/` ซึ่ง gitignored)
`api_server` เปิดอยู่ใน `user_data/config.grokbot.json` ผูกกับ `127.0.0.1` พอร์ต 8080 เท่านั้น

```bash
cd ~/GrokBot-freqtrade

# แบบที่ 1: dry-run พร้อม API server (bot จำลองการซื้อขายและมีหน้าเว็บ)
.venv/bin/freqtrade trade -c user_data/config.grokbot.json \
    --db-url sqlite:///user_data/tradesv3.grokbot.dryrun.sqlite

# แบบที่ 2: webserver อย่างเดียว (ไม่มี bot ใช้ดูข้อมูลและรัน backtest จากหน้าเว็บ)
.venv/bin/freqtrade webserver -c user_data/config.grokbot.json
```

- เปิด browser บนเครื่องนี้ที่ `http://127.0.0.1:8080` ช่อง URL ของ bot ในหน้า login ใส่ `http://127.0.0.1:8080`
- Username และ password อยู่ในไฟล์ `user_data/config.grokbot.secrets.json` (key `api_server.username` และ `api_server.password`) ไฟล์นี้ gitignored สิทธิ์ 600 และถูกโหลดอัตโนมัติผ่าน `add_config_files` ใน config หลัก
  ดูค่าด้วย `cat user_data/config.grokbot.secrets.json` บนเครื่องนี้เท่านั้น อย่า commit และอย่าส่งต่อ
- สร้างรหัสใหม่: `.venv/bin/python -I scripts/grokbot/make_api_secrets.py --rotate` (ไฟล์หายก็ใช้คำสั่งเดียวกันโดยไม่ต้องใส่ `--rotate`) ถ้าไม่มีไฟล์นี้ Freqtrade จะไม่ยอมเริ่มด้วย config นี้
- หยุด: กด Ctrl+C ใน terminal ที่รันอยู่ หรือ `pkill -TERM -f "freqtrade (trade|webserver)"` แล้วตรวจด้วย `lsof -nP -iTCP:8080 -sTCP:LISTEN` ว่าไม่มีอะไรฟังอยู่
- ห้ามเปลี่ยน `listen_ip_address` เป็น `0.0.0.0` `GrokBotRiskBase` จะปฏิเสธการเริ่ม bot ถ้า API ไม่ได้ผูกกับ localhost ถ้าจะดูจากเครื่องอื่นให้ใช้ SSH tunnel: `ssh -L 8080:127.0.0.1:8080 <เครื่องนี้>`

ผลตรวจ (รันสั้นๆ แล้วหยุด ไม่ได้เปิดค้างไว้):

| ตรวจ | ผล |
|---|---|
| `freqtrade webserver` ราว 12 วินาที | ฟังที่ `127.0.0.1:8080` เท่านั้น (`lsof`) `/api/v1/ping` ตอบ `pong` หน้า `/` ตอบ 200 เป็นหน้า FreqUI |
| เรียกผ่าน IP ของเครื่องในวง LAN | ต่อไม่ได้ (ไม่ได้ฟังที่ `0.0.0.0`) |
| Login | รหัสจากไฟล์ secrets ได้ token ไม่ใส่รหัสได้ 401 รหัสผิดได้ 401 |
| `freqtrade trade` (dry-run) ราว 50 วินาที | `show_config` ตอบ `dry_run: true`, `state: running`, `force_entry_enable: false` ไม่มีไม้เปิด |
| Secrets ใน log | ไม่พบ password, jwt secret หรือ ws token ใน log ของทั้งสองรอบ |

หมายเหตุ: FreqUI 3.3.1 เป็นรุ่นปัจจุบัน ส่วน API ของ base ปี 2022 เป็นรุ่น 2.15 หน้า login, ping และ `show_config` ใช้ได้ แต่ผมไม่ได้เปิดดูทุกหน้าใน browser หน้าที่ต้องใช้ endpoint ที่ base ปี 2022 ยังไม่มีอาจว่างหรือแจ้ง error
ถ้าเจอ ให้ใช้สาขา `grokbot/paper-setup-upstream` (API รุ่นปัจจุบัน) หรือติดตั้ง UI รุ่นเก่าด้วย `freqtrade install-ui --ui-version <รุ่น>`
`ws_token` ถูกสร้างไว้ในไฟล์ secrets ด้วย base ปี 2022 ยังไม่ใช้ค่านี้ base ใหม่ใช้

ห้ามเปลี่ยน `dry_run` เป็น `false` ใน config นี้ และห้ามใส่ key กฎของ GrokBot คือ live ปิดจนกว่าจะพิสูจน์ edge หลังหักค่าธรรมเนียมบน out-of-sample ซึ่ง strategy นี้ไม่ผ่าน

## 7. Tests

```bash
.venv/bin/python -m pytest tests/grokbot -q -p no:cacheprovider
```

| ชุด | ผล |
|---|---|
| `tests/grokbot` (ใหม่) | 52 ผ่าน |
| รวมกับ test เดิมที่เกี่ยวข้อง (`test_wallets`, `test_protections`, `test_persistence`, `test_strategy_helpers`, `test_configuration`) | 465 ผ่าน, 1 ข้าม |

Test ใหม่ครอบคลุม: ขนาดไม้ (0.5% ที่ stop, stop กว้างไม้เล็ก, รวมต้นทุน, ขั้นต่ำและเพดาน, spot กับ futures), เพดาน leverage 3x,
การปฏิเสธ config ที่ผ่อนกฎ, การปิดประตูเมื่อตัวตรวจเองพัง (fail closed), kill-switch 2.5% (เกณฑ์, realized + unrealized, กำไรค้างไม่หักล้าง, ขอบวัน 00:00 UTC, ล็อกถึงเที่ยงคืนแล้วรีเซ็ต),
พัก 30 นาทีหลังแพ้ 3 ไม้, และสัญญาณไม่มองอนาคต (สัญญาณของแท่งเดิมไม่เปลี่ยนเมื่อเพิ่มแท่งใหม่ ทั้ง 3 detector)

Test เดิมที่รันไม่ได้: `tests/optimize/*` และ `tests/strategy/test_interface.py` เพราะ import scikit-learn / scikit-optimize ซึ่งไม่ได้ติดตั้ง ไม่เกี่ยวกับโค้ดที่เพิ่ม

## 8. การตัดสินใจ

| เรื่อง | ตัดสินใจ | เหตุผล |
|---|---|---|
| Sync fork กับ upstream | ไม่ sync ทำบน fork ตามที่เป็น | upstream เปลี่ยนไฟล์ใน `.github/workflows/` 11 ไฟล์ โจทย์ห้ามแตะ |
| Python | 3.10 ไม่ใช่ 3.11+ | โค้ดปี 2022 และ dependency ที่ pin ไม่รองรับ 3.11 |
| ชื่อคู่เหรียญ futures | `BTC/USDT`, `ETH/USDT`, `SOL/USDT` | Fork รุ่นนี้ (ccxt 1.x) ไม่รู้จัก `BTC/USDT:USDT` ลองแล้วได้รายการคู่เหรียญว่าง หลัง sync ต้องเปลี่ยนเป็นแบบมี `:USDT` (มีหมายเหตุใน config) |
| Parity run | Spot ไม่ใช้ risk base | ดูข้อ 4 |
| Slippage | รวมใน fee เป็น 0.15% | Freqtrade ไม่มีค่า slippage |
| Exit ของ parity strategy | ใช้ `custom_exit` ไม่ใช้คอลัมน์ `exit_long` | Freqtrade ทิ้งสัญญาณเข้าถ้าแท่งเดียวกันมี `exit_long` ส่วน GrokBot ให้สัญญาณเข้าชนะเมื่อไม่มี position |
| Variant ที่ port | `noloss` และ `nostop` | สองชุดที่ต้องเทียบเป็น `noloss` ทั้งคู่ variant `stop` (3 x ATR) ยังไม่ได้ port |
| Strategy ใน paper config | `GrokBotSbdRisk` | ต้องมี strategy หนึ่งตัวให้ dry-run รันได้ เป็นตัวอย่างการต่อสาย ไม่ใช่ strategy ที่แนะนำ |
| `MaxDrawdown` protection | ไม่ใช้ | ดูข้อ 5 |

## 9. ปัญหาและสิ่งที่ยังไม่เสร็จ

- **Fork เก่ามาก** Freqtrade รุ่นปี 2022 กับ ccxt 1.83 ยังดึงข้อมูล Binance และรัน dry-run ได้ในวันนี้ แต่ไม่มีใครดูแลแล้ว และอาจพังเมื่อ Binance เปลี่ยน API
  ไม่ควรใช้ paper ระยะยาวบนรุ่นนี้
- `GrokBotRiskBase` เขียนกับ interface ปี 2022 Freqtrade รุ่นใหม่เปลี่ยน signature ของ callback บางตัว (เช่น `custom_stake_amount` ได้ `leverage` เพิ่ม) หลัง sync ต้องตรวจและรัน test ซ้ำ
- ยังไม่ได้ port งบความเสี่ยงก่อนเปิดไม้ของ `RiskGuard.can_open` (ข้อ 5)
- Parity ตรวจเฉพาะ ETH 4H, ETH 1D และ BTC 4H ยังไม่ได้ตรวจ BTC 1D, SOL และ variant `stop` / detector `donchian` ใน backtest ของ Freqtrade (indicator ของ `donchian` มี test เรื่องไม่มองอนาคตแล้ว)
- ใน dry-run / live `custom_exit` ของ parity strategy ถูกเรียกทุกรอบของ bot ไม่ใช่เฉพาะตอนเปิดแท่ง จึงอาจขายกลางแท่งเมื่อราคากลับมามีกำไร ต่างจาก backtest เล็กน้อย ไม่กระทบ parity run
- Dry-run ทดสอบแค่ 50 วินาที ยังไม่เห็นการเปิดปิดไม้จริงใน dry-run

## 10. ขั้นต่อไป

1. Kit ตัดสินใจเรื่อง sync fork: กด "Sync fork" บน GitHub (หรือใช้ token ที่มีสิทธิ์ `workflow`) แล้ว rebase สาขานี้ ติดตั้งใหม่ด้วย Python 3.12 และเปลี่ยนชื่อคู่เหรียญเป็น `BTC/USDT:USDT`
2. หลัง sync รัน parity ซ้ำด้วยคำสั่งในข้อ 4 ตัวเลขควรได้เท่าเดิม ถ้าไม่เท่าแปลว่า backtest engine รุ่นใหม่ต่างจากรุ่นนี้
3. Port `can_open` (งบความเสี่ยงก่อนเปิดไม้) เข้า `GrokBotRiskBase`
4. เลือก strategy ที่ผ่านเกณฑ์ out-of-sample ของ GrokBot มาใส่บน `GrokBotRiskBase` ก่อนเริ่ม paper จริง strategy ของ PR #23 เป็น NO-GO

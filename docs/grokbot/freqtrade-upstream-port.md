# GrokBot บน Freqtrade รุ่นปัจจุบัน: parity verdict, FreqUI และการย้ายไป base ของ upstream

**DO NOT MERGE. Backtest / dry-run เท่านั้น ไม่มี API key ไม่มีคำสั่งซื้อขายจริง**

วันที่ทำ: 2026-12-25 เครื่อง Mac mini ของ Kit (macOS arm64)

| | Base ปี 2022 | Base ปัจจุบัน |
|---|---|---|
| สาขา | `grokbot/paper-setup` (PR #1) | `grokbot/paper-setup-upstream` (สาขานี้) |
| ตั้งต้นจาก | `develop` ของ fork, commit `6fd003c65` (2022-05-17) | `upstream/develop`, commit `98b7264b6` (2026-12-24) |
| Freqtrade | `develop-6fd003c65` | `2026.11-dev-98b7264b6` |
| Python / venv | 3.10.19 / `.venv` | 3.12.12 / `.venv-upstream` |
| ccxt | 1.83.1 | 4.5.98 |
| Test ของ GrokBot | 52 ผ่าน | 54 ผ่าน |
| Parity ETH 4H / ETH 1D | PASS / PASS | PASS / PASS |

## 1. สรุปสั้น

- **Parity ผ่านทั้งสอง base ทั้งสองชุดข้อมูล** รอบซื้อขายตรงกับ GrokBot PR #23 ทุกรอบ (100%) ผลตอบแทนต่าง 0.16 ถึง 0.22 จุด max drawdown ต่างไม่ถึง 0.003 จุด
- ผลของสอง base ต่างกันเอง 0.0006 ถึง 0.007 จุดของผลตอบแทน สาเหตุคือ Freqtrade รุ่นใหม่ปัดจำนวนเหรียญตามขั้นต่ำของ exchange ใน backtest ไม่ได้มาจากโค้ดที่ย้ายมา (ข้อ 4)
- FreqUI ติดตั้งและตรวจแล้วบนทั้งสอง base ฟังที่ `127.0.0.1:8080` เท่านั้น รหัสอยู่ในไฟล์ที่ gitignored (ข้อ 5)
- Freqtrade รุ่นปัจจุบันรองรับ Hyperliquid futures (isolated และ cross) มีข้อจำกัดสองเรื่องที่ต้องรู้ก่อนใช้ (ข้อ 6)
- Strategy สาธิตกฎความเสี่ยง (`GrokBotSbdRisk`) ให้ผล backtest แย่ลงบน base ใหม่: -14.37% เทียบกับ -3.32% เพราะ Freqtrade รุ่นใหม่คิดค่าธรรมเนียม taker และ funding ซึ่งรุ่นปี 2022 ไม่ได้คิด (ข้อ 7) ตัวเลขใหม่ใกล้ความจริงกว่า
- PR #23 ยังเป็น NO-GO งานนี้ไม่ได้เปลี่ยนข้อสรุปนั้น ไม่ได้เปิด dry-run ค้างไว้

## 2. กติกา parity และนิยาม

กติกา (Fable กำหนด): holdout เดียวกัน ข้อมูลเดียวกัน ค่าธรรมเนียมเดียวกัน slippage เดียวกัน PASS ต้องผ่านครบ:

1. รอบซื้อขายตรงกันอย่างน้อย 95% "ตรงกัน" คือแท่งเข้าและแท่งออกเป็นแท่งเดียวกัน tolerance 0 (timestamp เปิดแท่งเท่ากันเป๊ะ) ถุงที่ยังถืออยู่ตอนจบนับเป็นหนึ่งรอบ ตรงกันเมื่อทั้งสองฝั่งถือถุงที่เปิดในแท่งเดียวกัน
2. ผลตอบแทนรวมต่างจากตัวเลขที่ GrokBot ตีพิมพ์ไม่เกิน 2 จุดเปอร์เซ็นต์ (ETH 4H +43.65%, ETH 1D +6.67%)
3. Max drawdown ต่างกันไม่เกิน 1 จุดเปอร์เซ็นต์ วัดด้วยนิยามเดียวกัน
4. รอบที่ไม่ตรงกันทุกรอบมีคำอธิบาย

นิยามที่ใช้กับทั้งสอง engine:

- **Equity ต่อแท่ง** = เงินสด + จำนวนเหรียญที่ถือ x ราคาปิดของแท่ง คำนวณที่ราคาปิดทุกแท่งใน holdout ถุงที่เปิดอยู่ตีราคาตามตลาด ไม่หักค่าขาย (นิยามเดิมของ `sbd_core.simulate` ของ GrokBot)
- **Max drawdown** = การลดลงจากจุดสูงสุดถึงจุดต่ำสุดที่มากที่สุดของเส้น equity นั้น จุดสูงสุดแรกคือเงินต้น 10,000 USDT
- **Profit factor** = กำไรรวมของรอบที่กำไร หารด้วยขาดทุนรวมของรอบที่ขาดทุน แบบ "รวมถุงค้าง" นับถุงที่ยังถือเป็นอีกหนึ่งรอบ ตีที่ราคาปิดแท่งสุดท้ายไม่หักค่าขาย
  รอบที่ปิดแล้วไม่มีรอบขาดทุนเลย (config เป็นแบบไม่ขายขาดทุน) ค่าเฉพาะรอบที่ปิดจึงหาไม่ได้ทั้งสองฝั่ง
- **ผลตอบแทนที่ใช้ตัดสิน** = ตัวเลขดิบของ Freqtrade (`final_balance` ซึ่งบังคับขายถุงตอนจบและหักค่าขาย 0.15%) เทียบกับตัวเลขที่ GrokBot ตีพิมพ์
  ตัวเลข "ตีราคาถุงแบบ GrokBot" แสดงประกอบเท่านั้น
- เส้น equity ของ Freqtrade สร้างจากไฟล์ export (ไม้ขาย) และ log ไม้ซื้อที่ strategy เขียนเมื่อตั้ง `GROKBOT_FILL_LOG` (อ่านอย่างเดียว ไม่มีผลต่อการซื้อขาย) ใช้วิธีเดียวกันทั้งสอง base
  Max drawdown ที่ Freqtrade รายงานเองคิดจากรอบที่ปิดแล้วเท่านั้น จึงไม่ได้ใช้

## 3. Parity verdict: base ปี 2022 เทียบกับ base ปัจจุบัน

Holdout: ETH 4H 2023-10-27 20:00 ถึง 2026-11-30 20:00 UTC (6,781 แท่ง), ETH 1D 2023-10-27 ถึง 2026-11-30 (1,131 แท่ง)
ข้อมูล: ไฟล์เดียวกันทั้งสอง base (`user_data/data/binance/ETH_USDT-4h.json`, `-1d.json`) ค่าธรรมเนียม 0.15% ต่อข้าง (fee 0.10% + slippage 0.05%)

### ETH 4H (`pivot/noloss/N5/k2`)

| เกณฑ์ | GrokBot | Freqtrade base 2022 | Freqtrade base ปัจจุบัน |
|---|---|---|---|
| จำนวนรอบ (ปิดแล้ว + ถุงค้าง) | 92 (91 + 1) | 92 (91 + 1) | 92 (91 + 1) |
| **(1) รอบที่ตรงกับ GrokBot** | | **92 / 92 = 100%** ผ่าน | **92 / 92 = 100%** ผ่าน |
| จำนวนไม้ถัวต่อรอบ | | ตรงทุกรอบ | ตรงทุกรอบ |
| กำไรต่อรอบที่ต่างมากสุด | | 0.019 USDT | 0.043 USDT |
| ผลตอบแทนรวม | +43.65% (ตีพิมพ์) | +43.441% (ดิบ) | +43.434% (ดิบ) |
| **(2) ส่วนต่างผลตอบแทน (ดิบ)** | | **-0.209 จุด** ผ่าน | **-0.216 จุด** ผ่าน |
| ผลตอบแทนเมื่อตีถุงแบบ GrokBot (ประกอบ) | +43.651% | +43.655% | +43.649% |
| Max drawdown (นิยามเดียวกัน) | 37.5104% | 37.5104% | 37.5088% |
| **(3) ส่วนต่าง max drawdown** | | **0.0001 จุด** ผ่าน | **0.0016 จุด** ผ่าน |
| Profit factor รวมถุงค้าง | 3.9649 | 3.9652 | 3.9649 |
| Profit factor ดิบของ Freqtrade (บังคับขายถุง) | | 3.9082 | 3.9080 |
| **(4) รอบที่ไม่ตรง** | | **0** ผ่าน | **0** ผ่าน |
| **คำตัดสิน** | | **PASS** | **PASS** |

### ETH 1D (`bb/noloss/N5/k2`)

| เกณฑ์ | GrokBot | Freqtrade base 2022 | Freqtrade base ปัจจุบัน |
|---|---|---|---|
| จำนวนรอบ (ปิดแล้ว + ถุงค้าง) | 9 (8 + 1) | 9 (8 + 1) | 9 (8 + 1) |
| **(1) รอบที่ตรงกับ GrokBot** | | **9 / 9 = 100%** ผ่าน | **9 / 9 = 100%** ผ่าน |
| จำนวนไม้ถัวต่อรอบ | | ตรงทุกรอบ | ตรงทุกรอบ |
| กำไรต่อรอบที่ต่างมากสุด | | 0.017 USDT | 0.138 USDT |
| ผลตอบแทนรวม | +6.67% (ตีพิมพ์) | +6.5088% (ดิบ) | +6.5082% (ดิบ) |
| **(2) ส่วนต่างผลตอบแทน (ดิบ)** | | **-0.161 จุด** ผ่าน | **-0.162 จุด** ผ่าน |
| ผลตอบแทนเมื่อตีถุงแบบ GrokBot (ประกอบ) | +6.668% | +6.668% | +6.668% |
| Max drawdown (นิยามเดียวกัน) | 37.4327% | 37.4326% | 37.4298% |
| **(3) ส่วนต่าง max drawdown** | | **0.0001 จุด** ผ่าน | **0.0028 จุด** ผ่าน |
| Profit factor รวมถุงค้าง | 1.2561 | 1.2561 | 1.2561 |
| Profit factor ดิบของ Freqtrade (บังคับขายถุง) | | 1.2485 | 1.2485 |
| **(4) รอบที่ไม่ตรง** | | **0** ผ่าน | **0** ผ่าน |
| **คำตัดสิน** | | **PASS** | **PASS** |

ตัวเลขดิบทุกค่า: `docs/grokbot/parity-results/oldbase-*.json` และ `newbase-*.json`

## 4. ส่วนต่างระหว่างสอง base มาจากไหน

มาจาก **Freqtrade รุ่นใหม่** ไม่ใช่จากโค้ดที่ย้ายมา:

- Freqtrade รุ่นปัจจุบันปัดจำนวนเหรียญของทุก order ใน backtest ตามขั้นของ exchange (ETH/USDT บน Binance ขั้นละ 0.0001 ETH) รุ่นปี 2022 ไม่ปัด
  ตัวอย่างรอบแรกของ ETH 4H: base 2022 ซื้อ 1.04100654 ETH, base ปัจจุบันซื้อ 1.0410 ETH เงินที่ใช้ต่อไม้จึงน้อยลงไม่เกิน 0.0001 ETH x ราคา (ราว 0.2 ถึง 0.4 USDT)
- ผลรวม: ผลตอบแทนดิบต่างกัน 0.007 จุด (4H) และ 0.0006 จุด (1D) max drawdown ต่างกันไม่ถึง 0.003 จุด
- สิ่งที่ไม่เปลี่ยน: สัญญาณ แท่งที่เข้าและออกทุกรอบ จำนวนไม้ถัวทุกรอบ ราคา fill และค่าธรรมเนียม 0.15%
- โค้ดสัญญาณ (`grokbot_sbd_core.py`) และตรรกะตัดสินใจใน `grokbot_sbd.py` เหมือนกันทุกบรรทัดในสองสาขา ที่แก้คือ signature ของ callback เท่านั้น (ข้อ 8)

## 5. FreqUI

ติดตั้งด้วย `freqtrade install-ui` ได้ทั้งสอง base โดยไม่ต้องแก้อะไร (FreqUI 3.3.1) ไฟล์ UI อยู่ใน `freqtrade/rpc/api_server/ui/installed/` (gitignored)

`api_server` ใน `user_data/config.grokbot.json`: `enabled: true`, `listen_ip_address: 127.0.0.1`, พอร์ต 8080 `dry_run` ยังเป็น true และ key ของ exchange ยังว่าง

```bash
cd ~/GrokBot-freqtrade
git checkout grokbot/paper-setup-upstream      # ใช้คู่กับ .venv-upstream

# แบบที่ 1: dry-run พร้อม API server (bot จำลองการซื้อขายและมีหน้าเว็บ)
.venv-upstream/bin/freqtrade trade -c user_data/config.grokbot.json \
    --db-url sqlite:///user_data/tradesv3.grokbot.upstream.dryrun.sqlite

# แบบที่ 2: webserver อย่างเดียว (ไม่มี bot ใช้ดูข้อมูลและรัน backtest จากหน้าเว็บ)
.venv-upstream/bin/freqtrade webserver -c user_data/config.grokbot.json
```

- เปิด browser บนเครื่องนี้ที่ `http://127.0.0.1:8080` ช่อง URL ของ bot ในหน้า login ใส่ `http://127.0.0.1:8080`
- Username และ password อยู่ในไฟล์ `user_data/config.grokbot.secrets.json` (key `api_server.username` และ `api_server.password`) ไฟล์เดียวกันใช้ได้ทั้งสองสาขา
  ไฟล์นี้ gitignored สิทธิ์ 600 และถูกโหลดอัตโนมัติผ่าน `add_config_files` ใน config หลัก ในไฟล์มี `jwt_secret_key` และ `ws_token` ที่สร้างแบบสุ่มด้วย
- สร้างรหัสใหม่: `.venv-upstream/bin/python -I scripts/grokbot/make_api_secrets.py --rotate` ถ้าไม่มีไฟล์นี้ Freqtrade จะไม่ยอมเริ่มด้วย config นี้
- หยุด: กด Ctrl+C ใน terminal ที่รันอยู่ หรือ `pkill -TERM -f "freqtrade (trade|webserver)"` แล้วตรวจด้วย `lsof -nP -iTCP:8080 -sTCP:LISTEN` ว่าไม่มีอะไรฟังอยู่
- ห้ามเปลี่ยน `listen_ip_address` เป็น `0.0.0.0` `GrokBotRiskBase` ปฏิเสธการเริ่ม bot ถ้า API ไม่ได้ผูกกับ localhost ถ้าจะดูจากเครื่องอื่นใช้ SSH tunnel: `ssh -L 8080:127.0.0.1:8080 <เครื่องนี้>`
- บน base ปี 2022 ใช้คำสั่งเดียวกันแต่เปลี่ยนเป็น `git checkout grokbot/paper-setup` และ `.venv/bin/freqtrade`

ผลตรวจ (รันสั้นแล้วหยุดทุกครั้ง ไม่มี process ค้าง):

| ตรวจ | Base 2022 | Base ปัจจุบัน |
|---|---|---|
| `freqtrade webserver` ราว 12 วินาที | ฟังที่ `127.0.0.1:8080` เท่านั้น ping ตอบ `pong` หน้า `/` ตอบ 200 เป็น FreqUI | เหมือนกัน |
| เรียกผ่าน IP ของเครื่องในวง LAN | ต่อไม่ได้ | ต่อไม่ได้ |
| Login | รหัสจากไฟล์ได้ token ไม่ใส่รหัสได้ 401 รหัสผิดได้ 401 | รหัสจากไฟล์ได้ token ไม่ใส่รหัสได้ 401 |
| `show_config` | `dry_run: true`, API รุ่น 2.15 | `dry_run: true`, API รุ่น 2.51 |
| `freqtrade trade` (dry-run) พร้อม API | ราว 50 วินาที: `state: running`, `dry_run: true`, ไม่มีไม้เปิด | ราว 35 วินาที: `state: running`, `dry_run: true`, isolated, คู่เหรียญ `BTC/USDT:USDT` `ETH/USDT:USDT` `SOL/USDT:USDT`, ไม่มีไม้เปิด ไม่มี error |
| Secrets ใน log | ไม่พบ | ไม่พบ |

ข้อควรรู้: FreqUI 3.3.1 ออกแบบมากับ API รุ่นปัจจุบัน บน base ปี 2022 (API 2.15) หน้า login, ping และ `show_config` ใช้ได้ แต่ผมไม่ได้เปิดดูทุกหน้าใน browser บางหน้าอาจว่างหรือแจ้ง error แนะนำให้ใช้ FreqUI กับ base ปัจจุบัน

## 6. Hyperliquid

Freqtrade base ปัจจุบันรองรับ Hyperliquid:

- `freqtrade list-exchanges` แสดง `Hyperliquid (Supported)`: `DEX: spot, isolated futures, cross futures`
- มีไฟล์ `freqtrade/exchange/hyperliquid.py` และ class รองรับ `(futures, isolated)` และ `(futures, cross)`
- Base ปี 2022 ไม่มี Hyperliquid

ตรวจจากโค้ดและคำสั่ง list เท่านั้น ไม่ได้ใช้ key ไม่ได้ดาวน์โหลดข้อมูล ไม่ได้ต่อ Hyperliquid

ข้อจำกัดที่เห็นในโค้ด ต้องจัดการก่อนใช้ Hyperliquid กับ `GrokBotRiskBase`:

- `ohlcv_has_history: False` Hyperliquid ให้แท่งราคาย้อนหลังจำกัด backtest ระยะยาวต้องใช้ข้อมูลจากแหล่งอื่น
- Stop บน exchange วางได้เฉพาะแบบ limit (`stoploss_order_types: {"limit": "limit"}`) config ของ Hyperliquid ต้องตั้ง `order_types.stoploss` เป็น `limit` ราคาที่กระโดดข้าม limit จะไม่ถูก fill
- ยังไม่ได้ทำ config ของ Hyperliquid และยังไม่ได้ทดสอบ dry-run กับ Hyperliquid

## 7. Strategy สาธิตกฎความเสี่ยง (`GrokBotSbdRisk`) บน base ปัจจุบัน

ไม่อยู่ในเกณฑ์ parity แต่รันเพื่อดูว่ากฎความเสี่ยงยังทำงานบน engine ใหม่ Binance USDT-M futures, BTC / ETH / SOL, 4H, ช่วง holdout เดียวกัน, 3x isolated, เปิด protections:

| | Base 2022 | Base ปัจจุบัน | Base ปัจจุบัน บังคับ fee 0.02% |
|---|---|---|---|
| จำนวนไม้ | 550 | 597 | 598 |
| ผลตอบแทน | -3.32% | -14.37% | -7.20% |
| ค่าธรรมเนียมต่อข้างที่ engine ใช้ | 0.02% (maker) | 0.05% (taker) | 0.02% |
| โดน stop | 252 ไม้ เฉลี่ย -6.12% ของ stake | 283 ไม้ เฉลี่ย -6.31% | 284 ไม้ เฉลี่ย -6.14% |
| Funding ที่คิด | 0 | -132.93 USDT | -136.40 USDT |
| วันที่แย่ที่สุด | -234.02 USDT | -281.45 USDT | -278.28 USDT |
| Max drawdown ที่ Freqtrade รายงาน | 10.68% | 20.12% | 16.70% |

สาเหตุของส่วนต่าง เรียงตามขนาด:

1. **ค่าธรรมเนียม (ยืนยันแล้วด้วยการรันซ้ำ)** Freqtrade ปี 2022 ใช้อัตรา maker 0.02% กับทุก order ใน backtest รุ่นปัจจุบันใช้ taker 0.05% ซึ่งตรงกับ market order ที่ strategy ใช้ บังคับ fee กลับเป็น 0.02% แล้วผลขยับจาก -14.37% เป็น -7.20%
2. **Funding (เห็นจาก export)** รุ่นปัจจุบันคิด funding ใน backtest รวม -133 USDT หรือราว 1.3 จุด export ของรุ่นปี 2022 ไม่มี funding เลย
3. **ขอบเวลาของการล็อกจาก `StoplossGuard` (เห็นจากตัวอย่าง ยังไม่ได้พิสูจน์ครบทุกไม้)** ตัวอย่าง 2023-12-18: โดน stop 3 ไม้ที่แท่ง 08:00 รุ่นปี 2022 ไม่เข้าไม้ที่แท่ง 12:00 รุ่นปัจจุบันเข้า
   ไม้ที่ตรงกันสอง base มี 526 ไม้ มีเฉพาะ base ปัจจุบัน 72 ไม้ เฉพาะ base 2022 24 ไม้ ในไม้ที่ตรงกัน 525 ไม้ปิดที่แท่งเดียวกัน

ข้อสังเกตสำหรับ Kit: กฎ "แพ้ 3 ไม้ พัก 30 นาที" แทบไม่มีผลบน timeframe 4H ของ base ปัจจุบัน เพราะ 30 นาทีหมดก่อนแท่งถัดไปเปิด ถ้าจะใช้ timeframe ใหญ่ ควรกำหนดการพักเป็นจำนวนแท่ง ผมยังไม่ได้เปลี่ยนกฎ
ผลยังเป็นลบทุกแบบ สอดคล้องกับ NO-GO ของ PR #23

## 8. สิ่งที่ย้ายมาและสิ่งที่แก้

ไม่ได้ merge หรือ rebase สาขาเก่าข้าม 17,220 commit สร้างสาขาใหม่จาก `upstream/develop` แล้วนำไฟล์ของ GrokBot มาวาง:

| ไฟล์ | การแก้ให้เข้ากับ Freqtrade ปัจจุบัน |
|---|---|
| `user_data/strategies/grokbot_sbd_core.py` | ไม่แก้ |
| `user_data/strategies/grokbot_sbd.py` | `custom_stake_amount` รับ `leverage`, `adjust_trade_position` รับ `current_entry_rate` / `current_exit_rate` / `current_entry_profit` / `current_exit_profit` ตรรกะไม่เปลี่ยน |
| `user_data/strategies/grokbot_risk_base.py` | `leverage()` รับ `entry_tag`, `bot_loop_start` รับ `current_time`, `custom_stake_amount` รับ `leverage` ที่ Freqtrade จะใช้จริงและคำนวณขนาดไม้จากค่านั้น (ไม่เกิน 3x) ตรวจ `stoploss_on_exchange` เฉพาะ dry-run / live เพราะ backtest ของรุ่นปัจจุบันปิดค่านี้เองก่อนเริ่ม |
| `user_data/config.grokbot.json` | ชื่อคู่เหรียญ futures เป็น `BTC/USDT:USDT`, `ETH/USDT:USDT`, `SOL/USDT:USDT` |
| `user_data/config.grokbot.parity-spot.json` | ไม่แก้ |
| `tests/grokbot/test_grokbot_risk.py` | ปรับการเรียก callback ตาม signature ใหม่ เพิ่ม test 2 ข้อ (ขนาดไม้ตาม leverage ที่ได้รับ, `stoploss_on_exchange` ใน backtest) |
| `scripts/grokbot/parity_verdict.py` | อ่าน export แบบ `.zip` ของรุ่นปัจจุบันได้ ใช้ไฟล์เดียวกันทั้งสองสาขา |
| `scripts/grokbot/make_api_secrets.py` | ไม่แก้ |
| `scripts/grokbot/parity_check.py` | ไม่ได้ย้ายมา `parity_verdict.py` ทำหน้าที่แทน |
| `.gitignore` | เพิ่มกฎของ GrokBot: commit ได้เฉพาะ config สองไฟล์และ `grokbot_*.py` ไฟล์ secrets และ `.venv-upstream` ถูก ignore |
| `docs/grokbot/requirements-py310-macos.txt` | ไม่ได้ย้ายมา base ปัจจุบันติดตั้งจาก `requirements.txt` ของ repo ได้ตรงๆ |

`edge` ถูกถอดออกจาก Freqtrade แล้ว การตรวจ `edge.enabled` ใน `grok_validate` ยังอยู่และไม่มีผลเสีย
Protection `StoplossGuard` ยังใช้ key เดิมได้

### ติดตั้ง base ปัจจุบันซ้ำ

```bash
cd ~/GrokBot-freqtrade
git checkout grokbot/paper-setup-upstream
~/.local/bin/uv venv --python 3.12 .venv-upstream
~/.local/bin/uv pip install --python .venv-upstream/bin/python -r requirements.txt -r requirements-dev.txt
~/.local/bin/uv pip install --python .venv-upstream/bin/python --no-deps -e .
.venv-upstream/bin/freqtrade --version      # freqtrade 2026.11-dev-98b7264b6
.venv-upstream/bin/freqtrade install-ui
```

ทั้งสอง venv ติดตั้งแบบ editable จากโฟลเดอร์เดียวกัน จึงต้องใช้ให้ตรงคู่: `.venv` กับสาขา `grokbot/paper-setup`, `.venv-upstream` กับสาขา `grokbot/paper-setup-upstream`
สลับด้วย `git checkout` ข้อมูลราคาและไฟล์ secrets ใน `user_data/` เป็นไฟล์ที่ git ไม่ติดตาม จึงอยู่ครบทั้งสองสาขา

### Tests

```bash
.venv-upstream/bin/python -m pytest tests/grokbot -q -p no:cacheprovider
```

| ชุด | ผล |
|---|---|
| `tests/grokbot` | 54 ผ่าน |
| รวม `tests/strategy/test_interface.py`, `tests/plugins/test_protections.py`, `tests/rpc/test_rpc_apiserver.py` ของ upstream | 297 ผ่าน |

ไม่ได้รัน test ทั้งชุดของ upstream

### รัน parity ซ้ำบน base ปัจจุบัน

```bash
SBD=~/GrokBot-simple/trading/scalping/research/simple_bb_atr_dca/sbd_core.py
mkdir -p user_data/backtest_results/verdict-new-eth-4h     # ต้องมีโฟลเดอร์ก่อน

GROKBOT_FILL_LOG=/tmp/grokbot-new-fills-eth-4h.jsonl .venv-upstream/bin/freqtrade backtesting \
    -c user_data/config.grokbot.parity-spot.json -s GrokBotSbdEth4h --pairs ETH/USDT \
    --timerange 1698436800-1796083200 --export trades \
    --backtest-directory user_data/backtest_results/verdict-new-eth-4h
.venv-upstream/bin/python -I scripts/grokbot/parity_verdict.py --sbd-core $SBD \
    --export "$(ls user_data/backtest_results/verdict-new-eth-4h/*.zip | tail -1)" \
    --strategy GrokBotSbdEth4h --fills /tmp/grokbot-new-fills-eth-4h.jsonl \
    --data user_data/data/binance/ETH_USDT-4h.json --config pivot/noloss/5/2 \
    --start 1698436800 --end 1796083200 --reference 0.4365 --label "ETH 4H (upstream base)"

# ETH 1D: -s GrokBotSbdEth1d, --timerange 1698364800-1796083200, ETH_USDT-1d.json,
#         --config bb/noloss/5/2, --start 1698364800, --reference 0.0667
```

Backtest ของรุ่นปัจจุบันโหลดรายการตลาดจาก Binance (ข้อมูลสาธารณะ ไม่ใช้ key) เพื่อรู้ขั้นของจำนวนเหรียญ จึงต้องต่ออินเทอร์เน็ต

## 9. การตัดสินใจ

| เรื่อง | ตัดสินใจ | เหตุผล |
|---|---|---|
| นิยาม "รอบตรงกัน" | แท่งเข้าและแท่งออกเท่ากันเป๊ะ tolerance 0 | ทั้งสอง engine fill ที่ราคาเปิดของแท่ง ไม่มีเหตุให้ผ่อน |
| ถุงค้างตอนจบ | นับเป็นหนึ่งรอบ เทียบที่แท่งเข้า | ทั้งสองฝั่งยังถืออยู่ Freqtrade แค่บังคับปิดในรายงาน |
| ผลตอบแทนที่ใช้ตัดสิน | ตัวเลขดิบของ Freqtrade | เข้มกว่าตัวเลขที่ปรับการตีราคาถุงแล้ว |
| Max drawdown | เส้น equity ตีราคาตามตลาดที่ราคาปิดทุกแท่ง | เป็นนิยามของ GrokBot และค่าของ Freqtrade เองมองไม่เห็นขาดทุนค้าง |
| ข้อมูล order รายไม้ | log แบบ opt-in ใน strategy (`GROKBOT_FILL_LOG`) | Export ปี 2022 ไม่มี order รายไม้ ใช้วิธีเดียวกันสอง base เพื่อเทียบกันได้ |
| ที่เก็บรหัส FreqUI | ไฟล์ `user_data/config.grokbot.secrets.json` โหลดผ่าน `add_config_files` | คำสั่งรันยังใช้ `-c` ไฟล์เดียว และไม่มีรหัสในไฟล์ที่ commit |
| กันเปิด API ออกนอกเครื่อง | เพิ่มการตรวจใน `GrokBotRiskBase` | ไม่พึ่งการอ่าน config ด้วยตาอย่างเดียว |
| วิธีย้าย base | สาขาใหม่จาก `upstream/develop` แล้ววางไฟล์ | ตามโจทย์ ไม่ merge ข้าม 4 ปี |
| โฟลเดอร์ทำงาน | ใช้ repo เดิม สลับสาขา ไม่สร้าง worktree นอก repo | โจทย์ห้ามแตะโฟลเดอร์อื่น ข้อเสียคือใช้ได้ทีละ base |
| Base ของ PR ใหม่ | สาขา `upstream-develop-mirror` ใน fork (ชี้ที่ `upstream/develop` `98b7264b6`) | `develop` ของ fork ตามหลัง 17,220 commit PR เข้าตรงนั้นจะแสดง commit ของ upstream ทั้งหมด |
| `stoploss_on_exchange` ใน backtest | ไม่ตรวจใน backtest / hyperopt | Freqtrade รุ่นปัจจุบันปิดค่านี้เองใน backtest ถ้าตรวจ backtest จะรันไม่ได้ dry-run / live ยังบังคับ |
| กฎพัก 30 นาที | ไม่เปลี่ยน | เป็นกฎของ GrokBot การเปลี่ยนเป็นจำนวนแท่งต้องให้ Kit ตัดสิน |

## 10. ปัญหาและสิ่งที่ยังไม่เสร็จ

- **Token มีสิทธิ์ `workflow`** (`gh auth status` แสดง scope `workflow`) ต่างจากที่โจทย์บอก การ push สาขาที่มีไฟล์ workflow ของ upstream จึงผ่าน ผมไม่ได้แก้ไฟล์ใดใน `.github/workflows/`
  สาขา `upstream-develop-mirror` และ `grokbot/paper-setup-upstream` มีไฟล์ workflow ของ upstream ตามที่ upstream เขียนไว้ และ GitHub Actions ของ fork เปิดอยู่ PR ใหม่จึงอาจทำให้ CI ของ upstream รันใน fork
- Clone เดิมเป็นแบบ shallow ผมดึงประวัติเต็มของ `upstream/develop` มา (`git fetch --unshallow`) เพื่อให้ push ได้ repo ในเครื่องจึงใหญ่ขึ้น
- ใช้ได้ทีละ base ในโฟลเดอร์เดียว (ดูข้อ 8)
- FreqUI บน base ปี 2022 ตรวจแค่ login, ping, `show_config` ยังไม่ได้เปิดดูใน browser ทั้งสอง base
- ส่วนต่างของ `GrokBotSbdRisk` ระหว่างสอง base: ข้อ 1 และ 2 ในข้อ 7 ยืนยันแล้ว ข้อ 3 (ขอบเวลาการล็อก) เห็นจากตัวอย่าง ยังไม่ได้ไล่ครบ 96 ไม้ที่ต่างกัน
- Dry-run ทดสอบแค่ 35 ถึง 50 วินาทีต่อ base ยังไม่เห็นการเปิดปิดไม้จริงใน dry-run
- ยังไม่มี config ของ Hyperliquid
- ยังไม่ได้ port งบความเสี่ยงก่อนเปิดไม้ของ `RiskGuard.can_open` (ค้างจากรอบก่อน)
- Parity ตรวจเฉพาะ ETH 4H และ ETH 1D

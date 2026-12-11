# CCYTool — Currency to CNY

A tiny Windows utility that recognizes foreign currency amounts (including Indonesian shorthand like `rb`/`jt`), converts them to CNY at editable rates, shows the result instantly and copies it to the clipboard.

## Two global hotkeys

| Hotkey | Action |
| --- | --- |
| **`Ctrl + Shift + M`** | Convert: reads clipboard (text first, image if no text) → popup → auto-copy |
| **`Ctrl + Shift + S`** | Screenshot OCR: forces clipboard image recognition → popup → auto-copy |

Both are fully customizable in Settings and cannot be set to the same combination.

## Quick usage (main path)

1. **Copy** an amount from anywhere and press `Ctrl+Shift+M`, or put a **screenshot** on the clipboard and press `Ctrl+Shift+S`
2. A floating popup shows the CNY result and the number is already copied — paste with `Ctrl+V`
3. The popup fades after a few seconds, or press `Esc`

No need to open the main window or touch the mouse.

## Which currency for unitless numbers

A number like `20,000` with **no currency symbol and no unit** needs a currency to convert from. By default it follows the currency selected in the main window (initially IDR). To fix it to one currency, use **Settings → Unitless numbers use**:

- **Follow current selection** (default): uses whatever the main window dropdown shows
- **Fixed currency**: always uses the chosen currency (e.g. always THB) regardless of the dropdown

Input with an explicit symbol (e.g. `Rp20,000`, `฿1,500`) always ignores this setting. The popup labels inferred amounts with the currency used (e.g. "按THB").

## Recognition rules

| Input | Meaning | Result |
| --- | --- | --- |
| `Rp325,4rb` | 325.4 thousand IDR | 325,400 |
| `Rp1,4jt` | 1.4 million IDR | 1,400,000 |
| `฿1,500` / `1.5K` | THB / thousand | 1,500 |
| `2万` / `3.5亿` | Chinese units | 20,000 / 350,000,000 |
| `Rp325400` | no unit | 325,400 |

- Currencies: IDR, THB, MYR, VND, USD, SGD, PHP, JPY, KRW, CNY
- Units: `rb`/ribu=1e3, `jt`/juta=1e6, `K`=1e3, `M`=1e6, `B`=1e9, 万=1e4, 亿=1e8
- Indonesian comma decimal (`325,4` = 325.4) handled automatically
- OCR corrects common misreads (`Rp32S` → `Rp325`) and filters date noise
- Multiple amounts in one text are listed individually (no summing)

## Rates & accuracy

Rates matter a lot (e.g. an old IDR rate of 0.00045 is ~24% off the live 0.000363). This tool:

- Ships with **live benchmark rates** fetched 2026-12-11, so offline results are already close
- **Auto-updates on startup** by default: fetches the latest rates in the background; silently falls back to built-in if offline
- **Manual update**: click "Update live rates" in Settings
- **Full control**: edit any currency's rate by hand for platform/bank settlement prices
- Settings shows the current rate source (built-in / live) and update time

> Rates are mid-market; actual buy/sell prices differ. Use your platform's settlement rate when needed.

## Main window & settings

- **Live convert**: type or paste, results update as you type
- **Screenshot OCR**: reads clipboard image using built-in Windows OCR (offline, free)
- **Source currency**: dropdown
- **Settings**: global hotkey, auto-copy, popup duration, auto-start, auto/manual rate update, and per-currency CNY rate
- **History**: recent conversions kept for 30 days

## Lightweight

- OCR initialized only when needed
- Rates stored offline; works without internet
- Config/history live next to the exe (`ccy_config.json` / `ccy_history.json`) — the folder is portable

## Source

`core.py` (parsing + rates), `ocr.py` (system OCR), `app.py` (UI + hotkey + tray), `test_core.py` (tests).

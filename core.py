# -*- coding: utf-8 -*-
"""货币速算 - 核心解析与汇率逻辑（与界面无关，便于测试）。"""

import os
import re
import sys
import json
import time

APP_TITLE = "货币速算"
APP_VERSION = "1.4"

# ---------------- 币种定义 ----------------
# code: (名称, 符号列表, 默认汇率=1单位外币折合多少人民币)
# 内置值来自 open.er-api.com 2026-12-11 实时汇率（离线基准，可联网更新覆盖）
CURRENCIES = {
    "IDR": ("印尼盾", ["Rp", "RP", "rp", "IDR", "idr"], 0.000363),
    "THB": ("泰铢", ["฿", "THB", "thb", "B"], 0.19730),
    "MYR": ("马来西亚林吉特", ["RM", "MYR", "myr"], 1.61990),
    "VND": ("越南盾", ["₫", "VND", "vnd"], 0.000257),
    "USD": ("美元", ["$", "USD", "usd", "US$"], 6.68820),
    "SGD": ("新加坡元", ["S$", "SGD", "sgd"], 5.16409),
    "PHP": ("菲律宾比索", ["₱", "PHP", "php"], 0.10420),
    "JPY": ("日元", ["¥", "JPY", "jpy"], 0.04141),
    "KRW": ("韩元", ["₩", "KRW", "krw"], 0.00507),
    "CNY": ("人民币", ["¥", "CNY", "元"], 1.0),
}
CURRENCY_ORDER = ["IDR", "THB", "MYR", "VND", "USD", "SGD", "PHP", "JPY", "KRW", "CNY"]

# 单位后缀 -> 倍数（按匹配优先顺序，长的在前）
UNIT_MULTIPLIERS = [
    ("juta", 1_000_000), ("jt", 1_000_000),
    ("ribu", 1_000), ("rb", 1_000),
    ("billion", 1_000_000_000), ("miliar", 1_000_000_000),
    ("million", 1_000_000), ("m", 1_000_000),
    ("thousand", 1_000), ("k", 1_000),
    ("亿", 100_000_000), ("万", 10_000),
]
# 中文数字内部使用的单位（避免与金额后缀混淆）
CN_UNITS = {"万": 10_000, "亿": 100_000_000}

# 金额正则：数字部分 + 可选币种 + 可选单位
# 数字允许：点、逗号作为分隔；如 325,4 / 1,500 / 1.234.567 / 1,234.56
NUM_RE = r"\d(?:[\d.,]*\d)?"
AMOUNT_RE = re.compile(
    r"(?P<sym>[^\W\d_]*)?\s*"          # 币种符号/字母（可选）
    r"(?P<num>" + NUM_RE + r")"
    r"\s*(?P<unit>juta|ribu|jt|rb|million|billion|miliar|thousand|[kKmMbB]|万|亿)?",
    re.UNICODE,
)


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def data_dir():
    d = app_dir()
    try:
        os.makedirs(d, exist_ok=True)
        if os.access(d, os.W_OK):
            return d
    except Exception:
        pass
    base = os.environ.get("APPDATA") or d
    fallback = os.path.join(base, "CCYTool")
    try:
        os.makedirs(fallback, exist_ok=True)
    except Exception:
        pass
    return fallback


DATA_DIR = data_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "ccy_config.json")
HISTORY_PATH = os.path.join(DATA_DIR, "ccy_history.json")
HISTORY_DAYS = 30
HISTORY_SECONDS = HISTORY_DAYS * 24 * 3600

RATES_VERSION = 2  # 内置汇率版本，升级时刷新旧值

DEFAULT_CONFIG = {
    "currency": "IDR",
    "rates": {code: info[2] for code, info in CURRENCIES.items()},
    "rates_version": RATES_VERSION,
    "rate_updated_at": "",  # 最近一次联网更新时间
    "auto_update_rates": True,  # 启动时自动更新汇率
    "rate_source": {},   # code -> "custom" | "builtin"
    "source_lang": "auto",  # auto | id | th | zh
    "auto_copy": True,
    "popup_seconds": 4,
    "hotkey": "Ctrl+Shift+M",
    "ocr_hotkey": "Ctrl+Shift+S",
    "default_currency_mode": "follow",  # follow=跟随当前选择；否则为具体币种 code
    "autostart": False,
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
        if isinstance(user, dict):
            for k, v in user.items():
                cfg[k] = v
            # 旧配置升级：空的热键字段回填默认值
            if not cfg.get("hotkey"):
                cfg["hotkey"] = DEFAULT_CONFIG["hotkey"]
            if not cfg.get("ocr_hotkey"):
                cfg["ocr_hotkey"] = DEFAULT_CONFIG["ocr_hotkey"]
            if not cfg.get("default_currency_mode"):
                cfg["default_currency_mode"] = DEFAULT_CONFIG["default_currency_mode"]
            # 内置汇率升级：用「用户文件里的」版本判断（不能用合并后的 cfg，
            # 因为默认值已是最新版，会掩盖旧配置导致迁移永不触发）
            user_ver = user.get("rates_version", 1)
            try:
                user_ver = int(user_ver or 1)
            except Exception:
                user_ver = 1
            if user_ver < RATES_VERSION:
                cfg["rates"] = {code: info[2] for code, info in CURRENCIES.items()}
                cfg["rate_source"] = {}
                cfg["rate_updated_at"] = ""
                cfg["rates_version"] = RATES_VERSION
                # 固化迁移结果，避免每次启动重复迁移
                try:
                    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                        json.dump(cfg, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass
            # 确保 rates 子键齐全
            rates = dict(cfg.get("rates") or {})
            for code, info in CURRENCIES.items():
                rates.setdefault(code, info[2])
            cfg["rates"] = rates
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------------- 联网汇率 ----------------
RATES_API = "https://open.er-api.com/v6/latest/CNY"


def fetch_live_rates(timeout=8):
    """
    从 open.er-api.com 拉取实时汇率，返回 (rates_dict, update_time, error)。
    rates_dict: {code: 1单位外币折合多少人民币}
    显式绕过系统代理（用户环境常有失效代理导致卡住）。
    """
    try:
        import urllib.request
        # 构造不代理的 opener
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(RATES_API, headers={"User-Agent": "CCYTool/1.3"})
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("result") != "success":
            return None, "", "汇率服务返回异常"
        raw = data.get("rates") or {}
        rates = {}
        for code in CURRENCIES:
            if code == "CNY":
                rates[code] = 1.0
            elif raw.get(code):
                rates[code] = 1.0 / float(raw[code])  # API: 1 CNY = X 外币 -> 取倒数
        updated = data.get("time_last_update_utc", "")
        return rates, updated, None
    except Exception as e:
        return None, "", "联网更新失败: %s" % e


def update_rates_from_network(cfg, timeout=8):
    """拉取并写回配置；返回 (是否成功, 提示)。"""
    rates, updated, err = fetch_live_rates(timeout)
    if err:
        return False, err
    cfg["rates"] = rates
    cfg["rate_updated_at"] = updated
    cfg["rates_version"] = RATES_VERSION
    # 联网更新视为非自定义（后续用户仍可在设置里改）
    cfg["rate_source"] = {}
    save_config(cfg)
    return True, "汇率已更新（%s）" % (updated or "实时")


def load_history():
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
    except Exception:
        return []
    cutoff = time.time() - HISTORY_SECONDS
    kept = []
    for r in data:
        try:
            if isinstance(r, dict) and float(r.get("ts", 0)) >= cutoff:
                kept.append(r)
        except Exception:
            continue
    if len(kept) != len(data):
        save_history(kept)
    return kept


def save_history(records):
    cutoff = time.time() - HISTORY_SECONDS
    kept = []
    for r in records or []:
        try:
            if isinstance(r, dict) and float(r.get("ts", 0)) >= cutoff:
                kept.append(r)
        except Exception:
            continue
    try:
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(kept, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return kept


# ---------------- 数字归一化 ----------------
def normalize_number(text, prefer_decimal_comma=False):
    """
    把带分隔符的数字串转为 float。
    规则：
      - 同时有点和逗号：最后一个分隔符是小数点
      - 只有一种分隔符：若最后一段是 1-2 位 -> 小数点；否则千分位
      - prefer_decimal_comma=True 时，单个逗号优先当小数点（印尼习惯）
    例：325,4 -> 325.4 ; 1,500 -> 1500 ; 1.234.567 -> 1234567 ; 1,234.56 -> 1234.56
    """
    s = str(text).strip()
    if not s:
        return None
    has_dot = "." in s
    has_comma = "," in s
    if has_dot and has_comma:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_comma:
        tail = s.rsplit(",", 1)[-1]
        # 逗号后恰好 3 位 -> 千分位（电商金额压倒性场景，如 636,919）
        # 1-2 位 -> 小数点（印尼习惯，如 325,4 / 1,4jt）
        # prefer_decimal_comma 只影响 1-2 位的判断，不影响 3 位
        if len(tail) == 3:
            s = s.replace(",", "")
        elif len(tail) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_dot:
        parts = s.split(".")
        if len(parts) > 2:
            # 多个点，且每段都是 3 位 -> 千分位
            if all(len(p) == 3 for p in parts[1:]):
                s = "".join(parts)
            # 否则保留最后一个点为小数点
            else:
                s = "".join(parts[:-1]) + "." + parts[-1]
        else:
            tail = parts[-1]
            if len(tail) == 3 and len(parts[0]) <= 3 and not prefer_decimal_comma:
                # 如 1.500 在印尼也可能是 1500，但更常见是 1.5；默认按小数
                s = s
    try:
        return float(s)
    except Exception:
        return None


def effective_currency(cfg, current_code):
    """无单位金额应使用的币种：
    - default_currency_mode='follow' -> 跟随主窗口当前选择
    - 具体 code -> 固定使用该币种
    """
    mode = cfg.get("default_currency_mode", "follow")
    if mode == "follow" or not mode:
        return current_code
    if mode in CURRENCIES:
        return mode
    return current_code


def detect_currency(sym, default_code):
    """根据符号推断币种 code；无法判断返回 default_code。"""
    if not sym:
        return default_code
    sym = sym.strip()
    for code, (_, symbols, _) in CURRENCIES.items():
        for s in symbols:
            if sym == s:
                return code
    # 长度<=3 的字母串，尝试大写匹配 code
    up = sym.upper()
    if up in CURRENCIES:
        return up
    return default_code


def correct_ocr_text(text):
    """
    OCR 常见误识别纠正（仅在数字上下文）：
      - S->5, O->0, o->0, l->1, I->1 （夹在数字之间或紧邻币种符号时）
      - 合并被拆开的金额：Rp32 + 4rb -> Rp32,4rb（用空格/逗号粘连时）
    仅做保守纠正，避免误伤正常文字。
    """
    if not text:
        return text
    s = text
    # 数字串里的字母误认：如 32S -> 325, 1O0 -> 100
    # 匹配：数字 + [SOolI] + 数字，或 Rp 后紧跟的字母+数字
    def fix_num(m):
        head = m.group(1)
        bad = m.group(2)
        tail = m.group(3)
        mapping = {"S": "5", "O": "0", "o": "0", "l": "1", "I": "1"}
        return head + mapping.get(bad, bad) + tail
    mapping = {"S": "5", "O": "0", "o": "0", "l": "1", "I": "1"}
    for _ in range(2):
        # 数字 + 误认字母 + (数字|逗号|点|单位)
        s = re.sub(r"(\d)([SOolI])(?=[\d,.]|\s*(?:rb|jt|ribu|juta|k|m)\b)",
                   lambda m: m.group(1) + mapping.get(m.group(2), m.group(2)), s)
        s = re.sub(r"(Rp|RP|rp)\s*([SOolI])(?=\d|[,])",
                   lambda m: m.group(1) + mapping.get(m.group(2), m.group(2)), s)
    # 合并被空格/逗号拆开的结构：数字(可能带币种) 空白+逗号 数字+单位
    # Rp32 4rb / Rp32, 4rb / 32 4rb -> Rp32,4rb / 32,4rb
    s = re.sub(r"(\d)\s*,\s+(\d+(?:\.\d+)?)\s*(rb|jt|ribu|juta|k|m)\b", r"\1,\2\3", s, flags=re.I)
    s = re.sub(r"(\d)\s+(\d+(?:\.\d+)?)\s*(rb|jt|ribu|juta|k|m)\b", r"\1,\2\3", s, flags=re.I)
    return s


def parse_amounts(text, default_currency="IDR", source_lang="auto", ocr=False, strict=False):
    """
    从文本中提取所有金额。
    ocr=True 时先做 OCR 误识别纠正；strict=True 时只收带币种符号或单位的金额
    （OCR 场景下过滤掉日期等纯数字噪声）。
    返回列表：[{raw, number, currency, unit, value, original}]
    """
    if not text:
        return []
    if ocr:
        text = correct_ocr_text(text)
    prefer_comma = source_lang == "id" or (source_lang == "auto" and default_currency == "IDR")
    results = []
    for m in AMOUNT_RE.finditer(text):
        sym = (m.group("sym") or "").strip()
        num_s = m.group("num")
        unit_s = m.group("unit") or ""
        # 跳过纯符号无数字的情况由正则保证有 num
        if not num_s:
            continue
        # 过滤掉明显不是金额的数字：例如单独的年份（4位19xx/20xx）且无符号无单位
        if not sym and not unit_s and re.fullmatch(r"(19|20)\d{2}", num_s):
            continue
        # 判断是否是真正的币种符号（未知字母串如 Nov/Dec 不算）
        known_sym = False
        if sym:
            up = sym.upper()
            known_sym = up in CURRENCIES or any(sym == s for _, ss, _ in CURRENCIES.values() for s in ss)
        # strict 模式：无已知币种符号且无单位的数字不收（过滤日期/年份/页码）
        if strict and not known_sym and not unit_s:
            continue
        code = detect_currency(sym, default_currency)
        number = normalize_number(num_s, prefer_decimal_comma=prefer_comma)
        if number is None:
            continue
        unit = 1
        if unit_s:
            for token, mult in UNIT_MULTIPLIERS:
                if unit_s.lower() == token.lower():
                    unit = mult
                    break
        value = number * unit
        original = m.group(0).strip()
        results.append({
            "raw": (sym + num_s + unit_s).strip(),
            "number": number,
            "currency": code,
            "unit": unit,
            "value": value,
            "original": original,
            "assumed": not known_sym,  # 无明确币种符号，使用了默认货币
        })
    return results


def to_cny(value, currency, cfg):
    rate = float(cfg.get("rates", {}).get(currency, CURRENCIES.get(currency, ("", [], 1.0))[2]))
    return value * rate


def format_money(amount, currency="CNY"):
    """人民币保留两位小数；外币按量级决定小数位。"""
    if currency == "CNY":
        return "¥{:,.2f}".format(amount)
    if amount >= 1_000_000:
        return "{:,.0f}".format(amount)
    if amount >= 1:
        return "{:,.2f}".format(amount)
    return "{:,.4f}".format(amount)


def format_cny(amount):
    return format_money(amount, "CNY")

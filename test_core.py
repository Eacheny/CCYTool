# -*- coding: utf-8 -*-
"""解析核心测试。"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core


def vals(text, cur="IDR", lang="auto"):
    return [(r["raw"], r["value"], r["currency"]) for r in core.parse_amounts(text, cur, lang)]


def main():
    # 用户截图中的两个例子（最关键）
    r = core.parse_amounts("Rp325,4rb")
    assert len(r) == 1, r
    assert r[0]["value"] == 325400, r
    assert r[0]["currency"] == "IDR", r
    print("PASS Rp325,4rb -> 325400 IDR")

    r = core.parse_amounts("Rp1,4jt")
    assert len(r) == 1 and r[0]["value"] == 1400000, r
    print("PASS Rp1,4jt -> 1400000 IDR")

    # 不带单位
    r = core.parse_amounts("Rp325400")
    assert len(r) == 1 and r[0]["value"] == 325400, r
    print("PASS 纯数字无单位")

    # 泰铢
    r = core.parse_amounts("฿1,500", "THB", "th")
    assert len(r) == 1 and r[0]["value"] == 1500, r
    print("PASS ฿1,500 -> 1500 THB")

    # K / M 单位
    r = core.parse_amounts("1.5K", "THB", "th")
    assert len(r) == 1 and abs(r[0]["value"] - 1500) < 1e-6, r
    print("PASS 1.5K -> 1500")

    # 中文单位
    r = core.parse_amounts("2万", "CNY", "zh")
    assert len(r) == 1 and r[0]["value"] == 20000, r
    print("PASS 2万 -> 20000")

    # 多金额逐个提取（不求和）
    r = core.parse_amounts("Rp325,4rb 和 Rp1,4jt", "IDR", "id")
    assert len(r) == 2, r
    assert [x["value"] for x in r] == [325400, 1400000], r
    print("PASS 多金额逐个提取")

    # 分隔符规则
    assert core.normalize_number("1,234.56") == 1234.56
    assert core.normalize_number("1.234.567") == 1234567
    assert core.normalize_number("325,4", prefer_decimal_comma=True) == 325.4
    print("PASS 小数点/千分位归一化")

    # 逗号后 3 位应为千分位（实测 bug：636,919 曾被当成 636.919）
    assert core.parse_amounts("636,919", "IDR", "id")[0]["value"] == 636919, "千分位 bug"
    assert core.parse_amounts("Rp636,919", "IDR", "id")[0]["value"] == 636919, "千分位 bug"
    assert core.parse_amounts("636,919.00", "IDR", "id")[0]["value"] == 636919.0
    assert core.parse_amounts("325,4", "IDR", "id")[0]["value"] == 325.4
    print("PASS 逗号3位千分位(636,919)与1-2位小数点")

    # 汇率换算（用内置基准值，避免硬编码过时汇率）
    cfg = {"rates": {c: i[2] for c, i in core.CURRENCIES.items()}}
    idr_rate = core.CURRENCIES["IDR"][2]
    v = core.to_cny(325400, "IDR", cfg)
    assert abs(v - 325400 * idr_rate) < 1e-6
    print("PASS 汇率换算 -> ¥%.2f (IDR rate %.6f)" % (v, idr_rate))

    # 无单位金额默认货币可指定
    assert core.effective_currency({"default_currency_mode": "follow"}, "THB") == "THB"
    assert core.effective_currency({"default_currency_mode": "IDR"}, "THB") == "IDR"
    assert core.effective_currency({"default_currency_mode": "THB"}, "IDR") == "THB"
    assert core.effective_currency({}, "IDR") == "IDR"
    print("PASS 无单位默认货币模式(follow/固定)")

    # assumed 标记：无币种符号的数字用了默认货币
    a = core.parse_amounts("20,000", "IDR", "id")[0]
    assert a["assumed"] is True and a["currency"] == "IDR" and a["value"] == 20000
    b = core.parse_amounts("Rp20,000", "IDR", "id")[0]
    assert b["assumed"] is False
    print("PASS assumed 标记(无单位/有符号)")

    # 旧配置迁移：无 rates_version 字段时，过时的 0.00045 必须被重置为内置值
    # （曾出 bug：默认配置预置了新版本号，导致迁移分支永不触发）
    import tempfile
    import json
    tmp_dir = tempfile.mkdtemp()
    old_cfg = {"currency": "IDR", "rates": {"IDR": 0.00045}, "hotkey": "Ctrl+Shift+M"}
    tmp_path = os.path.join(tmp_dir, "ccy_config.json")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(old_cfg, f)
    orig_path = core.CONFIG_PATH
    try:
        core.CONFIG_PATH = tmp_path
        migrated = core.load_config()
        assert migrated["rates"]["IDR"] == core.CURRENCIES["IDR"][2], "旧配置未迁移"
        assert migrated["rates_version"] == core.RATES_VERSION
    finally:
        core.CONFIG_PATH = orig_path
    print("PASS 旧配置汇率迁移(0.00045 -> 内置实时值)")

    print("\n全部测试通过")


if __name__ == "__main__":
    main()

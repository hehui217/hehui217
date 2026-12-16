# -*- coding: utf-8 -*-
"""test_verifier：两档制集中化 5 条。"""
import sys

from app.ai.verifier import Verifier  # noqa: E402

V = Verifier(band=1.0)
SNAP = {"t": 22.6, "h": 47.0, "air": 185, "light": 220}


class _FakeEngine:
    def template_answer(self, sensors, speech=False):
        return "温度22.6度，舒适。一切正常。"


def test_01_exact_pass():
    ok, fixed, bad = V.check("温度22.6度，舒适。", SNAP)
    assert ok and bad == []


def test_02_band_corrected():
    ok, fixed, bad = V.check("现在温度23度，还行。", SNAP)
    assert ok and "22.6" in fixed and "23度" not in fixed


def test_03_out_of_band_dropped():
    ok, _fixed, bad = V.check("温度26.9度。", SNAP)
    assert not ok and 26.9 in bad


def test_04_all_dropped_fallback_flag():
    ok, fixed, _bad = V.check("温度30度，湿度80。", SNAP)
    assert not ok and fixed is None
    text, used = V.fallback(_FakeEngine(), SNAP)
    assert used and "22.6" in text


def test_05_chinese_number_extracted():
    snap2 = {"t": 25.3, "h": 47.0, "air": 185, "light": 220}
    ok, _fixed, bad = V.check("温度二十五点三度。", snap2)   # 中文数字抽取→精确匹配
    assert ok and bad == []

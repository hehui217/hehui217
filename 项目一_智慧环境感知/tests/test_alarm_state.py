# -*- coding: utf-8 -*-
"""test_alarm_state：app 侧告警状态机（引擎侧 test_modes_alarms 原样保留）。"""
import sys

from app.ai.alarm_state import AlarmStateTracker  # noqa: E402


def test_new_alarm_tts_first():
    tr = AlarmStateTracker()
    d = tr.step("high", 2)
    assert d.event == "active" and d.tts and not d.escalated


def test_same_level_no_tts():
    tr = AlarmStateTracker()
    tr.step("high", 2)
    d = tr.step("high", 2)
    assert d.event == "active" and not d.tts


def test_escalation_forces_tts():
    tr = AlarmStateTracker()
    tr.step("mid", 1)
    d = tr.step("high", 2)
    assert d.tts and d.escalated


def test_recovery_needs_clean_streak2():
    tr = AlarmStateTracker()
    tr.step("high", 2)
    d1 = tr.step("steady", 0)
    assert not tr.alarm_active or d1.event != "steady"
    d2 = tr.step("steady", 0)
    assert d2.event == "steady" and d2.tts       # 第二拍干净才宣布恢复


def test_rearm_new_alarm_after_recovery():
    tr = AlarmStateTracker()
    tr.step("high", 2)
    tr.step("steady", 0)
    tr.step("steady", 0)
    d = tr.step("high", 2)
    assert d.event == "active" and d.tts

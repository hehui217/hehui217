# -*- coding: utf-8 -*-
"""test_tools：证据授权 6 条。"""
import sys

from app.ai.tools import ToolRegistry  # noqa: E402

T = ToolRegistry()
ALARM = {"level": 2}
NORMAL = {"level": 0}


def test_01_fan_off_rejected_alarm():
    g = T.authorize("FAN:OFF", ALARM)
    assert not g.ok and g.reason == "alarm_active" and g.advice


def test_02_buzzer_off_rejected_alarm():
    g = T.authorize("BUZZER:OFF", ALARM)
    assert not g.ok and g.reason == "alarm_active"


def test_03_fan_speed_out_of_range():
    g = T.authorize("FAN:SPEED:300", NORMAL)
    assert not g.ok and g.reason == "out_of_range"


def test_04_laser_disabled():
    g = T.authorize("LASER:ON", NORMAL)
    assert not g.ok and g.reason == "laser_disabled"


def test_05_fan_removed_pending_by_default():
    g = T.authorize("FAN:ON", NORMAL)          # 风扇已移除：默认 pending
    assert not g.ok and g.pending and g.reason == "pending"
    t_on = ToolRegistry(fan_ready=True)        # 预留开关仍可模拟接入
    g2 = t_on.authorize("FAN:ON", NORMAL)
    assert g2.ok and not g2.pending


def test_06_led_on_allowed():
    g = T.authorize("LED:ON", NORMAL)
    assert g.ok and g.reason == "ok"

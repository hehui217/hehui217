# -*- coding: utf-8 -*-
"""test_router：Router 22 条（优先级表逐条覆盖）。"""
import sys

from app.ai.router import Router  # noqa: E402

R = Router()


def _route(t, alarm=False):
    return R.route(t, alarm_active=alarm)


def test_01_intro_whoami():
    assert _route("你是谁").mode == "demo"


def test_02_intro_introduce():
    assert _route("介绍一下你自己").subtype == "intro"


def test_03_intro_ability():
    assert _route("你能干什么").subtype == "intro"


def test_04_selfcheck():
    assert _route("自检一下").subtype == "selfcheck"


def test_05_selfcheck_check_system():
    assert _route("检查一下系统").subtype == "selfcheck"


def test_06_selfcheck_status():
    assert _route("系统状态怎么样").subtype == "selfcheck"


def test_07_alarm_active_data_keyword():
    r = _route("现在温度多少", alarm=True)
    assert r.mode == "alarm" and r.mood_alert


def test_08_no_alarm_data_keyword_broadcast():
    r = _route("现在温度多少", alarm=False)
    assert r.mode == "broadcast"


def test_09_control_led_on():
    assert _route("打开LED").mode == "control"


def test_10_control_led_off():
    assert _route("关灯").mode == "control"


def test_11_control_song():
    assert _route("唱首歌").mode == "control"


def test_12_control_sleep():
    assert _route("我睡觉了").mode == "control"


def test_13_control_vent():
    assert _route("通个风").mode == "control"


def test_14_broadcast_temperature():
    assert _route("现在温度多少").mode == "broadcast"


def test_15_broadcast_air():
    assert _route("空气还好吗").mode == "broadcast"


def test_16_broadcast_where_danger():
    assert _route("哪里有危险").mode == "broadcast"


def test_17_broadcast_reminder():
    assert _route("有什么要提醒我的吗").mode == "broadcast"


def test_18_chat_joke():
    assert _route("讲个笑话").mode == "chat"


def test_19_chat_are_you_there():
    assert _route("在吗").mode == "chat"


def test_20_chat_guess():
    assert _route("猜猜我刚才做了什么").mode == "chat"


def test_21_low_confidence_fallback():
    r = _route("嗯嗯呃呃这个那个")
    assert r.mode == "chat" and r.subtype == "low" and r.confidence < 0.5


def test_22_alarm_active_pure_chat_mood():
    r = _route("讲个笑话", alarm=True)
    assert r.mode == "chat" and r.mood_alert

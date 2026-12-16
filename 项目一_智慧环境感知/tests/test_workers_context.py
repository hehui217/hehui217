# -*- coding: utf-8 -*-
"""test_workers_context：四 Worker 上下文隔离 5 条（铁律2）。"""
import sys

from app.ai.workers import ChatWorker, BroadcastWorker, AlarmWorker, ControlWorker  # noqa: E402

P = {"chat": "CHAT_PROMPT", "broadcast": "BC_PROMPT",
     "alarm": "AL_PROMPT", "control": "CT_PROMPT"}
HIST = [{"role": "user", "content": f"旧问题{i}"} for i in range(4)]


def test_01_chat_keeps_last2():
    w = ChatWorker(P)
    sl = w.history_slice(HIST)
    assert len(sl) == 2 and sl[-1]["content"] == "旧问题3"


def test_02_broadcast_zero_history():
    w = BroadcastWorker(P, sensor_block=lambda s, focus=None: "BLOCK")
    assert w.history_slice(HIST) == []


def test_03_alarm_zero_history_and_snapshot():
    w = AlarmWorker(P)
    ctx = {"sensors": {"seq": 3, "t": 30.5, "level": 2},
           "sensor_block": "【实时传感器】温度30.5℃",
           "alarm_detail": "温度超高"}
    assert w.history_slice(HIST) == []
    msg = w.user_message("怎么办", ctx)
    assert "告警进行中" in msg and "温度30.5℃" in msg


def test_04_control_device_state_only():
    w = ControlWorker(P)
    msg = w.user_message("开灯", {"device_state": "LED=自动;FAN=未接入"})
    assert "设备状态" in msg and "22.6" not in msg
    assert w.parse_intents("LED:ON\nFAN:SPEED:30") == ["LED:ON", "FAN:SPEED:30"]
    assert w.parse_intents("NONE") == []


def test_05_chat_mood_alert_in_system():
    w = ChatWorker(P)
    sys_p = w.system_prompt({"mood_alert": True})
    assert "另有告警" in sys_p

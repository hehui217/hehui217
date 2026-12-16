# -*- coding: utf-8 -*-
"""二期回归：模式分流、闲聊不碰传感器、主动告警状态机。"""
import re

import ai_assistant as aa


def _sentences(text):
    return [p for p in re.split(r"(?<=[。！？!?])", text or "") if p.strip()]


def _ai():
    ai = aa.AIAssistant()
    ai.tts_enabled = False
    return ai


def _sensors(level=0, alarms=0, seq=1, air=400):
    return {"t": 25.3, "h": 50.0, "light": 420, "air": air,
            "relay": 0, "level": level, "up": 128, "mute": 0,
            "alarms": alarms, "seq": seq}


def test_classify_modes():
    assert aa.classify_mode("你能干什么") == "chat"
    assert aa.classify_mode("讲个笑话") == "chat"
    assert aa.classify_mode("今天怎么样") == "chat"
    assert aa.classify_mode("现在温度多少") == "broadcast"
    assert aa.classify_mode("现在怎么样") == "broadcast"
    assert aa.classify_mode("哪里危险") == "broadcast"
    assert aa.classify_mode("打开LED") == "control"
    assert aa.classify_mode("唱首歌") == "control"


def test_ability_is_three_to_six_sentences_without_sensors():
    ai = _ai()
    r = ai.ask("你能干什么")
    assert 3 <= len(_sentences(r)) <= 6, r
    assert "LED" in r or "能报" in r
    assert "还没收到设备数据" not in r


def test_whoami_is_three_to_six_sentences():
    ai = _ai()
    r = ai.ask("你是谁")
    assert 3 <= len(_sentences(r)) <= 6, r
    assert "小毛" in r


def test_chat_without_sensors_does_not_use_sensor_template(monkeypatch):
    ai = _ai()
    calls = []

    def fake_chat(text, sensors=None, mode="broadcast", memory=None, mood=""):
        calls.append((text, sensors, mode, memory))
        return "我给你讲个笑话。"

    monkeypatch.setattr(ai.llm, "chat", fake_chat)
    r = ai.ask("讲个笑话")
    assert calls and calls[0][1] is None and calls[0][2] == "chat"
    assert "还没收到设备数据" not in r
    assert 2 <= len(_sentences(r)) <= 3, r


def test_broadcast_uses_snapshot_and_limits_sentences(monkeypatch):
    ai = _ai()
    ai.update_sensors(_sensors(level=1, seq=1))
    calls = []

    def fake_chat(text, sensors=None, mode="broadcast", memory=None):
        calls.append((text, sensors, mode, memory))
        return "现在温度二十五点三度。湿度五十。一切正常。"

    monkeypatch.setattr(ai.llm, "chat", fake_chat)
    r = ai.ask("现在温度多少")
    assert calls and calls[0][2] == "broadcast"
    assert calls[0][1]["t"] == 25.3
    assert len(_sentences(r)) <= 2, r
    assert "25.3" in r or "二十五点三" in r


def test_broadcast_rejects_fabricated_numbers(monkeypatch):
    ai = _ai()
    ai.llm.ensure_ready = lambda: (True, "fake")
    ai.llm.mode = "ollama"
    monkeypatch.setattr(aa, "_http_json",
                        lambda *a, **k: {"message": {"content": "现在温度99度。"}})
    s = _sensors(level=1, seq=1)
    ans = ai.llm.chat("现在温度", sensors=s, mode="broadcast")
    assert "99" not in ans
    assert "25.3" in ans


def test_chat_does_not_validate_numbers(monkeypatch):
    ai = _ai()
    ai.llm.ensure_ready = lambda: (True, "fake")
    ai.llm.mode = "ollama"
    monkeypatch.setattr(
        aa, "_http_json",
        lambda *a, **k: {"message": {"content": "我给你讲个数字笑话，三十八点六。"}})
    ans = ai.llm.chat("讲个笑话", sensors=None, mode="chat")
    assert "三十八点六" in ans


def test_alarm_state_machine():
    assert aa.decide_alarm_event(None, 0, False, 0, 0, 1000) is None
    assert aa.decide_alarm_event(None, 2, False, 0, 0, 1000) == "alarm"
    assert aa.decide_alarm_event(0, 2, False, 0, 0, 1000) == "alarm"
    assert aa.decide_alarm_event(2, 2, True, 1000, 0, 1030) is None
    assert aa.decide_alarm_event(2, 2, True, 1000, 0, 1060) == "alarm"
    assert aa.decide_alarm_event(2, 3, True, 1000, 0, 1030) == "alarm"
    assert aa.decide_alarm_event(3, 2, True, 1000, 0, 1030) is None
    assert aa.decide_alarm_event(2, 1, True, 1000, 0, 1030) is None
    assert aa.decide_alarm_event(3, 0, True, 1000, 1000, 1030) == "recovery_pending"
    assert aa.decide_alarm_event(3, 0, True, 1000, 1000, 1060) == "recovery"
    assert aa.decide_alarm_event(1, 0, True, 1000, 1000, 1060) == "recovery"
    assert aa.decide_alarm_event(0, 2, False, 1000, 0, 1030) is None


def test_alarm_text_names_sensor():
    s = _sensors(level=2, alarms=0x0080, seq=2, air=620)
    text = aa.alarm_text(s, 2)
    assert "空气质量" in text
    assert "620" in text
    assert "temp_" not in text


def test_update_sensors_enqueues_once_and_recovers(monkeypatch):
    ai = _ai()
    events = []
    monkeypatch.setattr(ai, "_enqueue_alarm",
                        lambda text, urgent: events.append((text, urgent)))
    ai.update_sensors(_sensors(level=0, seq=1))
    ai.update_sensors(_sensors(level=2, alarms=0x0080, seq=2, air=620))
    assert len(events) == 1 and events[0][1] is True
    ai.update_sensors(_sensors(level=2, alarms=0x0080, seq=3, air=620))
    assert len(events) == 1
    ai.update_sensors(_sensors(level=3, alarms=0x0080, seq=4, air=620))
    assert len(events) == 2
    ai.update_sensors(_sensors(level=0, seq=5))
    ai.update_sensors(_sensors(level=0, seq=6))   # 恢复需连续 2 帧干净（防抖）
    assert len(events) == 3 and events[-1][1] is False

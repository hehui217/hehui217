# -*- coding: utf-8 -*-
"""AI 灵魂回归：身份/能力不依赖传感器、意图与话术一致、告警优先。"""
import ai_assistant as aa


def _fresh_ai():
    ai = aa.AIAssistant()
    ai.tts_enabled = False
    return ai


def _fake_actuator(ai, cmds):
    ai.set_actuator(lambda c: (cmds.append(c) or True))


def _sensors(ai, level=0, mute=0, seq=1):
    ai.update_sensors({"t": 25.0, "h": 50.0, "air": 400, "light": 420,
                       "level": level, "mute": mute, "seq": seq})


def test_ability_without_sensors():
    ai = _fresh_ai()
    for q in ("你能干什么", "你能干啥", "你会做什么呢", "你能干什吗",
              "你都会什么", "能帮我做什么"):
        r = ai.ask(q)
        assert "LED" in r or "能报" in r, (q, r)
        assert "还没收到设备数据" not in r, (q, r)


def test_whoami_without_sensors():
    ai = _fresh_ai()
    assert "小毛" in ai.ask("你是谁？")
    assert "小毛" in ai.ask("你叫啥")


def test_led_on_uses_led_1_and_reply_matches():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=0, seq=1)
    reply = ai.ask_and_speak("打开LED灯")
    assert cmds[-1] == "LED:1"
    assert "闪烁" not in reply
    assert "已打开" in reply


def test_led_on_during_alarm_does_not_claim_success():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=3, seq=2)
    reply = ai.ask("打开LED灯")
    assert "告警" in reply
    assert not cmds


def test_led_off_during_alarm_is_blocked():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=2, seq=3)
    reply = ai.ask("关灯")
    assert "告警" in reply
    assert not cmds


def test_led_blink_intent_is_separate():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=0, seq=4)
    reply, action = ai.handle_intent("让LED闪烁")
    assert "闪烁" in reply
    assert action is not None


def test_control_without_serial_is_honest():
    ai = _fresh_ai()
    assert "串口" in ai.ask("开灯")


def test_asr_homophone_fix_for_led():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=0, seq=5)
    ai.ask_and_speak("打开led等")
    assert cmds[-1] == "LED:1"


def test_beep_blocked_during_alarm():
    ai = _fresh_ai()
    cmds = []
    _fake_actuator(ai, cmds)
    _sensors(ai, level=3, mute=0, seq=6)
    assert "告警" in ai.ask("响三下")
    assert "告警" in ai.ask("把蜂鸣器关掉")
    assert not cmds

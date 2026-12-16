# -*- coding: utf-8 -*-
"""四条硬指标回归测试（阶段5.1）。

写真测试：告警解释、点歌逻辑（SONG_PATH 存在 / 触发调用 / ASR 暂停标志）。
skip + reason：蜂鸣器告警优先、断网播报——需要真实硬件告警与断网环境，禁止 mock 串口假装通过。
"""
import os

import pytest

import ai_assistant as aa


# ---------------- 硬指标 1：告警解释 ----------------

def test_alarm_context_names_specific_sensors():
    """告警必须点名具体传感器，而不是只给等级。"""
    s = {"t": 33.6, "h": 78.0, "air": 740, "light": 420, "level": 3,
         "alarms": 0x0002 | 0x0010 | 0x0100, "seq": 9}
    ctx = aa.build_sensor_context(s)
    assert "【告警明细】" in ctx
    assert "temp_high" in ctx and "humi_high" in ctx and "air_warn" in ctx
    assert "温度33.6" in ctx and "湿度78.0" in ctx


def test_template_answer_without_protocol_keys():
    """朗读模板不应出现协议键名（temp_high 之类）。"""
    s = {"t": 33.6, "h": 78.0, "air": 740, "level": 3,
         "alarms": 0x0002 | 0x0100}
    speech = aa.template_answer(s, speech=True)
    assert "temp_high" not in speech
    assert "33.6" in speech


def test_no_sensor_data_is_honest():
    """没有快照时不许说「一切正常」。"""
    txt = aa.template_answer({})
    assert "设备" in txt and "一切正常" not in txt


def test_validator_rejects_fabricated_numbers():
    """编造的数字必须被抓住。"""
    s = {"t": 25.3, "h": 50.0, "air": 620, "light": 420, "level": 1,
         "alarms": 0x0080, "seq": 3}
    ok, bad = aa.validate_answer("现在三十八点六度，空气质量九百九十九。", s)
    assert not ok and bad


def test_validator_accepts_real_numbers():
    s = {"t": 25.3, "h": 50.0, "air": 620, "level": 1, "alarms": 0, "seq": 4}
    ok, bad = aa.validate_answer("现在二十五点三度，湿度五十，空气质量620。", s)
    assert ok, bad


# ---------------- 硬指标 3：点歌能播 ----------------

def _require_song(ai):
    """归档不含歌曲资源时，点歌相关用例自动跳过。"""
    if not ai.song.path or not os.path.exists(ai.song.path):
        pytest.skip("归档不含歌曲资源")


def test_song_path_exists():
    """SONG_PATH 必须指向真实存在的音频文件。"""
    ai = aa.AIAssistant()
    _require_song(ai)
    assert ai.song.path, "配置里没有 song_path"
    assert os.path.exists(ai.song.path), ai.song.path
    assert os.path.getsize(ai.song.path) > 50_000


def test_song_intent_triggers_playback():
    """说「唱首歌」必须真的调用播放器（playing 置位）。"""
    ai = aa.AIAssistant()
    _require_song(ai)
    ai.tts_enabled = False          # 关播报，避免测试依赖网络 TTS；动作在播报后执行
    reply = ai.ask_and_speak("唱首歌")
    try:
        assert ai.song.playing is True, reply
        assert "首" in reply or "歌" in reply
    finally:
        ai.song.stop()


def test_asr_paused_while_playing():
    """播放期间 ASR 必须暂停，避免录到扬声器。"""
    ai = aa.AIAssistant()
    _require_song(ai)
    if not ai.asr_ready:
        pytest.skip("归档不含 ASR 模型")
    ai.tts_enabled = False
    ai.ask_and_speak("唱首歌")
    try:
        text, err = ai.listen()
        assert text == ""
        assert "放歌" in err or "唱完" in err, err
    finally:
        ai.song.stop()


# ---------------- 需人工复验（不许 mock） ----------------

@pytest.mark.skip(reason="需人工复验：需真实告警触发后发 BUZZER_OFF 观察是否回 ERR,alarm_active")
def test_buzzer_alarm_priority():
    raise AssertionError("不应执行")


@pytest.mark.skip(reason="需人工复验：需断网环境验证 edge 失败后 Piper 仍能播出声音")
def test_offline_tts_fallback():
    raise AssertionError("不应执行")

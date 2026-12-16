# -*- coding: utf-8 -*-
"""灯光语义 / 告警闭环 / 告警文案 回归测试（用户实测问题修复）。"""
import pytest

import ai_assistant as aa


# ---------- 光照语义与固件一致（ADC>=700 = 太暗/危险） ----------

def test_light_700_is_dark_not_bright():
    facts, advice = aa.judge_sensors({"light": 780, "t": 25.3, "level": 3})
    assert "光照ADC780[太暗]" in facts
    assert any("开灯" in a for a in advice)
    assert not any("够亮" in x for x in facts)


def test_light_normal_bright():
    facts, _ = aa.judge_sensors({"light": 420})
    assert "光照ADC420[够亮]" in facts


def test_light_dim_below_200():
    facts, advice = aa.judge_sensors({"light": 120})
    assert "光照ADC120[偏暗]" in facts
    assert any("开灯" in a for a in advice)


# ---------- 补句不重复 ----------

def test_limit_sentences_pad_never_repeats():
    out = aa.limit_sentences("哈喽。", 3, 3)
    assert out.count("然后呢然后呢") <= 1
    assert out.count("早点休息") == 1


def test_limit_sentences_uses_distinct_pads():
    out = aa.limit_sentences("", 3, 3)
    sentences = [p for p in out.split("。") if p]
    assert len(sentences) == len(set(sentences))


def test_limit_sentences_no_pad_when_long_enough():
    text = "第一句话。第二句话。第三句话。"
    assert aa.limit_sentences(text, 2, 3) == text


# ---------- 告警文案：光照要说「环境光线太暗」 ----------

def test_alarm_text_light_dark_wording():
    s = {"light": 780, "level": 3, "alarms": 0x0040}
    txt = aa.alarm_text(s, 3)
    assert "环境光线太暗" in txt
    assert "光照ADC780超过阈值700" in txt
    assert "够亮" not in txt


def test_alarm_text_multi_alarm_keeps_light_wording():
    s = {"t": 33.6, "light": 800, "level": 3, "alarms": 0x0002 | 0x0040}
    txt = aa.alarm_text(s, 3)
    assert "温度33.6℃超过阈值35.0℃" in txt
    assert "环境光线太暗" in txt


# ---------- 告警文本上屏（alarm_notifier 回调） ----------

def _sensors(level=0, seq=1, light=420, t=25.3, h=50.0, air=420, alarms=0):
    return {"t": t, "h": h, "light": light, "air": air,
            "level": level, "alarms": alarms, "seq": seq}


def test_alarm_notifier_called_on_alarm_and_recovery(monkeypatch):
    ai = aa.AIAssistant()
    ai.tts_enabled = False
    got = []
    ai.alarm_notifier = lambda text, level: got.append((text, level))
    monkeypatch.setattr(ai, "_enqueue_alarm", lambda text, urgent: None)
    ai.update_sensors(_sensors(level=0, seq=1))
    ai.update_sensors(_sensors(level=3, alarms=0x0040, light=800, seq=2))
    assert len(got) == 1
    assert got[0][1] == 3 and "环境光线太暗" in got[0][0]
    ai.update_sensors(_sensors(level=0, seq=3))
    ai.update_sensors(_sensors(level=0, seq=4))   # 恢复需连续 2 帧干净（防阈值边缘抖动）
    assert got[-1] == ("环境已恢复正常。", 0)


def test_alarm_notifier_default_off(monkeypatch):
    ai = aa.AIAssistant()
    monkeypatch.setattr(ai, "_enqueue_alarm", lambda text, urgent: None)
    ai.update_sensors(_sensors(level=0, seq=1))
    ai.update_sensors(_sensors(level=2, alarms=0x0080, seq=2))  # 无回调也不抛异常


# ---------- 告警播报等待播完（wait_playback 管道） ----------

def test_speak_blocking_passes_wait_playback(monkeypatch):
    ai = aa.AIAssistant()
    ai.tts_enabled = True
    seen = {}
    monkeypatch.setattr(ai.speaker, "speak",
                        lambda text, wait_playback=False:
                        seen.update(t=text, w=wait_playback) or True)
    ai._speak_blocking("危险，光线太暗", force=True)
    assert seen["w"] is True
    ai._speak_blocking("普通回复")
    assert seen["w"] is False


# ---------- 阻塞播放 + 设备名日志（假 sounddevice/numpy，不碰真实声卡） ----------

def _fake_audio_env(monkeypatch, frames=32000):
    """返回 (played, logs)： played 记录 device/waited；注入 4 秒假 wav 环境。"""
    import sys, types, wave, tempfile, os
    path = os.path.join(tempfile.gettempdir(), "tts_test_block.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * frames)
    np_fake = types.ModuleType("numpy")
    np_fake.int16 = "int16"
    np_fake.frombuffer = lambda b, dtype: [0] * (len(b) // 2)
    played = {}
    sd_fake = types.ModuleType("sounddevice")
    sd_fake.int16 = "int16"
    sd_fake.play = lambda data, samplerate, device: played.update(dev=device)
    sd_fake.wait = lambda: played.update(waited=True)
    sd_fake.query_devices = lambda *a: {"name": "扬声器 (Realtek)"}
    monkeypatch.setitem(sys.modules, "numpy", np_fake)
    monkeypatch.setitem(sys.modules, "sounddevice", sd_fake)
    monkeypatch.setattr(aa, "pick_working_device", lambda *a, **k: 3)
    return played, path


def test_alarm_play_blocks_and_logs_device_name(monkeypatch):
    played, path = _fake_audio_env(monkeypatch)
    logs = []
    ai = aa.AIAssistant(log=logs.append)
    ai.tts_enabled = False
    ok = ai.speaker._play_with_sounddevice(path, wait_playback=True)
    assert ok and played.get("waited") is True and played.get("dev") == 3
    assert "[扬声器 (Realtek)]" in logs[-1]


def test_normal_long_reply_keeps_nonblocking(monkeypatch):
    played, path = _fake_audio_env(monkeypatch)
    ai = aa.AIAssistant(log=lambda m: None)
    ai.tts_enabled = False
    ok = ai.speaker._play_with_sounddevice(path, wait_playback=False)
    assert ok and "waited" not in played  # 4 秒长回复：不阻塞（老行为保留）


# ---------- PTT 按住说话：listen 的 ptt 参数透传 ----------

def _require_asr(ai):
    """归档不含 ASR 模型时，listen 相关用例自动跳过。"""
    if not ai.asr_ready:
        pytest.skip("归档不含 ASR 模型")


def test_listen_ptt_passthrough(monkeypatch):
    ai = aa.AIAssistant()
    _require_asr(ai)
    captured = {}

    def fake_record(wav, on_level=None, should_stop=None, ptt=False,
                    on_partial=None):
        captured["ptt"] = ptt
        captured["stop_callable"] = callable(should_stop)
        return True, 1.0, "ok"

    monkeypatch.setattr(ai.listener, "record_only", fake_record)
    monkeypatch.setattr(ai.listener, "transcribe", lambda wav: ("你好呀", "ok"))
    text, err = ai.listen(on_level=lambda p: None,
                          should_stop=lambda: False, ptt=True)
    assert text == "你好呀"
    assert captured["ptt"] is True and captured["stop_callable"] is True
    ai.listen()  # 旧调用路径：默认不启用 ptt
    assert captured["ptt"] is False


# ---------- 闲聊敷衍回复：重问一次而不是"还没准备好" ----------

def _fake_llm_seq(monkeypatch, answers):
    """把 llamacpp 的 HTTP 调用替换成按序返回的假应答。"""
    seq = {"i": 0}

    def fake_http(url, payload, timeout):
        i = min(seq["i"], len(answers) - 1)
        seq["i"] += 1
        return {"choices": [{"message": {"content": answers[i]}}]}

    monkeypatch.setattr(aa, "_http_json", fake_http)


def test_degenerate_chat_answer_retries_once(monkeypatch):
    ai = aa.AIAssistant()
    _fake_llm_seq(monkeypatch, ["嗯？", "我挺喜欢你的，像家人一样。"])
    ai.llm.ready = True
    ai.llm.port = 18089
    ans = ai.llm.chat("你爱我吗", mode="chat")
    assert "还没准备好" not in ans and "喜欢" in ans
    # 重问不污染历史：用户这句只记一次
    assert sum(1 for h in ai.llm.history
               if h["content"] == "你爱我吗") == 1


def test_degenerate_twice_falls_back_honestly(monkeypatch):
    ai = aa.AIAssistant()
    _fake_llm_seq(monkeypatch, ["嗯？", "嗯？"])
    ai.llm.ready = True
    ai.llm.port = 18089
    ans = ai.llm.chat("你爱我吗", mode="chat")
    assert "还没准备好" not in ans
    assert "再问我一次" in ans


def test_chat_fallback_wording_changed():
    ai = aa.AIAssistant()
    assert "还没准备好" not in ai.llm._chat_fallback()


# ---------- SenseVoice 引擎与流式部分识别 ----------

def test_sv_tags_stripped():
    assert aa._strip_sv_tags("<|zh|><|NEUTRAL|><|ITN|>你爱我吗。") == "你爱我吗。"
    assert aa._strip_sv_tags("") == ""


def test_transcribe_samples_noop_when_unavailable(monkeypatch):
    ai = aa.AIAssistant()
    ai.listener.cfg["engine"] = "sensevoice"
    ai.listener.cfg["sv_model"] = "__nope__/m.onnx"
    ai.listener.cfg["sv_tokens"] = "__nope__/t.txt"
    assert ai.listener._sv_ready_files() is False
    # 文件缺失 → 不加载模型直接返回空（引擎切 whisper 同样跳过）
    assert ai.listener.transcribe_samples([0, 0, 0]) == ""
    ai.listener.cfg["engine"] = "whisper"
    assert ai.listener.transcribe_samples([0, 0, 0]) == ""


def test_listen_partial_callback_wiring(monkeypatch):
    ai = aa.AIAssistant()
    _require_asr(ai)
    got = {}
    captured = {}

    def fake_record(wav, on_level=None, should_stop=None, ptt=False,
                    on_partial=None):
        captured["partial"] = on_partial
        return True, 2.0, "ok"

    monkeypatch.setattr(ai.listener, "record_only", fake_record)
    monkeypatch.setattr(ai.listener, "transcribe_samples",
                        lambda samples: "你好世界")
    monkeypatch.setattr(ai.listener, "transcribe",
                        lambda wav: ("你好世界", "ok"))
    text, err = ai.listen(ptt=True, should_stop=lambda: False,
                          on_partial=lambda t: got.setdefault("p", t))
    assert text == "你好世界" and err == "ok"
    captured["partial"]([0])  # 模拟录音循环触发的部分识别
    assert got["p"] == "你好世界"


def test_transcribe_uses_sensevoice_when_files_ready(monkeypatch):
    import sys, types, wave, tempfile, os
    ai = aa.AIAssistant()
    ai.listener.cfg["engine"] = "sensevoice"
    monkeypatch.setattr(ai.listener, "_sv_ready_files", lambda: True)
    monkeypatch.setattr(ai.listener, "_sv_decode",
                        lambda s: "测试识别成功")  # 契约：_sv_decode 返回已剥标签文本

    class _FakeArr(list):
        def astype(self, t):
            return self

        def __truediv__(self, x):
            return self

    np_fake = types.ModuleType("numpy")
    np_fake.int16 = "int16"
    np_fake.float32 = "float32"
    np_fake.frombuffer = lambda b, dtype: _FakeArr([0] * (len(b) // 2))
    monkeypatch.setitem(sys.modules, "numpy", np_fake)

    path = os.path.join(tempfile.gettempdir(), "sv_route.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 1600)
    text, err = ai.listener.transcribe(path)
    assert text == "测试识别成功" and err == "ok"

# -*- coding: utf-8 -*-
"""test_comfort：舒适度规则引擎 + 环境知识库 + service 接入。"""
import sys
from types import SimpleNamespace

from app.ai.comfort import (judge_comfort, EnvKB, entry_numbers,  # noqa: E402
                            build_context)
from app.ai.service import AIService, clean_answer  # noqa: E402
from app.ai.verifier import Verifier  # noqa: E402

V = Verifier(band=1.0)


# ---------- 规则分档 ----------
def test_temp_bands():
    def word(t):
        return next(i["word"] for i in judge_comfort({"t": t})["items"]
                    if i["key"] == "temp")
    assert word(10) == "偏冷" and word(18) == "舒适"
    assert word(26) == "舒适" and word(28) == "偏热"
    assert word(30) == "偏热" and word(32) == "很热"


def test_humi_bands():
    def item(h):
        return next(i for i in judge_comfort({"h": h})["items"]
                    if i["key"] == "humi")
    assert item(25)["word"] == "干燥" and item(35)["word"] == "偏干"
    assert item(40)["word"] == "舒适" and item(60)["word"] == "舒适"
    assert item(65)["word"] == "偏潮" and item(75)["word"] == "潮湿"


def test_air_bands():
    def word(a):
        return next(i["word"] for i in judge_comfort({"air": a})["items"]
                    if i["key"] == "air")
    assert word(300) == "很好" and word(500) == "一般"
    assert word(800) == "偏差" and word(950) == "很差"


def test_light_bands():
    def word(v):
        return next(i["word"] for i in judge_comfort({"light": v})["items"]
                    if i["key"] == "light")
    assert word(800) == "太暗" and word(200) == "够亮" and word(100) == "偏暗"


def test_combo_flags():
    c = judge_comfort({"t": 28, "h": 65, "air": 600})
    assert "combo_muggy" in c["flags"]
    assert "combo_mold" not in c["flags"]
    assert "combo_mold" in judge_comfort(
        {"h": 75, "air": 850})["flags"]
    assert "combo_dampcold" in judge_comfort(
        {"t": 15, "h": 75})["flags"]


def test_empty_snapshot_not_ok():
    c = judge_comfort({})
    assert c["ok"] is False and c["items"] == []


# ---------- 知识库 ----------
def test_kb_loads_enough_entries():
    kb = EnvKB()
    assert len(kb.entries) >= 40
    assert {e.get("id") for e in kb.entries[:3]} <= {
        "env_001", "env_002", "env_003"}


def test_kb_flags_filter():
    kb = EnvKB()
    got = kb.retrieve(["light_dark"], "", top_k=5)
    assert got
    for e in got:
        tags = set(e.get("tags") or [])
        assert "general" in tags or "light_dark" in tags


def test_kb_bm25_prefers_topic():
    kb = EnvKB()
    got = kb.retrieve(["temp_hot"], "空调 除湿", top_k=3)
    assert any("temp_hot" in (e.get("tags") or []) or
               "combo_muggy" in (e.get("tags") or []) for e in got)


def test_entry_numbers():
    assert entry_numbers([{"title": "范围", "text": "湿度40%到60%"}])\
        == [40.0, 60.0]


def test_build_context_block_and_allowed():
    kb = EnvKB()
    ctx = build_context({"t": 32, "h": 75, "air": 950, "light": 800},
                        "现在环境怎么样", kb)
    assert "【舒适度结论】" in ctx["block"]
    assert "【规则建议】" in ctx["block"]
    assert "【环境知识库" in ctx["block"]
    assert 32.0 in ctx["allowed"] and 950.0 in ctx["allowed"]
    assert ctx["verdict"]["ok"] is True


# ---------- Verifier 白名单 ----------
def test_verifier_allow_whitelist():
    snap = {"t": 28.0, "h": 65.0, "air": 600, "light": 300}
    ok, _fixed, bad = V.check("现在28度，空调建议26度。", snap, allow=[26.0])
    assert ok and bad == []
    ok2, _f2, bad2 = V.check("现在28度，空调建议26度。", snap)
    assert not ok2 and 26.0 in bad2


def test_comfort_degenerate_needs_fact_word():
    assert V.is_degenerate("建议开窗通风。", mode="comfort") is True
    assert V.is_degenerate("现在有点偏热，建议通风。", mode="comfort") is False
    assert V.is_degenerate("现在偏热，温度28度。", mode="broadcast") is False


def test_clean_answer_strips_citation():
    a = clean_answer("小毛：现在28度，偏热。〔依据：env_054〕")
    assert "依据" not in a and "env_" not in a
    assert "28度" in a


# ---------- Worker ----------
def test_comfort_worker_zero_history():
    from app.ai.workers import ComfortWorker
    w = ComfortWorker({"comfort": "P"}, lambda s, focus=None: "BLOCK")
    assert w.history_slice([{"role": "user", "content": "旧"}]) == []
    msg = w.user_message("热吗", {"sensors": {"seq": 5},
                                  "comfort_block": "【舒适度结论】偏热"})
    assert "BLOCK" in msg and "【舒适度结论】" in msg


def test_judge_sensors_alignment():
    import ai_assistant as aa
    facts, _ = aa.judge_sensors({"h": 39, "air": 499})
    assert "湿度39.0%[偏干]" in facts
    assert "空气质量ADC499[很好]" in facts
    facts, _ = aa.judge_sensors({"h": 60, "air": 700})
    assert "湿度60.0%[舒适]" in facts
    assert "空气质量ADC700[偏差]" in facts
    facts, _ = aa.judge_sensors({"h": 61, "air": 950})
    assert "湿度61.0%[偏潮]" in facts
    assert "空气质量ADC950[很差]" in facts


# ---------- AIService 接入 ----------
class _FakeLLM:
    def __init__(self, reply, stream_reply=None):
        self.reply = reply
        self.stream_reply = stream_reply or reply
        self.calls = []

    def complete(self, messages, max_tokens=140, temperature=0.3):
        self.calls.append(("complete", messages, max_tokens))
        return self.reply

    def stream(self, messages, max_tokens=140, temperature=0.3,
               stop_event=None):
        self.calls.append(("stream", messages, max_tokens))
        yield self.stream_reply


class _FakeEngine:
    def __init__(self, sensors):
        self.sensors = sensors
        self.logs = []
        self.chat_logs = []
        self.llm = SimpleNamespace(
            _sensor_block=lambda s, focus=None: "【实时传感器】温度28.0℃",
            history=[])

    def log(self, m):
        self.logs.append(m)

    def _chat_log(self, q, a, mode=None):
        self.chat_logs.append((q, a, mode))

    def snapshot_age_ms(self):
        return 100

    def trend_text(self):
        return ""

    def _detect_mode(self):
        return "normal"

    def template_answer(self, sensors, speech=False):
        return "温度28度，湿度65，偏热。"

    def _chat_fallback(self):
        return "换个说法呗。"


def _service(reply, stream_reply=None):
    eng = _FakeEngine({"t": 28.0, "h": 65.0, "air": 600,
                       "light": 300, "seq": 7})
    svc = AIService(eng, fan_ready=True)
    svc.llm = _FakeLLM(reply, stream_reply)
    return eng, svc


def test_service_broadcast_uses_comfort_context():
    eng, svc = _service("现在28度有点偏热，建议开窗通风。")
    ans = svc.ask("屋里现在怎么样")
    assert "偏热" in ans
    kind, msgs, max_tokens = svc.llm.calls[0]
    assert kind == "complete" and max_tokens == 160
    assert "舒适度建议" in msgs[0]["content"]
    assert "【舒适度结论】" in msgs[1]["content"]
    assert "【环境知识库" in msgs[1]["content"]
    assert svc.prompts.get("comfort")


def test_service_broadcast_strips_citation():
    _eng, svc = _service("小毛：现在28度，有点偏热。〔依据：env_013〕")
    ans = svc.ask("现在房间环境怎么样")
    assert "依据" not in ans and "env_" not in ans and "偏热" in ans


def test_service_stream_passes_allow(monkeypatch):
    _eng, svc = _service("", "现在28度，有点偏热，空调建议26度。")
    monkeypatch.setattr(svc, "_comfort_ctx", lambda text: {
        "block": "【舒适度结论】温度28.0℃[偏热]",
        "allowed": [26.0],
        "verdict": {"ok": True}})
    got = []
    ans = svc.ask_stream("屋里现在怎么样", on_sentence=got.append)
    assert "26" in ans and any("26" in s for s in got)
    kind, _msgs, max_tokens = svc.llm.calls[0]
    assert kind == "stream" and max_tokens == 160


def test_service_no_sensors_still_guarded():
    eng, svc = _service("不该被调用")
    eng.sensors = {}
    ans = svc.ask("屋里现在怎么样")
    assert "没收到设备数据" in ans
    assert svc.llm.calls == []

# -*- coding: utf-8 -*-
"""test_wakeword：唤醒引擎与控制器状态机单测。

不加载真实模型、不开麦克风：KWS 与调度器全部注入假对象；
真实模型/真人录音阈值标定见 M0 记录，B2 集成另测。
"""
import sys

import numpy as np

from app.ai import wakeword as ww  # noqa: E402


class FakeStream:
    """模拟 OnlineStream：记录收到的波形，待解码标记一次有效。"""

    def __init__(self):
        self.pending = False
        self.waveforms = []

    def accept_waveform(self, sample_rate, samples):
        self.waveforms.append((sample_rate, np.asarray(samples)))
        self.pending = True


class FakeKws:
    """按队列依次返回关键词检测结果。"""

    def __init__(self, results=None):
        self.results = list(results or [])
        self.stream = None
        self.reset_count = 0
        self.load_kwargs = {}

    def create_stream(self):
        self.stream = FakeStream()
        return self.stream

    def is_ready(self, stream):
        return stream.pending

    def decode_stream(self, stream):
        stream.pending = False

    def get_result(self, stream):
        return self.results.pop(0) if self.results else ""

    def reset_stream(self, stream):
        self.reset_count += 1


def _make_model(tmp_path, keywords=True):
    for name in ww.MODEL_FILES:
        (tmp_path / name).write_bytes(b"x")
    if keywords:
        (tmp_path / "keywords.txt").write_text(
            "x iǎo m áo x iǎo m áo @小毛小毛\n", encoding="utf-8")
    return str(tmp_path)


def _make_engine(tmp_path, results=None, now=None, keywords=True):
    kws = FakeKws(results)

    def factory(**kwargs):
        kws.load_kwargs = kwargs
        return kws

    eng = ww.WakeWordEngine(_make_model(tmp_path, keywords),
                            kws_factory=factory,
                            time_func=now or (lambda: 0.0))
    return eng, kws


# ---------- 引擎：能力探测 / 加载 ----------
def test_available_ok(tmp_path):
    eng, _kws = _make_engine(tmp_path)
    assert eng.available() == (True, "ok")


def test_available_missing_dir(tmp_path):
    eng = ww.WakeWordEngine(str(tmp_path / "nope"),
                            kws_factory=lambda **kw: FakeKws())
    ok, msg = eng.available()
    assert not ok and "目录" in msg


def test_available_missing_model_file(tmp_path):
    for name in ("decoder.onnx", "joiner.onnx", "tokens.txt"):
        (tmp_path / name).write_bytes(b"x")
    eng = ww.WakeWordEngine(str(tmp_path), kws_factory=lambda **kw: FakeKws())
    ok, msg = eng.available()
    assert not ok and "encoder.onnx" in msg


def test_available_missing_keywords(tmp_path):
    eng = ww.WakeWordEngine(_make_model(tmp_path, keywords=False),
                            kws_factory=lambda **kw: FakeKws())
    ok, msg = eng.available()
    assert not ok and "唤醒词文件" in msg


def test_load_idempotent(tmp_path):
    eng, kws = _make_engine(tmp_path)
    assert eng.load() == (True, "ok")
    assert eng.is_loaded and kws.stream is not None
    stream = kws.stream
    assert eng.load() == (True, "已加载")
    assert kws.stream is stream  # 幂等，未重建
    assert kws.load_kwargs["keywords_threshold"] == 0.25


def test_load_failure_clears(tmp_path):
    def bad(**kwargs):
        raise RuntimeError("boom")

    eng = ww.WakeWordEngine(_make_model(tmp_path), kws_factory=bad)
    ok, msg = eng.load()
    assert not ok and "boom" in msg
    assert not eng.is_loaded


# ---------- 引擎：feed 检测 / 冷却 / 采样率 ----------
def test_feed_detects_int16(tmp_path):
    eng, kws = _make_engine(tmp_path, results=["小毛小毛"])
    assert eng.load()[0]
    seen = []
    eng.on_detect = seen.append
    hits = eng.feed(np.zeros(1600, dtype=np.int16))
    assert hits == ["小毛小毛"] and seen == ["小毛小毛"]
    sr, arr = kws.stream.waveforms[0]
    assert sr == 16000 and arr.dtype == np.float32


def test_feed_flattens_2d_mic_block(tmp_path):
    """sounddevice 回调是 (frames,1) 二维块，必须展平成 1-D 再喂引擎。"""
    eng, kws = _make_engine(tmp_path, results=["小毛小毛"])
    assert eng.load()[0]
    block = np.zeros((1600, 1), dtype=np.int16)
    assert eng.feed(block) == ["小毛小毛"]
    _sr, arr = kws.stream.waveforms[0]
    assert arr.ndim == 1 and arr.shape == (1600,)


def test_feed_honors_cooldown(tmp_path):
    clock = [100.0]
    eng, _kws = _make_engine(tmp_path, results=["小毛小毛"] * 3,
                             now=lambda: clock[0])
    assert eng.load()[0]
    pcm = np.zeros(1600, dtype=np.int16)
    assert eng.feed(pcm) == ["小毛小毛"]
    clock[0] += 0.5
    assert eng.feed(pcm) == []
    clock[0] += 2.0
    assert eng.feed(pcm) == ["小毛小毛"]


def test_feed_rejects_other_rate(tmp_path):
    eng, kws = _make_engine(tmp_path, results=["小毛小毛"])
    assert eng.load()[0]
    assert eng.feed(np.zeros(800, dtype=np.int16), sample_rate=8000) == []
    assert kws.stream.waveforms == []


def test_feed_empty_when_load_fails(tmp_path):
    eng = ww.WakeWordEngine(str(tmp_path / "missing"),
                            kws_factory=lambda **kw: FakeKws())
    assert eng.feed(np.zeros(160, dtype=np.int16)) == []
    assert not eng.is_loaded


# ---------- 配置辅助 ----------
def test_load_wakeword_config_defaults():
    p = ww.load_wakeword_config(None)
    assert p["model_dir"] == "" and p["keywords_file"] is None
    assert p["threshold"] == 0.25 and p["score"] == 1.0
    assert p["num_threads"] == 2 and p["cooldown_s"] == 2.0
    assert p["block_ms"] == 100 and "log" not in p


def test_load_wakeword_config_overrides():
    logs = []
    p = ww.load_wakeword_config({"wakeword": {
        "model_dir": "M", "keywords_file": "K", "threshold": "0.4",
        "score": "2", "num_threads": "1", "cooldown_s": "3",
        "block_ms": "50"}}, log=logs.append)
    assert (p["model_dir"], p["keywords_file"]) == ("M", "K")
    assert p["threshold"] == 0.4 and p["score"] == 2.0
    assert p["num_threads"] == 1 and p["block_ms"] == 50
    assert p["log"] == logs.append


# ---------- 控制器：状态机 ----------
class FakeEngine:
    def __init__(self, start_ok=True):
        self.start_ok = start_ok
        self.calls = []

    def start_mic(self, device=None):
        self.calls.append("start")
        return (True, "ok") if self.start_ok else (False, "no-mic")

    def pause_mic(self):
        self.calls.append("pause")

    def resume_mic(self, device=None):
        self.calls.append("resume")
        return (True, "ok") if self.start_ok else (False, "no-mic")

    def stop(self):
        self.calls.append("stop")


class FakeScheduler:
    """手动推进的定时器：pending() 未取消任务，run_next() 执行最早一个。"""

    def __init__(self):
        self.jobs = []

    def __call__(self, seconds, fn):
        job = {"seconds": seconds, "fn": fn, "canceled": False}
        self.jobs.append(job)

        def cancel():
            job["canceled"] = True

        return cancel

    def pending(self):
        return [j for j in self.jobs if not j["canceled"]]

    def run_next(self):
        job = self.pending()[0]
        job["canceled"] = True
        job["fn"]()


def _controller(start_ok=True):
    eng = FakeEngine(start_ok)
    sched = FakeScheduler()
    states, wakes = [], []
    ctl = ww.WakeWordController(eng, on_wake=wakes.append,
                                on_state=states.append,
                                cooldown_s=2.0, wake_timeout_s=5.0,
                                schedule=sched)
    return ctl, eng, sched, states, wakes


def test_controller_start_and_stop():
    ctl, eng, sched, states, wakes = _controller()
    assert ctl.start() == (True, "ok")
    assert ctl.state == ctl.ARMED and eng.calls == ["start"]
    ctl.stop()
    assert ctl.state == ctl.OFF and eng.calls[-1] == "stop"


def test_controller_start_failure_stays_off():
    ctl, eng, sched, states, wakes = _controller(start_ok=False)
    ok, msg = ctl.start()
    assert not ok and "no-mic" in msg and ctl.state == ctl.OFF


def test_state_callback_only_on_change():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.start()  # 已运行，状态不变不得重复回调
    assert states == [ctl.ARMED]


def test_detection_wakes_then_timeout_rearms():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    assert ctl.handle_detection("小毛小毛") is True
    assert ctl.state == ctl.WAKED and wakes == ["小毛小毛"]
    assert eng.calls[-1] == "pause"
    pend = sched.pending()
    assert len(pend) == 1 and pend[0]["seconds"] == 5.0
    sched.run_next()
    assert ctl.state == ctl.ARMED and eng.calls[-1] == "resume"
    assert states == [ctl.ARMED, ctl.WAKED, ctl.ARMED]


def test_detection_ignored_outside_armed():
    ctl, eng, sched, states, wakes = _controller()
    assert ctl.handle_detection("小毛小毛") is False
    ctl.start()
    assert ctl.handle_detection("小毛小毛") is True
    assert ctl.handle_detection("小毛小毛") is False
    assert wakes == ["小毛小毛"]


def test_listen_started_cancels_wake_timeout():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.handle_detection("小毛小毛")
    ctl.listen_started("button")
    assert ctl.state == ctl.LISTENING
    assert sched.pending() == []
    ctl._on_wake_timeout()  # 迟到的超时必须无效
    assert ctl.state == ctl.LISTENING and "resume" not in eng.calls


def test_listen_ok_thinking_then_cooldown_rearm():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.listen_started("wake")
    ctl.listen_finished(True)
    assert ctl.state == ctl.THINKING
    ctl.busy_end()
    assert ctl.state == ctl.COOLDOWN
    pend = sched.pending()
    assert len(pend) == 1 and pend[0]["seconds"] == 2.0
    sched.run_next()
    assert ctl.state == ctl.ARMED


def test_listen_failed_goes_cooldown():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.listen_started("wake")
    ctl.listen_finished(False)
    assert ctl.state == ctl.COOLDOWN
    sched.run_next()
    assert ctl.state == ctl.ARMED


def test_busy_speaking_blocks_detection():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.busy_start()
    assert ctl.state == ctl.SPEAKING
    assert ctl.handle_detection("小毛小毛") is False
    assert wakes == []
    ctl.busy_end()
    assert ctl.state == ctl.COOLDOWN
    sched.run_next()
    assert ctl.state == ctl.ARMED


def test_cooldown_resume_failure_turns_off():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    eng.start_ok = False
    ctl.busy_start()
    ctl.busy_end()
    sched.run_next()
    assert ctl.state == ctl.OFF


def test_stop_cancels_timers():
    ctl, eng, sched, states, wakes = _controller()
    ctl.start()
    ctl.busy_start()
    ctl.busy_end()
    assert sched.pending()
    ctl.stop()
    assert ctl.state == ctl.OFF and sched.pending() == []

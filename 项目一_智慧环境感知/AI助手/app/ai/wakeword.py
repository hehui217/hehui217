# -*- coding: utf-8 -*-
"""语音唤醒：sherpa-onnx 流式关键词检测 + 单麦克风所有权状态机。

设计约束（AGENTS.md）：
- 任一时刻只有一个音频流：唤醒引擎只在待机时持有麦克风；
- 麦克风按钮优先级最高：录音/播报/放歌期间引擎必须暂停；
- 命中后先关流再交 listen()，命中与录音绝不并存。

本模块不依赖 GUI；供 AIAssistant / 大屏注入回调后使用。
"""

import os
import queue
import threading
import time

MODEL_FILES = ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")


class WakeWordEngine:
    """sherpa-onnx 关键词检测引擎（模型常驻内存，麦克风流可开合）。"""

    def __init__(self, model_dir, keywords_file=None, sample_rate=16000,
                 threshold=0.25, score=1.0, num_threads=2, cooldown_s=2.0,
                 block_ms=100, on_detect=None, log=None, kws_factory=None,
                 time_func=None):
        self.model_dir = model_dir
        self.keywords_file = keywords_file or os.path.join(model_dir, "keywords.txt")
        self.sample_rate = int(sample_rate)
        self.threshold = float(threshold)
        self.score = float(score)
        self.num_threads = int(num_threads)
        self.cooldown_s = float(cooldown_s)
        self.block_ms = max(20, int(block_ms))
        self.on_detect = on_detect
        self._log = log or (lambda _m: None)
        self._kws_factory = kws_factory
        self._time = time_func or time.monotonic

        self._lock = threading.RLock()
        self._kws = None
        self._stream = None
        self._last_hit = -1e9
        self._mic_thread = None
        self._mic_stop = threading.Event()
        self._audio_q = queue.Queue(maxsize=60)
        self.device = None

    # ---------- 能力探测与加载 ----------
    def available(self):
        """只做静态检查，不触发模型加载。"""
        if not self.model_dir or not os.path.isdir(self.model_dir):
            return False, f"唤醒模型目录不存在：{self.model_dir}"
        for name in MODEL_FILES:
            if not os.path.isfile(os.path.join(self.model_dir, name)):
                return False, f"唤醒模型文件缺失：{name}"
        if not os.path.isfile(self.keywords_file):
            return False, f"唤醒词文件缺失：{self.keywords_file}"
        if self._kws_factory is None:
            try:
                import sherpa_onnx  # noqa: F401
            except Exception as e:
                return False, f"sherpa-onnx 不可用：{e}"
        return True, "ok"

    def load(self):
        """加载模型（幂等）。返回 (ok, msg)。"""
        with self._lock:
            if self._kws is not None:
                return True, "已加载"
            ok, msg = self.available()
            if not ok:
                return False, msg
            try:
                if self._kws_factory is not None:
                    self._kws = self._kws_factory(
                        tokens=os.path.join(self.model_dir, "tokens.txt"),
                        encoder=os.path.join(self.model_dir, "encoder.onnx"),
                        decoder=os.path.join(self.model_dir, "decoder.onnx"),
                        joiner=os.path.join(self.model_dir, "joiner.onnx"),
                        keywords_file=self.keywords_file,
                        num_threads=self.num_threads,
                        keywords_score=self.score,
                        keywords_threshold=self.threshold,
                        provider="cpu",
                    )
                else:
                    import sherpa_onnx
                    self._kws = sherpa_onnx.KeywordSpotter(
                        tokens=os.path.join(self.model_dir, "tokens.txt"),
                        encoder=os.path.join(self.model_dir, "encoder.onnx"),
                        decoder=os.path.join(self.model_dir, "decoder.onnx"),
                        joiner=os.path.join(self.model_dir, "joiner.onnx"),
                        keywords_file=self.keywords_file,
                        num_threads=self.num_threads,
                        keywords_score=self.score,
                        keywords_threshold=self.threshold,
                        provider="cpu",
                    )
                self._stream = self._kws.create_stream()
                return True, "ok"
            except Exception as e:
                self._kws = None
                self._stream = None
                return False, f"唤醒引擎加载失败：{e}"

    @property
    def is_loaded(self):
        return self._kws is not None

    @property
    def is_mic_running(self):
        t = self._mic_thread
        return bool(t is not None and t.is_alive())

    # ---------- 音频输入 ----------
    def feed(self, samples, sample_rate=None):
        """喂一段单声道音频（int16 或 float32），返回本次命中列表。

        供麦克风线程与离线测试共用；非 16k 采样率直接拒绝（由调用方重采样）。
        """
        if sample_rate is not None and int(sample_rate) != self.sample_rate:
            return []
        with self._lock:
            if self._kws is None or self._stream is None:
                return []
            if not self.load()[0]:
                return []
            try:
                import numpy as np
                arr = np.asarray(samples)
                if arr.dtype == np.int16:
                    arr = arr.astype(np.float32) / 32768.0
                else:
                    arr = arr.astype(np.float32, copy=False)
                # sounddevice 回调给的是 (frames, 1) 二维块；sherpa 只收 1-D
                arr = np.ascontiguousarray(arr.reshape(-1))
                self._stream.accept_waveform(self.sample_rate, arr)
                hits = []
                while self._kws.is_ready(self._stream):
                    self._kws.decode_stream(self._stream)
                    result = self._kws.get_result(self._stream)
                    if not result:
                        continue
                    self._kws.reset_stream(self._stream)
                    now = self._time()
                    if now - self._last_hit < self.cooldown_s:
                        break
                    self._last_hit = now
                    hits.append(result)
                    if self.on_detect:
                        try:
                            self.on_detect(result)
                        except Exception as e:
                            self._log(f"唤醒回调异常：{e}")
                    break
                return hits
            except Exception as e:
                self._log(f"唤醒解码异常：{e}")
                return []

    # ---------- 麦克风线程 ----------
    def start_mic(self, device=None):
        """打开麦克风开始监听。返回 (ok, msg)。"""
        with self._lock:
            if self.is_mic_running:
                return True, "运行中"
            ok, msg = self.load()
            if not ok:
                return False, msg
            try:
                import sounddevice  # noqa: F401
            except Exception as e:
                return False, f"录音依赖不可用：{e}"
            self._mic_stop.clear()
            self._drain_queue()
            self.device = device
            self._mic_thread = threading.Thread(
                target=self._mic_loop, args=(device,), daemon=True, name="wakeword-mic")
            self._mic_thread.start()
            return True, "ok"

    def _mic_loop(self, device):
        try:
            import numpy as np
            import sounddevice as sd
            block = max(1, int(self.sample_rate * self.block_ms / 1000))

            def callback(indata, frames, time_info, status):
                try:
                    self._audio_q.put_nowait(indata.copy())
                except queue.Full:
                    pass

            with sd.InputStream(samplerate=self.sample_rate, channels=1,
                                dtype="int16", device=device,
                                blocksize=block, callback=callback):
                while not self._mic_stop.is_set():
                    try:
                        chunk = self._audio_q.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    self.feed(chunk)  # int16 → 引擎内部转 float32
        except Exception as e:
            self._log(f"唤醒麦克风异常：{e}")

    def _drain_queue(self):
        while True:
            try:
                self._audio_q.get_nowait()
            except queue.Empty:
                return

    def pause_mic(self):
        """关流释放麦克风（模型保留）。幂等。"""
        with self._lock:
            self._mic_stop.set()
            t = self._mic_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)
        with self._lock:
            self._mic_thread = None
            self._drain_queue()
            if self._kws is not None:
                try:
                    self._kws.reset_stream(self._stream)
                except Exception:
                    pass

    def resume_mic(self, device=None):
        return self.start_mic(device=self.device if device is None else device)

    def stop(self):
        """关流并卸载模型。"""
        self.pause_mic()
        with self._lock:
            self._kws = None
            self._stream = None


class WakeWordController:
    """状态机：OFF/ARMED/WAKED/LISTENING/THINKING/SPEAKING/COOLDOWN。

    - 检测到唤醒词：暂停麦克风 → WAKED → 等待录音开始，5 秒无声自动回待机；
    - 按钮/录音/播报：调用方显式通知，按下即抢占、结束走 2 秒冷却再恢复；
    - 播报与放歌期间不允许命中（engine 已暂停，双保险）。
    """

    OFF = "OFF"
    ARMED = "ARMED"
    WAKED = "WAKED"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    COOLDOWN = "COOLDOWN"

    def __init__(self, engine, on_wake=None, on_state=None,
                 cooldown_s=2.0, wake_timeout_s=5.0, schedule=None, log=None):
        self.engine = engine
        self.on_wake = on_wake
        self.on_state = on_state
        self.cooldown_s = float(cooldown_s)
        self.wake_timeout_s = float(wake_timeout_s)
        self._schedule = schedule or self._default_schedule
        self._log = log or (lambda _m: None)
        self._lock = threading.RLock()
        self._state = self.OFF
        self._timers = {}

    @staticmethod
    def _default_schedule(seconds, fn):
        timer = threading.Timer(seconds, fn)
        timer.daemon = True
        timer.start()
        return timer.cancel

    @property
    def state(self):
        return self._state

    def _set_state(self, state):
        changed = state != self._state
        self._state = state
        if changed and self.on_state:
            try:
                self.on_state(state)
            except Exception as e:
                self._log(f"状态回调异常：{e}")

    def _set_timer(self, key, seconds, fn):
        self._cancel(key)
        self._timers[key] = self._schedule(seconds, fn)

    def _cancel(self, key):
        fn = self._timers.pop(key, None)
        if fn:
            try:
                fn()
            except Exception:
                pass

    def _cancel_all(self):
        for key in list(self._timers):
            self._cancel(key)

    # ---------- 开关 ----------
    def start(self, device=None):
        with self._lock:
            ok, msg = self.engine.start_mic(device)
            self._set_state(self.ARMED if ok else self.OFF)
            return ok, msg

    def stop(self):
        with self._lock:
            self._cancel_all()
            self.engine.stop()
            self._set_state(self.OFF)

    # ---------- 唤醒事件 ----------
    def handle_detection(self, text):
        with self._lock:
            if self._state != self.ARMED:
                return False
            self.engine.pause_mic()
            self._set_state(self.WAKED)
            self._set_timer("wake", self.wake_timeout_s, self._on_wake_timeout)
        if self.on_wake:
            try:
                self.on_wake(text)
            except Exception as e:
                self._log(f"唤醒回调异常：{e}")
        return True

    def _on_wake_timeout(self):
        with self._lock:
            if self._state != self.WAKED:
                return
            self._resume_armed()

    def _resume_armed(self):
        ok, msg = self.engine.resume_mic()
        if ok:
            self._set_state(self.ARMED)
        else:
            self._log(f"唤醒恢复失败：{msg}")
            self._set_state(self.OFF)

    # ---------- 录音/播报生命周期 ----------
    def listen_started(self, source="wake"):
        """唤醒或按钮开始录音：取消待唤醒超时并保持麦克风关闭。"""
        with self._lock:
            self._cancel("wake")
            self._cancel("resume")
            self.engine.pause_mic()
            self._set_state(self.LISTENING)

    def listen_finished(self, ok=True):
        with self._lock:
            if self._state != self.LISTENING:
                return
            if ok:
                self._set_state(self.THINKING)
            else:
                self._cooldown()

    def busy_start(self):
        """播报/放歌/流水线开始：暂停唤醒，禁止自触发。"""
        with self._lock:
            self._cancel("resume")
            self._cancel("wake")
            self.engine.pause_mic()
            if self._state in (self.ARMED, self.WAKED, self.COOLDOWN):
                self._set_state(self.SPEAKING)

    def busy_end(self):
        """播报/流水线结束：冷却后恢复监听。"""
        with self._lock:
            if self._state in (self.SPEAKING, self.THINKING):
                self._cooldown()

    def _cooldown(self):
        self._set_state(self.COOLDOWN)
        self._set_timer("resume", self.cooldown_s, self._on_cooldown_end)

    def _on_cooldown_end(self):
        with self._lock:
            if self._state != self.COOLDOWN:
                return
            self._resume_armed()


def load_wakeword_config(cfg, log=None):
    """从 config["wakeword"] 构建 engine/controller 的常用参数。"""
    w = (cfg or {}).get("wakeword", {}) or {}
    params = {
        "model_dir": w.get("model_dir", ""),
        "keywords_file": w.get("keywords_file") or None,
        "threshold": float(w.get("threshold", 0.25)),
        "score": float(w.get("score", 1.0)),
        "num_threads": int(w.get("num_threads", 2)),
        "cooldown_s": float(w.get("cooldown_s", 2.0)),
        "block_ms": int(w.get("block_ms", 100)),
    }
    if log is not None:
        params["log"] = log
    return params

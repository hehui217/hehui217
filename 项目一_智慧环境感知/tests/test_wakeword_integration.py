# -*- coding: utf-8 -*-
"""test_wakeword_integration：AIAssistant 与唤醒状态机的接线回归。

全部注入假对象：不加载 KWS 模型、不开麦克风、不播真实声音。
"""
import sys
import time

import ai_assistant as aa  # noqa: E402


class FakeCtl:
    state = "ARMED"

    def __init__(self):
        self.calls = []

    def listen_started(self, source="wake"):
        self.calls.append(("listen_started", source))

    def listen_finished(self, ok):
        self.calls.append(("listen_finished", ok))

    def busy_start(self):
        self.calls.append(("busy_start", None))

    def busy_end(self):
        self.calls.append(("busy_end", None))

    def stop(self):
        self.calls.append(("stop", None))


class FakeListener:
    def __init__(self, text="你好", err="ok"):
        self.text = text
        self.err = err
        self.rec_kw = None

    def available(self):
        return True, "ok"

    def _engine(self):
        return "whisper"

    def record_only(self, wav, **kw):
        self.rec_kw = kw
        return True, 1.0, "ok"

    def transcribe(self, wav):
        return self.text, self.err


def _fresh_ai(ctl=None):
    ai = aa.AIAssistant()
    ai.tts_enabled = False
    if ctl is not None:
        ai._wake_controller = ctl
    return ai


def test_listen_button_hook_success():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    ai.listener = FakeListener()
    text, err = ai.listen()
    assert (text, err) == ("你好", "ok")
    assert ctl.calls == [("listen_started", "button"),
                         ("listen_finished", True)]


def test_listen_wake_source_and_max_seconds():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    ai.listener = FakeListener()
    text, _err = ai.listen(source="wake", max_seconds=5.0)
    assert text == "你好"
    assert ai.listener.rec_kw["max_seconds"] == 5.0
    assert ctl.calls[0] == ("listen_started", "wake")


def test_listen_failure_reports_cooldown():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    ai.listener = FakeListener(text="", err="ok")
    text, err = ai.listen(source="wake")
    assert text == "" and "没听清" in err
    assert ctl.calls[-1] == ("listen_finished", False)


def test_ask_and_speak_wraps_busy_guard():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    cmds = []
    ai.set_actuator(lambda c: (cmds.append(c) or True))
    ai.update_sensors({"t": 25.0, "h": 50.0, "air": 400, "light": 420,
                       "level": 0, "mute": 0, "seq": 1})
    ai.ask_and_speak("打开LED灯")
    assert ctl.calls[0][0] == "busy_start"
    assert ctl.calls[-1][0] == "busy_end"


def test_speak_async_wraps_busy_guard():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    ai.tts_enabled = True

    class Sp:
        def __init__(self):
            self.done = 0

        def speak(self, text, wait_playback=False):
            self.done += 1

    sp = Sp()
    ai.speaker = sp
    ai.speak_async("测试一句")
    deadline = time.time() + 3
    while sp.done < 1 and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.05)
    assert sp.done == 1
    assert ctl.calls.count(("busy_start", None)) == 1
    assert ctl.calls.count(("busy_end", None)) == 1


def test_hold_nesting_only_first_last_touch_controller():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    ai.wakeword_hold()
    ai.wakeword_hold()
    ai.wakeword_release()
    assert ctl.calls == [("busy_start", None)]
    ai.wakeword_release()
    assert ctl.calls == [("busy_start", None), ("busy_end", None)]


def test_wakeword_start_fails_without_model():
    ai = _fresh_ai()
    ai.cfg.setdefault("wakeword", {})["model_dir"] = r"__no_such_kws__"
    ok, msg = ai.wakeword_start()
    assert not ok and "目录" in msg
    assert ai.wakeword_state() == "OFF"


def test_wakeword_stop_emits_off():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    events = []
    ai.wake_notifier = lambda k, d: events.append((k, d))
    ai.wakeword_stop()
    assert ai._wake_controller is None
    assert ("state", "OFF") in events
    assert ("stop", None) in ctl.calls


def test_wake_dialog_busy_returns_to_cooldown():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)
    events = []
    ai.wake_notifier = lambda k, d: events.append((k, d))

    class BusySong:
        def is_busy(self):
            return True

    ai.song = BusySong()
    ai._wake_dialog()
    assert ("error", "小毛正忙，已忽略唤醒") in events
    assert ctl.calls == [("listen_started", "wake"),
                         ("listen_finished", False)]


def test_song_guard_pauses_until_finished():
    ctl = FakeCtl()
    ai = _fresh_ai(ctl)

    class FakeSong:
        def __init__(self):
            self.n = 0

        def is_busy(self):
            self.n += 1
            return 2 <= self.n <= 3

        def play(self):
            return True

    ai.song = FakeSong()
    ai._play_song_action()
    assert ("busy_start", None) in ctl.calls
    deadline = time.time() + 3
    while (not any(c[0] == "busy_end" for c in ctl.calls)
           and time.time() < deadline):
        time.sleep(0.05)
    assert ("busy_end", None) in ctl.calls

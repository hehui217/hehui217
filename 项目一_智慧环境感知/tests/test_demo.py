# -*- coding: utf-8 -*-
"""test_demo：DemoRunner 5 条（铁律4：脚本编排、动作过授权、finally 清理）。"""
import sys
import threading

from app.ai.demo_runner import DemoRunner  # noqa: E402
from app.ai.demo_scripts import INTRO_SCRIPT, INTRO_CLEANUP  # noqa: E402
from app.ai.tools import ToolRegistry  # noqa: E402


class Log:
    def __init__(self):
        self.said, self.done = [], []

    def say(self, t):
        self.said.append(t)

    def do(self, intent):
        self.done.append(intent)


def _run(snapshot=None, stop=None):
    lg = Log()
    runner = DemoRunner(ToolRegistry(), say=lg.say, executor=lg.do)
    out = runner.run(INTRO_SCRIPT, INTRO_CLEANUP, snapshot=snapshot,
                     stop_event=stop)
    return lg, out


def test_01_intro_all_sentences():
    lg, (transcript, _a, _r) = _run({"level": 0})
    script_sents = [s for s, _i, _p in INTRO_SCRIPT]
    for s in script_sents:                 # 每句按序说出（被拒动作补说明不影响）
        assert s in transcript


def test_02_actions_via_registry():
    _lg, (_t, actions, rejected) = _run({"level": 0})
    assert "LED:ON" in actions
    assert "BUZZER:BEEP:1000" in actions
    assert rejected == []                          # 无风扇后 intro 全部放行


def test_03_stop_event_interrupts():
    stop = threading.Event()
    stop.set()
    lg, (transcript, _a, _r) = _run({"level": 0}, stop=stop)
    assert transcript == [] and lg.said == []


def test_04_alarm_state_restrictions():
    lg, (_t, actions, rejected) = _run({"level": 2})
    assert "LED:ON" in actions                        # LED 放行
    assert "BUZZER:BEEP:1000" in actions              # 报警声本身允许
    assert rejected == []


def test_05_cleanup_always_runs():
    _lg, (_t, actions, _r) = _run({"level": 0})
    assert "LED:OFF" in actions                       # finally 清理

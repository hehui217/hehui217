# -*- coding: utf-8 -*-
"""service：AIService 门面——装配 Router / Workers / Verifier / ToolRegistry / DemoRunner。

dashboard 只面对 AIService.ask(text)，不再直呼引擎 ask()。
"""
import os
import re

from .router import Router
from .verifier import Verifier
from .tools import ToolRegistry
from .scenes import match_scene, run_scene
from .llm_client import LLMClient
from .demo_runner import DemoRunner
from . import demo_scripts as ds
from .comfort import EnvKB, build_context
from .workers import (ChatWorker, BroadcastWorker, AlarmWorker, ControlWorker,
                      ComfortWorker)

_PROMPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")

_PREFIX_RES = tuple(re.compile(p) for p in (
    r"^\s*(小毛|助手|AI)\s*[:：]\s*",
    r"^\s*[\[【]\s*(必须提醒|提醒|结论与建议|实时传感器)\s*[\]】]\s*[:：]?\s*",
    r"^\s*用户\s*[:：][^→\n]*→\s*(小毛\s*[:：])?\s*"))

_TREND_ASK = re.compile(r"变化|趋势|涨|跌|升高|降低|上升|下降|比刚才|比之前|最近")
_SENT_END = re.compile(r"[。！？!?]")
# LLM 偶发抄出的「依据：…」文献标注，出口统一剔除（RAG 只做解释，不出处）
_CITE_RE = re.compile(r"[〔【（(\[]\s*依据[^〕】）)\]]*[〕】）)\]]")


def load_prompts():
    out = {}
    for name in ("chat", "broadcast", "alarm", "control", "comfort"):
        with open(os.path.join(_PROMPT_DIR, f"{name}.txt"),
                  encoding="utf-8") as f:
            out[name] = f.read().strip()
    return out


def clean_answer(text):
    """去前缀/标签/上下文抄写行（与引擎同规则，集中一处）。"""
    a = (text or "").strip()
    for rx in _PREFIX_RES:
        a = rx.sub("", a).strip()
    a = _CITE_RE.sub("", a).strip()
    kept = [ln for ln in a.splitlines()
            if not ln.strip().startswith(("【", "[最新]", "用户说", "[无传感器]"))]
    return "\n".join(kept).strip()


class AIService:
    def __init__(self, engine, fan_ready=None):
        self.engine = engine
        self.router = Router()
        self.verifier = Verifier(band=1.0)
        self.tools = ToolRegistry(fan_ready=fan_ready)
        self.prompts = load_prompts()
        self.llm = LLMClient(engine.llm)
        self.chat_w = ChatWorker(self.prompts)
        self.broadcast_w = BroadcastWorker(self.prompts, engine.llm._sensor_block)
        self.alarm_w = AlarmWorker(self.prompts)
        self.control_w = ControlWorker(self.prompts)
        self.comfort_kb = EnvKB(log=engine.log)
        self.comfort_w = ComfortWorker(self.prompts, engine.llm._sensor_block)
        self.demo = DemoRunner(self.tools, say=self._say,
                               executor=self._execute_intent,
                               log=engine.log)

    # ---------- 对外 ----------
    def route_mode(self, text):
        """语音入口：只回引擎兼容的模式串；demo 返回 None（语音走引擎规则意图）。"""
        r = self.router.route(text, alarm_active=self._alarm_active())
        self.engine.log(f"[路由] {r.mode}/{r.subtype or '-'} conf={r.confidence} "
                        f"{r.reason}")
        if r.mode == "demo":
            return None
        return r.mode

    def ask(self, text, stop_event=None):
        """文本入口：路由 → 对应 Worker/演示 → 校验 → 授权执行。"""
        r = self.router.route(text, alarm_active=self._alarm_active())
        self.engine.log(f"[路由] {r.mode}/{r.subtype or '-'} conf={r.confidence} "
                        f"{r.reason}")
        try:
            if r.mode == "demo":
                return (self._run_intro(stop_event) if r.subtype == "intro"
                        else self._run_selfcheck())
            if r.mode == "control":
                return self._control(text, stop_event)
            if r.mode == "alarm":
                return self._alarm_answer(text)
            if r.mode == "broadcast":
                return self._broadcast(text)
            return self._chat(text, low=(r.subtype == "low"))
        finally:
            self.engine._chat_log(text, "", mode=r.mode)   # 只记问题；答句各自落盘

    def ask_stream(self, text, on_sentence=None, stop_event=None):
        """流式版 ask：首句校验通过即回调（可提前送 TTS）；返回值与 ask() 一致。"""
        r = self.router.route(text, alarm_active=self._alarm_active())
        self.engine.log(f"[路由] {r.mode}/{r.subtype or '-'} conf={r.confidence} "
                        f"{r.reason}")
        try:
            if r.mode == "demo":
                ans = (self._run_intro(stop_event) if r.subtype == "intro"
                       else self._run_selfcheck())
            elif r.mode == "control":
                ans = self._control(text, stop_event)
            elif r.mode == "alarm":
                ans = self._alarm_answer(text)
            elif r.mode == "broadcast":
                return self._broadcast_stream(text, on_sentence, stop_event)
            else:
                return self._chat_stream(text, on_sentence, stop_event,
                                         low=(r.subtype == "low"))
            if on_sentence and ans:
                on_sentence(ans)
            return ans
        finally:
            self.engine._chat_log(text, "", mode=r.mode)

    # ---------- 各模式 ----------
    def _chat(self, text, low=False):
        if low:
            reply = "这个我没太听明白，你换个说法呗。"
            self.engine._chat_log("", reply, mode="chat")
            return reply
        try:
            mem = self.engine.memory
            ctx = {"memory": {"_user_name": mem.get("_user_name"),
                              "_recent": mem.get("_recent")}}
        except Exception:
            ctx = {"memory": {}}
        msgs = [{"role": "system", "content": self.chat_w.system_prompt(ctx)}]
        msgs += [{"role": "user", "content": h["content"]} for h in
                 self.chat_w.history_slice(self.engine.llm.history)]
        msgs.append({"role": "user", "content": self.chat_w.user_message(text, ctx)})
        ans = clean_answer(self.llm.complete(msgs, max_tokens=200))
        core = re.sub(r"[^\w]", "", ans)
        if len(core) < 6 or re.search(r"(.)\1{2,}", ans):
            ans = self.engine._chat_fallback()      # 兜底不入历史（铁律2配套）
            self.engine.log("兜底回答不入历史")
        else:
            self.engine.llm.history.append({"role": "user", "content": text})
            if len(self.engine.llm.history) > 12:
                del self.engine.llm.history[:-12]
        self.engine._chat_log("", ans, mode="chat")
        return ans

    def _chat_stream(self, text, on_sentence, stop_event=None, low=False):
        """闲聊流式版：闲聊不校验数字，逐句早出；语义与 _chat 一致。"""
        if low:
            reply = "这个我没太听明白，你换个说法呗。"
            self.engine._chat_log("", reply, mode="chat")
            return reply
        try:
            mem = self.engine.memory
            ctx = {"memory": {"_user_name": mem.get("_user_name"),
                              "_recent": mem.get("_recent")}}
        except Exception:
            ctx = {"memory": {}}
        msgs = [{"role": "system", "content": self.chat_w.system_prompt(ctx)}]
        msgs += [{"role": "user", "content": h["content"]} for h in
                 self.chat_w.history_slice(self.engine.llm.history)]
        msgs.append({"role": "user", "content": self.chat_w.user_message(text, ctx)})
        ans = self._stream_sentences(msgs, 200, False, on_sentence, stop_event)
        core = re.sub(r"[^\w]", "", ans)
        if len(core) < 6 or re.search(r"(.)\1{2,}", ans):
            ans = self.engine._chat_fallback()
            self.engine.log("兜底回答不入历史")
        else:
            self.engine.llm.history.append({"role": "user", "content": text})
            if len(self.engine.llm.history) > 12:
                del self.engine.llm.history[:-12]
        self.engine._chat_log("", ans, mode="chat")
        return ans

    def _comfort_ctx(self, text):
        """构建舒适度上下文；KB 不可用或无有效结论时退回普通播报。"""
        try:
            if not self.comfort_kb.entries:
                return None
            c = build_context(self.engine.sensors, text, self.comfort_kb)
            return c if c["verdict"]["ok"] else None
        except Exception as e:
            self.engine.log(f"舒适度上下文失败：{e}")
            return None

    def _broadcast(self, text):
        age = self.engine.snapshot_age_ms()
        if age is None or age > 2000 or not self.engine.sensors:
            reply = "还没收到设备数据，先连上设备我才能看。"
            self.engine._chat_log("", reply, mode="broadcast")
            return reply
        cctx = self._comfort_ctx(text)
        worker = self.comfort_w if cctx else self.broadcast_w
        ctx = {"sensors": self.engine.sensors}
        if cctx:
            ctx["comfort_block"] = cctx["block"]
        msgs = [{"role": "system", "content": worker.system_prompt(ctx)}]
        msgs.append({"role": "user",
                     "content": worker.user_message(text, ctx)})
        mode = "comfort" if cctx else "broadcast"
        allow = cctx["allowed"] if cctx else None
        ans = clean_answer(self.llm.complete(
            msgs, max_tokens=160 if cctx else 140))
        if self.verifier.is_degenerate(ans, mode=mode):
            ans, _ = self.verifier.fallback(self.engine, self.engine.sensors)
        else:
            ok, fixed, _bad = self.verifier.check(ans, self.engine.sensors,
                                                  allow=allow)
            ans = fixed if ok else self.verifier.fallback(
                self.engine, self.engine.sensors)[0]
        if _TREND_ASK.search(text or ""):
            tr = self.engine.trend_text()
            if tr:
                ans = ans.rstrip("。！？") + "。" + tr
        self.engine._chat_log("", ans, mode="broadcast")
        return ans

    def _emit(self, sent, verify, out, on_sentence, allow=None):
        """单句清洗+校验：通过则收录并回调，不通过丢弃并记日志。"""
        s = clean_answer(sent)
        if not s:
            return
        if verify:
            ok, fixed, _bad = self.verifier.check(s, self.engine.sensors,
                                                  allow=allow)
            if not ok:
                self.engine.log(f"流式丢句：{s}")
                return
            s = fixed
        out.append(s)
        if on_sentence:
            on_sentence(s)

    def _stream_sentences(self, msgs, max_tokens, verify, on_sentence,
                          stop_event=None, allow=None):
        """流式攒句：够一句就校验，通过即回调（首句早出）；返回通过句拼接。"""
        buf, out = "", []
        for delta in self.llm.stream(msgs, max_tokens=max_tokens,
                                     stop_event=stop_event):
            buf += delta
            while True:
                m = _SENT_END.search(buf)
                if not m:
                    break
                sent, buf = buf[:m.end()], buf[m.end():]
                self._emit(sent, verify, out, on_sentence, allow=allow)
        self._emit(buf, verify, out, on_sentence, allow=allow)
        return "".join(out)

    def _broadcast_stream(self, text, on_sentence, stop_event=None):
        """播报流式版：逐句过数字校验，早出首句；语义与 _broadcast 一致。"""
        age = self.engine.snapshot_age_ms()
        if age is None or age > 2000 or not self.engine.sensors:
            reply = "还没收到设备数据，先连上设备我才能看。"
            self.engine._chat_log("", reply, mode="broadcast")
            return reply
        cctx = self._comfort_ctx(text)
        worker = self.comfort_w if cctx else self.broadcast_w
        ctx = {"sensors": self.engine.sensors}
        if cctx:
            ctx["comfort_block"] = cctx["block"]
        msgs = [{"role": "system", "content": worker.system_prompt(ctx)},
                {"role": "user", "content": worker.user_message(text, ctx)}]
        mode = "comfort" if cctx else "broadcast"
        allow = cctx["allowed"] if cctx else None
        ans = self._stream_sentences(msgs, 160 if cctx else 140, True,
                                     on_sentence, stop_event, allow=allow)
        if not ans or self.verifier.is_degenerate(ans, mode=mode):
            ans = self.verifier.fallback(self.engine, self.engine.sensors)[0]
            if on_sentence:
                on_sentence(ans)
        if _TREND_ASK.search(text or ""):
            tr = self.engine.trend_text()
            if tr:
                ans = ans.rstrip("。！？") + "。" + tr
                if on_sentence:
                    on_sentence(tr)
        self.engine._chat_log("", ans, mode="broadcast")
        return ans

    def _alarm_answer(self, text):
        s = self.engine.sensors or {}
        facts = self.engine.alarm_text(s, int(s.get("level", 2) or 2))
        ctx = {"sensors": s, "sensor_block": self.engine._sensor_block(s),
               "alarm_detail": ""}
        msgs = [{"role": "system", "content": self.alarm_w.system_prompt(ctx)}]
        msgs.append({"role": "user",
                     "content": self.alarm_w.user_message(text, ctx)})
        try:
            sug = clean_answer(self.llm.complete(msgs, max_tokens=80))
            ok, fixed, _bad = self.verifier.check(sug, s)
            sug = fixed if ok else ""
        except Exception:
            sug = ""
        reply = facts + (f" {sug}" if sug else "")
        self.engine._chat_log("", reply, mode="alarm")
        return reply

    def _control(self, text, stop_event=None):
        scene = match_scene(text)
        if scene:
            return self._scene(scene)
        intents = self._parse_control(text)
        if not intents:
            reply, action = self.engine.handle_intent(text)  # 规则兜底
            if reply is not None:
                if action:
                    try:
                        action()
                    except Exception:
                        pass
                return reply
            return "这个操作我执行不了。"
        outs = []
        for it in intents:
            g = self.tools.authorize(it, self.engine.sensors)
            if g.ok:
                rep = self._execute_intent(it)
                outs.append(rep or f"{it} 完成。")
            elif g.pending:
                outs.append("风扇驱动板还没接入，这条先记着。")
            else:
                outs.append(g.advice or f"{it} 被拒绝（{g.reason}）。")
        return " ".join(outs)

    def _parse_control(self, text):
        ctx = {}
        msgs = [{"role": "system", "content": self.control_w.system_prompt(ctx)}]
        msgs.append({"role": "user",
                     "content": self.control_w.user_message(text, ctx)})
        try:
            raw = self.llm.complete(msgs, max_tokens=60)
        except Exception:
            raw = ""
        return self.control_w.parse_intents(raw)

    def _scene(self, name):
        results = run_scene(name, self.tools, self._execute_intent,
                            self.engine.sensors)
        done = [it for it, g, _r in results if g.ok]
        denied = [(it, g.reason) for it, g, _r in results if not g.ok]
        parts = []
        if done:
            parts.append("已按顺序执行：" + "、".join(done) + "。")
        if denied:
            parts.append("其中 " + "、".join(it for it, _ in denied)
                         + " 被拒（告警优先）。")
        return "".join(parts) or "场景没有可执行的动作。"

    # ---------- 演示 ----------
    def _run_intro(self, stop_event=None):
        transcript, _acts, _rej = self.demo.run(
            ds.INTRO_SCRIPT, ds.INTRO_CLEANUP,
            snapshot=self.engine.sensors, stop_event=stop_event,
            intro_note=None)
        text = "".join(t if t.endswith(("。", "！", "？", ".", "!", "?"))
                       else t + "。" for t in transcript)
        self.engine._chat_log("", text, mode="demo")
        return text

    def _run_selfcheck(self):
        items = self._selfcheck_items()
        lines, good = [], 0
        for name, ok, detail in items:
            line = f"{name}——{'正常' if ok else '异常：' + detail}"
            self._say(line)
            lines.append(line)
            good += bool(ok)
        bad_items = [n for n, ok, _d in items if not ok]
        summary = (f"自检完成：{good} 项正常，{len(items) - good} 项异常。"
                   + ("异常项：" + "、".join(bad_items) + "。") if bad_items
                   else f"自检完成：{good} 项全部正常。")
        self._say(summary)
        for intent in ds.SELFCHECK_CLEANUP:      # 清理动作灯
            if self.tools.authorize(intent, self.engine.sensors).ok:
                self._execute_intent(intent)
        self.engine._chat_log("", summary, mode="demo")
        return "。".join(lines) + summary

    def _selfcheck_items(self):
        eng = self.engine
        out = [("串口", bool(eng._can_act()), "断开")]
        s = eng.sensors or {}
        age = eng.snapshot_age_ms()
        fresh = age is not None and age < 2000 and bool(s)
        t, h, air = s.get("t"), s.get("h"), s.get("air")
        out.append(("温湿度", fresh and t is not None and h is not None,
                    "没有数据" if not fresh else ""))
        out.append(("空气质量", fresh and air is not None,
                    "" if fresh and air is not None else "没有数据"))
        out.append(("语音合成", bool(getattr(eng, "tts_enabled", True)), "降级到离线"))
        try:
            ok, info = eng.llm.ensure_ready()
            out.append(("本地模型", ok, info or "未就绪"))
        except Exception as e:
            out.append(("本地模型", False, str(e)[:30]))
        g = self.tools.authorize("LED:ON", s)
        out.append(("灯光动作", g.ok, "被告警占用" if not g.ok else ""))
        if g.ok:
            self._execute_intent("LED:ON")
        return out

    # ---------- 桥 ----------
    def _say(self, text):
        try:
            self.engine._speak_blocking(text, timeout=20.0)
        except Exception:
            pass

    _PHRASES = {"LED:ON": "打开LED", "LED:OFF": "关闭LED",
                "BUZZER:OFF": "关掉蜂鸣", "SONG": "唱首歌",
                "SONG:STOP": "别唱了", "AUTO": "自动模式"}

    def _execute_intent(self, intent):
        intent = (intent or "").strip().upper()
        if intent.startswith("FAN:"):
            # L9110 风扇：直发串口命令（引擎 actuator 由 GUI 注入），不走规则意图表
            try:
                ok = bool(self.engine.actuator(intent))
            except Exception:
                ok = False
            if not ok:
                return "串口没连，风扇命令发不出去。"
            if intent == "FAN:ON":
                return "风扇转起来了。"
            if intent == "FAN:OFF":
                return "风扇停了。"
            if intent.startswith("FAN:SPEED:"):
                return f"风扇转速已调到 {intent.split(':')[2]}。"
            return "风扇命令已发。"
        phrase = self._PHRASES.get(intent)
        if intent.startswith("BUZZER:BEEP:"):
            try:
                n = max(1, int(intent.split(":")[2]) // 1000)
            except (ValueError, IndexError):
                n = 1
            phrase = f"响{n}下"
        if not phrase:
            return None
        reply, action = self.engine.handle_intent(phrase)
        if action:
            try:
                action()
            except Exception as e:
                self.engine.log(f"动作执行失败 {intent}：{e}")
        return reply

    def _alarm_active(self):
        try:
            return self.engine._detect_mode() == "alarm"
        except Exception:
            return False

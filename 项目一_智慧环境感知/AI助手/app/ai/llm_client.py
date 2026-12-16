# -*- coding: utf-8 -*-
"""llm_client：对底层引擎 LLM 的原始补全封装（Workers 只面对 messages）。"""


class LLMClient:
    def __init__(self, engine_llm):
        self.llm = engine_llm           # 引擎 AIAssistant.llm（LLM 类实例）

    def complete(self, messages, max_tokens=140, temperature=0.3):
        ok, info = self.llm.ensure_ready()
        if not ok:
            raise RuntimeError(f"LLM 未就绪：{info}")
        import ai_assistant as _aa      # 引擎同目录模块（宿主进程已入 sys.path）
        payload = {"messages": messages, "temperature": temperature,
                   "max_tokens": max_tokens, "stream": False}
        d = _aa._http_json(
            f"http://127.0.0.1:{self.llm.port}/v1/chat/completions", payload, 180)
        return (d["choices"][0]["message"]["content"] or "").strip()

    def stream(self, messages, max_tokens=140, temperature=0.3,
               stop_event=None):
        """流式补全：逐 token 产出增量（复用引擎 _http_sse_stream，不重写解析）。"""
        ok, info = self.llm.ensure_ready()
        if not ok:
            raise RuntimeError(f"LLM 未就绪：{info}")
        import ai_assistant as _aa
        payload = {"messages": messages, "temperature": temperature,
                   "max_tokens": max_tokens, "stream": True}
        url = f"http://127.0.0.1:{self.llm.port}/v1/chat/completions"
        for delta in _aa._http_sse_stream(url, payload, stop_event, 180):
            yield delta

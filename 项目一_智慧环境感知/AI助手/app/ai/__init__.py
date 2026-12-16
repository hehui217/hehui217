# -*- coding: utf-8 -*-
"""AI 内核：Router 分类 → 四 Worker 隔离 → Verifier 校验 → ToolRegistry 授权 → DemoRunner 演示。

四条铁律：
1. Router 只分类不执行，不碰历史；
2. Worker 不共享历史：播报/告警/控制 history=[]，只有闲聊带最近 2 条；
3. LLM 只输出意图标记，ToolRegistry 检查证据后执行；
4. DemoRunner 脚本写在代码里，LLM 不参与编排，动作走 ToolRegistry。
"""

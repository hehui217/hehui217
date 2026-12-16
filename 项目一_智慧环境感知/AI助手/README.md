# AI 助手源码（小毛）

本目录是项目一的上位机 AI 引擎源码，路径与《答辩指南（按源码目录版）》一致。

## 安装

```powershell
pip install -r requirements.txt
```

要求 Windows 10/11 + Python 3.11+；Tkinter 随 Windows 版 Python 自带。

## 配置

`config/config.json` 已脱敏，模型路径按本机实际修改：

- `llm.llamacpp_model`：Qwen2.5-1.5B-Instruct GGUF
- `asr.exe` / `asr.model`：whisper.cpp 引擎与模型
- `tts.voice`：Piper 中文女声
- `wakeword.model_dir`：sherpa-onnx 唤醒模型目录

启动本地推理服务（llama-server，端口 18089）后运行：

```powershell
powershell -ExecutionPolicy Bypass -File run_gui.ps1
```

也可以直接 `python integration/dashboard_ai.py`，但需先设置 `AI_ASSISTANT_HOME` 指向本目录。

## 说明

- 仓库不含 `models/` 与 `vendor/`，请按 `requirements.txt` 安装依赖并自备模型
- 唤醒默认关闭（`wakeword.enabled=false`），需要时改为 `true`
- 单音频流：播报/放歌期间唤醒暂停并冷却 2 秒

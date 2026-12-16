# 项目一：智慧环境感知与安全预警系统

> 课程实践项目 · Arduino UNO R3 + Python 上位机 + 本地大模型 · 2026

## 1. 系统组成

| 层 | 实现 | 职责 |
|---|---|---|
| 下位机 | Arduino UNO R3 + `final_project.ino` | 传感器采样、三级告警、告警位掩码、执行器互锁、1 Hz JSON 遥测 |
| 上位机 | `AI助手/integration/dashboard_ai.py` | Tkinter 大屏、串口状态机、心跳退化、单实例保护 |
| AI 引擎 | `AI助手/ai_assistant.py` + `AI助手/app/ai/` | 语音唤醒、ASR、TTS、五层意图路由、RAG 环境问答 |
| 交付 | PyInstaller onefile | 单文件 EXE，版本 v22 |

## 2. 架构

![系统架构](资料/报告图表/fig1_架构.png)

![AI 五层](资料/报告图表/fig3_AI五层.png)

## 3. 关键设计

### 3.1 告警与互锁
- 固件把温度/湿度/空气/光照/传感器故障聚合成 16 位告警位，再由 `levelFromAlarms` 派生三级等级
- 告警期间手动蜂鸣器/风扇命令返回 `ERR,alarm_active`；授权层同样拒绝，双重互锁
- 恢复采用连续 2 拍正常才降级，升级即时，快升慢降防抖

### 3.2 AI 五层
`Router → Worker → Verifier → ToolRegistry → 执行`
- Router 8 级优先级分类，22 条用例防误分类
- Worker 上下文隔离：仅闲聊保留最近 2 条历史，播报/告警零历史
- Verifier 以传感器快照为中心 ±1.0 容差，带内改写、带外丢弃
- ToolRegistry 四道裁决：告警互锁 → 故障 → 范围 → 未接入

### 3.3 语音与唤醒
- 唤醒词引擎七态状态机：OFF / ARMED / WAKED / LISTENING / THINKING / SPEAKING / COOLDOWN
- 单音频流规则：播报/放歌期间暂停唤醒并冷却 2 秒，按钮优先级最高
- ASR 同音字纠偏（灯类指令），识别错字不影响控制语义

### 3.4 RAG 环境问答
- 65 条环境知识库 `AI助手/data/kb/env_kb.jsonl`，BM25（k1=1.5, b=0.75）+ jieba
- 舒适判定由规则引擎给出，LLM 只组织语言；数字白名单 = 快照 ∪ 引擎结论 ∪ 检索条目

### 3.5 可靠性
- 单实例互斥（CreateMutexW），第二实例 5 秒提示后退出
- 6 秒收不到遥测进入 DEGRADED，恢复后自动回落
- 串口断线重连、LCD 3 秒重扫、MQ-135 60 秒预热

## 4. 测试

152 项 pytest（完整资源 150 通过 / 2 跳过；归档未含模型/歌曲时 145 通过 / 7 跳过，相关 5 项自动跳过），分布：

| 测试文件 | 数量 | 覆盖 |
|---|---|---|
| `test_router.py` | 22 | 路由优先级与意图分类 |
| `test_workers_context.py` | 5 | Worker 上下文隔离 |
| `test_verifier.py` | 5 | 数字纠偏与白名单 |
| `test_tools.py` | 6 | 授权与告警互锁 |
| `test_demo.py` | 5 | 能力自述 |
| `test_alarm_state.py` | 5 | 告警状态机 |
| `test_modes_alarms.py` | 10 | 模式与告警 |
| `test_intents.py` | 9 | 意图识别 |
| `test_light_alarm_fixes.py` | 21 | 灯光/告警修复回归 |
| `test_hard_metrics.py` | 10 | 固件硬指标 |
| `test_comfort.py` | 20 | RAG 与舒适判定 |
| `test_wakeword.py` | 24 | 唤醒引擎与状态机 |
| `test_wakeword_integration.py` | 10 | 唤醒集成 |

![测试统计](资料/报告图表/fig4_测试统计.png)

## 5. 目录结构

```text
项目一_智慧环境感知/
├─ 答辩指南_按源码目录版.docx / .pdf   老师问什么 → 打开哪个文件 → 照着注释讲
├─ 资料/                               报告图表、通用接线图、L9110S 数据手册
├─ 项目12_固件烧录/                    固件源码、变体、HEX、构建/换图/自检工具
├─ AI助手/                             上位机 AI 源码（ai_assistant.py、app/、integration/）
├─ tests/                              152 项 pytest
└─ EXE/                                v22 单文件上位机 + 校验值
```

## 6. 运行

- 直接体验：双击 `EXE/上位机大屏_唤醒RAG版22.exe`（需本机已有模型与语音资源）
- 源码运行：

  ```powershell
  cd AI助手
  pip install -r requirements.txt
  powershell -ExecutionPolicy Bypass -File run_gui.ps1
  ```

- `AI助手/config/config.json` 已脱敏，模型路径按本机实际修改；唤醒默认关闭，需要时把 `wakeword.enabled` 改为 `true`
- 固件烧录：见 `项目12_固件烧录/烧录说明.txt`

## 7. 固件变体

| 目录 | 说明 |
|---|---|
| `final_project/` | 主固件，报告程序段引用的版本；OLED 明日香 7 帧，无献词 |
| `项目1固件_带风扇/` | 项目1板风扇补丁版（COM6 演示用） |
| `项目1原版固件快照/` | 项目1原版快照（献词 + Sylvie 表情，用于还原） |
| `build/final_project.hex` | 主固件构建产物 |
| `build_hex.py` / `make_faces.py` / `verify_serial.py` | 无 IDE 构建、图片转 OLED 帧、串口自检 |
| `faces_原版Sylvie备份.h` / `oled_preview.png` | 表情备份与预览 |

## 8. 版本与校验

- 上位机 EXE：v22，84,836,341 字节
- MD5：`C627EB8C7D60242D22E3E33F1F3CA69F`
- SHA256：`0B62529E67D5334AC3B9E1899897BDB3A3AA91DCA52F5BFC0F16833818303A50`

# hehui217

物联网工程 · 嵌入式系统 / 本地 AI 实践

> 把传感器、单片机与本地大模型连成一套能离线运行、能解释、能兜底的系统。

## 项目一：智慧环境感知与安全预警系统

Arduino UNO R3 + Python 上位机 + 本地大模型的离线环境监测与语音交互系统。下位机 1 Hz 上报遥测，上位机负责可视化、语音唤醒、意图路由与 RAG 环境问答；固件侧负责三级告警、告警位掩码与执行器互锁。

<p align="center">
  <img src="项目一_智慧环境感知/资料/报告图表/fig1_架构.png" width="760" alt="系统架构">
</p>

### 亮点

- **全离线链路**：llama.cpp + whisper.cpp + 本地语音合成，断网可完整演示
- **AI 五层**：Router → Worker → Verifier → ToolRegistry → 执行；模型只出意图，代码决定放行
- **安全互锁**：告警期间蜂鸣器/风扇等手动命令被固件与授权层双重拒绝
- **RAG 环境问答**：65 条环境知识库 + BM25，数字受 Verifier 白名单约束
- **152 项 pytest**：150 通过 / 2 跳过，覆盖路由、授权、判级、RAG、唤醒
- **工程化细节**：单实例保护、6 秒心跳退化、串口热插拔恢复

**技术栈**：Arduino C++ · Python 3.13 · Tkinter · pyserial · llama.cpp · sherpa-onnx · jieba · edge-tts · PyInstaller

### 快速开始

1. 直接运行：`项目一_智慧环境感知/EXE/上位机大屏_唤醒RAG版22.exe`（Windows 10/11；模型与语音资源需本机自备）
2. 源码运行：

   ```powershell
   cd 项目一_智慧环境感知\AI助手
   pip install -r requirements.txt
   powershell -ExecutionPolicy Bypass -File run_gui.ps1
   ```

3. 固件：源码在 `项目一_智慧环境感知/项目12_固件烧录/final_project/`，烧录说明见同目录 `烧录说明.txt`

### 文档

- [答辩指南（按源码目录版）](项目一_智慧环境感知/答辩指南_按源码目录版.pdf)：老师问什么 → 打开哪个文件 → 照着注释讲
- [AI 五层](项目一_智慧环境感知/资料/报告图表/fig3_AI五层.png) · [测试统计](项目一_智慧环境感知/资料/报告图表/fig4_测试统计.png) · [实测遥测](项目一_智慧环境感知/资料/报告图表/fig5_实测遥测.png) · [接线图](项目一_智慧环境感知/资料/报告图表/fig6_接线图.png)

> 仓库未包含大模型、ASR/TTS 模型与第三方依赖（体积原因）；课程报告与演示手册含小组成员姓名，未上传。

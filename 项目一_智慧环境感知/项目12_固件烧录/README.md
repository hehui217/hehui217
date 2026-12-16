# 固件与工具

## 目录

| 路径 | 说明 |
|---|---|
| `final_project/` | 主固件（970 行）与 OLED 帧数据；报告程序段引用此版本 |
| `项目1固件_带风扇/` | 项目1板风扇补丁版（COM6 演示用） |
| `项目1原版固件快照/` | 项目1原版快照（献词 + Sylvie 表情，用于还原） |
| `build/final_project.hex` | 主固件构建产物 |
| `build_hex.py` | 手搓 avr-gcc 构建线（无 Arduino IDE 依赖） |
| `make_faces.py` | 图片 → SSD1306 七帧点阵 + 预览 |
| `verify_serial.py` | 读串口 JSON 自检固件存活 |
| `faces_原版Sylvie备份.h` | 原表情帧备份 |
| `oled_preview.png` | 当前 OLED 屏面预览 |
| `烧录说明.txt` | 库依赖、烧录步骤与串口自检 |

## 构建与烧录（无 IDE）

```powershell
python build_hex.py
avrdude -c arduino -p m328p -b 115200 -P COM7 -U "flash:w:build/final_project.hex:i"
python verify_serial.py COM7
```

注意：串口是独占资源，烧录前先关闭上位机与串口助手；烧录前确认端口对应目标板。

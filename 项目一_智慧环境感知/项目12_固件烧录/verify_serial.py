# -*- coding: utf-8 -*-
"""串口读几秒，验证固件 JSON 输出。"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM7"
s = serial.Serial(port, 115200, timeout=1)
time.sleep(2.0)  # 等 UNO 复位后的前几帧
buf = b""
t0 = time.time()
lines = []
while time.time() - t0 < 4.0:
    buf += s.read(512)
    while b"\n" in buf:
        l, buf = buf.split(b"\n", 1)
        t = l.decode("utf-8", "ignore").strip()
        if t:
            lines.append(t)
s.close()
print(f"收到 {len(lines)} 行:")
for x in lines[:6]:
    print(" ", x[:110])
ok = any(x.startswith("{") and '"seq"' in x for x in lines)
print("JSON 帧验证:", "通过" if ok else "未通过")
sys.exit(0 if ok else 1)

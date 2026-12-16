# -*- coding: utf-8 -*-
"""把图片转成 OLED 128x64 位图，写入 faces.h 全部 7 帧，并出预览 PNG。

布局：左 16 列留黑（运行时叠加状态字），人物区 x=16..127（112 宽）。
灰度→自动对比→按亮/暗背景自动定极性（暗底原样，亮底反相让人物发光）→
Floyd-Steinberg 抖动 → SSD1306 纵向字节序打包。
"""
import sys
from pathlib import Path

from PIL import Image, ImageOps

IMG = (sys.argv[1] if len(sys.argv) > 1 else
       r"faces_input.png")
FACES = str(Path(__file__).resolve().parent / "final_project" / "faces.h")
PREVIEW = str(Path(__file__).resolve().parent / "oled_preview.png")
FRAME_NAMES = ["FACE_NORMAL", "FACE_SMILE", "FACE_GIGGLE",
               "FACE_SURPRISED", "FACE_ALERT",
               "FACE_CLOSED_NORMAL", "FACE_CLOSED_SMILE"]


def build_frame():
    im = Image.open(IMG).convert("L")
    im = ImageOps.autocontrast(im)
    mean = sum(im.resize((32, 32)).getdata()) / 1024.0
    invert = mean > 127  # 亮色背景为主 → 反相，让人物主体成为发光点
    canvas = Image.new("L", (128, 64), 0)
    w, h = im.size
    scale = min(112 / w, 64 / h)
    im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                   Image.LANCZOS)
    if invert:
        im = ImageOps.invert(im)
    canvas.paste(im, (16, (64 - im.size[1]) // 2))
    bw = canvas.convert("1")  # Floyd-Steinberg
    px = bw.load()
    frames = []
    for page in range(8):
        for x in range(128):
            b = 0
            for bit in range(8):
                if px[x, page * 8 + bit] > 0:
                    b |= 1 << bit
            frames.append(b)
    return frames, invert, mean


def main():
    data, invert, mean = build_frame()
    print(f"均值亮度 {mean:.0f} → 极性{'反相' if invert else '原样'}")
    lines = []
    lines.append("// OLED 表情帧：由用户提供的图片生成（128x64，左 16 列留状态区）")
    lines.append("// 原 Sylvie 素材备份于 项目12_固件烧录\\faces_原版Sylvie备份.h")
    lines.append("#pragma once")
    lines.append("#include <Arduino.h>")
    for name in FRAME_NAMES:
        lines.append(f"const uint8_t {name}[1024] PROGMEM = {{")
        for base in range(0, 1024, 16):
            row = ",".join(f"0x{data[base + i]:02X}" for i in range(16))
            lines.append("  " + row + ",")
        lines.append("};")
        lines.append("")
    Path(FACES).write_text("\n".join(lines), encoding="utf-8")
    print("faces.h 已写入:", FACES)
    pv = Image.new("L", (128, 64))
    pv.putdata([0] * (128 * 64))
    bw = pv.copy()
    px = bw.load()
    for page in range(8):
        for x in range(128):
            for bit in range(8):
                if data[page * 128 + x] >> bit & 1:
                    px[x, page * 8 + bit] = 255
    big = bw.resize((512, 256), Image.NEAREST)
    big.save(PREVIEW)
    print("预览图:", PREVIEW)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""手搓 Arduino UNO 构建线：avr-gcc 编译 final_project → 可烧录 hex（无 IDE 依赖）。"""
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AD15 = Path(os.environ["LOCALAPPDATA"]) / "Arduino15" / "packages" / "arduino"
CORE = AD15 / "hardware" / "avr" / "1.8.8"
GCC = AD15 / "tools" / "avr-gcc" / "7.3.0-atmel3.6.1-arduino7" / "bin"
SKETCH = Path(__file__).parent / "final_project"
OUT = Path(__file__).parent / "build"
MCU = "atmega328p"
COMMON = ["-g", "-Os", "-Wall", "-ffunction-sections", "-fdata-sections",
          f"-mmcu={MCU}", "-DF_CPU=16000000L", "-DARDUINO=10819",
          "-DARDUINO_AVR_UNO", "-DARDUINO_ARCH_AVR"]
C_FLAGS = COMMON + ["-std=gnu11"]
CPP_FLAGS = COMMON + ["-std=gnu++11", "-fpermissive", "-fno-exceptions",
                      "-fno-threadsafe-statics", "-Wno-error=narrowing"]
INC = [f"-I{CORE / 'cores' / 'arduino'}", f"-I{CORE / 'variants' / 'standard'}",
       f"-I{CORE / 'libraries' / 'Wire' / 'src'}",
       f"-I{CORE / 'libraries' / 'Wire' / 'src' / 'utility'}"]


def lib_dirs():
    """Documents/Arduino/libraries 下每个库：根目录和 src 都算包含路径。"""
    base = Path.home() / "Documents" / "Arduino" / "libraries"
    for name in ("DHT_sensor_library", "Adafruit_Unified_Sensor",
                 "Adafruit_BusIO", "LiquidCrystal_I2C", "Ds1302"):
        d = base / name
        if d.is_dir():
            INC.append(f"-I{d}")
            src = d / "src"
            if src.is_dir():
                INC.append(f"-I{src}")


def run(cmd):
    p = subprocess.run([str(c) for c in cmd], capture_output=True,
                       text=True, encoding="utf-8", errors="ignore")
    return p.returncode, (p.stderr or "") + (p.stdout or "")


def compile_src(src):
    obj = OUT / (str(src).replace(":", "").replace("\\", "_").replace(" ", "_")
                 + ".o")
    if src.suffix == ".c":
        cmd = [GCC / "avr-gcc.exe", *C_FLAGS, *INC, "-c", src, "-o", obj]
    else:
        cmd = [GCC / "avr-g++.exe", *CPP_FLAGS, *INC, "-c", src, "-o", obj]
    rc, log = run(cmd)
    if rc != 0:
        print(f"[失败] {src.name}\n{log[-1200:]}")
        sys.exit(1)
    return obj


def gen_prototypes(src):
    """模仿 Arduino IDE：返回（原型文本, 第一个函数定义所在行号）。"""
    import re
    kw = {"if", "for", "while", "switch", "return", "else", "do", "sizeof"}
    lines = src.splitlines()
    protos = []
    first_def = None
    for i, line in enumerate(lines):
        s = line.strip()
        if "(" not in s or s.endswith(";") or "=" in s.split("(")[0]:
            continue
        brace_here = s.endswith("{")
        brace_next = (s.endswith(")") and
                      any(x.strip().startswith("{")
                          for x in lines[i + 1:i + 3]))
        if not (brace_here or brace_next):
            continue
        core = s[:-1].strip() if brace_here else s
        m = re.match(
            r"^([A-Za-z_][\w \t\*&]*?)\s*\b([A-Za-z_]\w*)\s*\((.*)\)$", core)
        if not m:
            continue
        rtype, name, params = (m.group(1).strip(), m.group(2), m.group(3))
        if rtype.split()[-1] in kw or name in kw:
            continue
        params = re.sub(r"\s+", " ", params).strip()
        protos.append(f"{rtype} {name}({params});")
        if first_def is None:
            first_def = i
    return "\n".join(protos), first_def


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    INC.append(f"-I{SKETCH}")
    lib_dirs()

    sources = [p for p in (CORE / "cores" / "arduino").iterdir()
               if p.suffix in (".c", ".cpp", ".S")]
    sources.append(CORE / "libraries" / "Wire" / "src" / "Wire.cpp")
    sources.append(CORE / "libraries" / "Wire" / "src" / "utility" / "twi.c")
    libbase = Path.home() / "Documents" / "Arduino" / "libraries"
    for name in ("DHT_sensor_library", "Adafruit_Unified_Sensor",
                 "LiquidCrystal_I2C", "Ds1302"):
        d = libbase / name
        for sub in (d, d / "src"):
            if sub.is_dir():
                sources += [p for p in sub.glob("*.cpp")] + \
                           [p for p in sub.glob("*.c")]
    cpp = OUT / "final_project.cpp"
    ino = (SKETCH / "final_project.ino").read_text(
        encoding="utf-8-sig", errors="ignore")
    protos, first_def = gen_prototypes(ino)
    body = ino.splitlines(keepends=True)
    if first_def is not None and protos:
        body.insert(first_def, "\n" + protos + "\n")
    cpp.write_text("#include <Arduino.h>\n" + "".join(body),
                   encoding="utf-8")
    sources.append(cpp)
    print(f"待编译 {len(sources)} 个源文件…")

    with ThreadPoolExecutor(8) as ex:
        objs = list(ex.map(compile_src, sources))
    print("编译完成，开始链接…")
    elf = OUT / "final_project.elf"
    rc, log = run([GCC / "avr-gcc.exe", "-Os", "-Wl,--gc-sections",
                   f"-mmcu={MCU}", *[str(o) for o in objs],
                   "-o", elf])
    if rc != 0:
        print("链接失败\n", log[-1500:])
        sys.exit(1)
    hexf = OUT / "final_project.hex"
    rc, log = run([GCC / "avr-objcopy.exe", "-O", "ihex", "-R", ".eeprom",
                   elf, hexf])
    if rc != 0:
        print("hex 生成失败\n", log)
        sys.exit(1)
    rc, size = run([GCC / "avr-size.exe", "-A", elf])
    flash = 0
    for line in size.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] == "2":
            flash = int(parts[0]) * 2  # data 段×2≈闪存占用粗估
    rc, mem = run([GCC / "avr-size.exe", elf, "-C", f"--mcu={MCU}"])
    print(mem.strip())
    print(f"HEX: {hexf}  {hexf.stat().st_size} bytes")


if __name__ == "__main__":
    main()

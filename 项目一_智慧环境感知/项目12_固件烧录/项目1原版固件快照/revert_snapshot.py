# -*- coding: utf-8 -*-
"""从当前固件源精确还原项目1原版 ino（三处改动逆向）。"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "final_project" / "final_project.ino"
DST = HERE / "final_project" / "final_project.ino"

src = SRC.read_text(encoding="utf-8-sig")

# 还原1：献词 CN_COUNT
src = src.replace(
    '#define CN_COUNT 0  // 献词滚动已按需求移除（原 12 字"献给老师"）',
    '#define CN_COUNT 12')

# 还原2：setup 调用行 → 原扫描块
old2 = ('  if (!lcdTryInit()) Serial.println(F("EVT,LCD=none"));'
        '  // 自动识别 0x27/0x3F；失败时 loop 每 3s 重试（后接屏也能亮）')
new2 = '''  // 自动识别 LCD1602 的 I2C 地址（0x27 或 0x3F）
  const uint8_t cand[2] = {0x27, 0x3F};
  for (uint8_t i = 0; i < 2; i++) {
    Wire.beginTransmission(cand[i]);
    if (Wire.endTransmission() == 0) { lcdAddr = cand[i]; break; }
  }
  if (lcdAddr) {
    lcd = new LiquidCrystal_I2C(lcdAddr, LCD_COLS, LCD_ROWS);
    lcd->init();
    lcd->backlight();
    lcdOk = true;
    lcd->setCursor(0, 0);
    lcd->print(F("SMART ENV v1.2"));
    lcd->setCursor(0, 1);
    lcd->print(F("LCD1602 Monitor"));
  } else {
    lcdOk = false;
  }'''
assert old2 in src, "setup 行未匹配"
src = src.replace(old2, new2)

# 还原3：删除 lcdTryInit 函数 + loop 里的重扫块
i = src.find("// LCD 上电扫描失败后可重试")
j = src.find("  pollSerial();")
assert i >= 0 and j > i, "函数块定位失败"
src = src[:i] + src[j:]
# 切片会连带切掉 loop 头两行，补回
assert src.count("  pollSerial();") == 1
src = src.replace("  pollSerial();", "void loop()\n{\n  pollSerial();", 1)

# 还原4：确认无 EVT 残留
assert "EVT,LCD" not in src, "EVT 残留"

DST.parent.mkdir(parents=True, exist_ok=True)
DST.write_text(src, encoding="utf-8")
print("还原完成:", DST)
print("校验  CN_COUNT 12:", "#define CN_COUNT 12" in src,
      "| 无 lcdTryInit:", "lcdTryInit" not in src,
      "| 无 EVT:", "EVT,LCD" not in src,
      "| 行数:", len(src.splitlines()))

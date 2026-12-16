# L9110 风扇固件补丁（合并进项目1固件 .ino，共 3 个代码块）
# ============================================================
# 位置约定：找到现有 LED/BUZZER 串口命令分发处（收到一行命令做
# String 比较/startsWith 的那段），按下面三块插入。不改协议 v2
# 遥测字段（不往上行 JSON 加 fan 字段），ACK 走 EVENT 行。
# 上电后风扇必须静止，收到命令才动——先空载验证再接扇叶。

# ---------- 块 1：文件顶部（pin 定义区） ----------
#define FAN_HARDWARE_READY  1      // 到货即开：0=所有 FAN:* 回 pending
#define FAN_INA 10                 // 调速（PWM~）
#define FAN_INB 12                 // 方向

void fan_apply(uint8_t duty, bool forward) {
  analogWrite(FAN_INA, duty);
  digitalWrite(FAN_INB, forward ? HIGH : LOW);
}

void fan_stop() {
  analogWrite(FAN_INA, 0);
  digitalWrite(FAN_INB, LOW);
}
# ---------- 块 1 结束 ----------

# ---------- 块 2：setup() 末尾 ----------
#  pinMode(FAN_INA, OUTPUT);
#  pinMode(FAN_INB, OUTPUT);
#  fan_stop();                    // 上电静止
# ---------- 块 2 结束 ----------

# ---------- 块 3：串口命令分发处（与 LED/BUZZER 分支并列） ----------
#  if (cmd.startsWith("FAN:")) {
#    if (!FAN_HARDWARE_READY) {
#      Serial.println("EVENT,FAN,pending");
#      return;
#    }
#    if (cmd == "FAN:ON")   { fan_apply(180, true);  Serial.println("EVENT,FAN,ON"); }
#    else if (cmd == "FAN:OFF") { fan_stop();        Serial.println("EVENT,FAN,OFF"); }
#    else if (cmd.startsWith("FAN:SPEED:")) {
#      int n = constrain(cmd.substring(10).toInt(), 0, 255);
#      if (n == 0) fan_stop(); else fan_apply((uint8_t)n, true);
#      Serial.println("EVENT,FAN,SPEED," + String(n));
#    }
#    return;
#  }
# ---------- 块 3 结束 ----------

# 烧录后空载验收（不接扇叶也行）：
#   1) 上电风扇静止；
#   2) 串口发 FAN:ON   → 风扇转，回 EVENT,FAN,ON；
#   3) 串口发 FAN:SPEED:80 → 变慢，回 EVENT,FAN,SPEED,80；
#   4) 串口发 FAN:OFF  → 停，回 EVENT,FAN,OFF。
# 注意：D10/D12 若与现有外设冲突（LCD/OLED 在 A4/A5 不冲突，
# 核对 DHT/蜂鸣器/LED/激光/继电器占脚），改 FAN_INA/INB 定义
# 并同步告诉我，上位机授权表不用动。

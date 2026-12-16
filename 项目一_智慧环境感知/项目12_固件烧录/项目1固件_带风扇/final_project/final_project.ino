/*
 * 期末项目：基于多传感器融合的智慧环境感知与安全预警系统
 * 主控：Arduino UNO R3
 * 感知：DHT11 温湿度(D4)、光敏 光照(A0)、DS1302 时钟(D3/D5/D6)、MQ-135 空气质量(A1)
 * 输出：LCD1602 I2C(A4/A5)、OLED SSD1306(A2/A3，动画)、有源蜂鸣器(D8)、双色 LED(D9)、继电器(D7)、激光 KY-008(D11)
 * 交互：按键(D2) 短按切页、长按静音
 * 通信：串口 115200，每秒输出一行 JSON 供上位机解析
 *       USB 串口与 D1(TX) 并接，可同时供电脑串口和 WiFi 透传模块使用
 */

#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <DHT.h>
#include <Ds1302.h>
#include "faces.h"

// ---------------- 引脚定义 ----------------
const uint8_t PIN_BUTTON = 2;   // 按键 S
const uint8_t PIN_DHT    = 4;   // DHT11 DATA
const uint8_t PIN_RELAY  = 7;   // 继电器 IN（可选）
const uint8_t PIN_BUZZER = 8;   // 有源蜂鸣器 I/O（低电平触发）
const uint8_t PIN_LED    = 9;   // 双色 LED S（PWM）
const uint8_t PIN_LASER  = 11;  // KY-008 激光发射器 S
const uint8_t PIN_LIGHT  = A0;  // 光敏 AO
const uint8_t PIN_RTC_ENA = 3;  // DS1302 RST/CE
const uint8_t PIN_RTC_CLK = 5;  // DS1302 CLK
const uint8_t PIN_RTC_DAT = 6;  // DS1302 DAT
const uint8_t PIN_AIR     = A1; // MQ-135 AO

// L9110 风扇（2026-12-06 到货新增）：INA=D10 调速(PWM~)，INB=D12 方向
#define FAN_HARDWARE_READY 1
const uint8_t PIN_FAN_INA = 10; // L9110 INA（PWM~）
const uint8_t PIN_FAN_INB = 12; // L9110 INB（方向）
uint8_t fanLevel = 0;
bool fanForward = true;

void fanApply()
{
  if (fanLevel == 0) {
    analogWrite(PIN_FAN_INA, 0);
    digitalWrite(PIN_FAN_INB, LOW);   // 双低 = 停
    return;
  }
  // L9110 正转：INA=PWM 调速，INB 必须拉低（INB=H 会变成刹车/反差，转不起来）
  analogWrite(PIN_FAN_INA, fanLevel);
  digitalWrite(PIN_FAN_INB, LOW);
}

// ---------------- 外设对象 ----------------
#define DHT_TYPE DHT11
DHT dht(PIN_DHT, DHT_TYPE);

#define LCD_COLS 16
#define LCD_ROWS 2
LiquidCrystal_I2C* lcd = nullptr;
uint8_t lcdAddr = 0;

Ds1302 rtc(PIN_RTC_ENA, PIN_RTC_CLK, PIN_RTC_DAT);

// 运行等级（放在函数定义前，避免自动原型找不到类型）
enum Level { LV_NORMAL = 0, LV_NOTICE, LV_WARN, LV_DANGER };

// protocol_v2 告警位掩码（明细，供上位机解释；level 由它派生）
#define AL_T_NOTE   0x0001
#define AL_T_WARN   0x0002
#define AL_T_DANG   0x0004
#define AL_H_NOTE   0x0008
#define AL_H_WARN   0x0010
#define AL_H_DANG   0x0020
#define AL_LIGHT    0x0040
#define AL_A_NOTE   0x0080
#define AL_A_WARN   0x0100
#define AL_A_DANG   0x0200
#define AL_SENSOR   0x0400
#define PROTO_VER   2

// ---------------- 极简 SSD1306 驱动（软件 I2C 快速版：A2=SDA，A3=SCL） ----------------
#define SDA_BIT 2   // A2 = PC2
#define SCL_BIT 3   // A3 = PC3

// 开漏输出：DDR=1 且 PORT=0 时拉低；DDR=0 时由上拉电阻拉高
static inline void sdaLow()  { DDRC |=  _BV(SDA_BIT); }
static inline void sdaHigh() { DDRC &= ~_BV(SDA_BIT); }
static inline void sclLow()  { DDRC |=  _BV(SCL_BIT); }
static inline void sclHigh() { DDRC &= ~_BV(SCL_BIT); }

void oledStart()
{
  sdaHigh(); sclHigh(); __builtin_avr_delay_cycles(30);
  sdaLow();  __builtin_avr_delay_cycles(30);
  sclLow();  __builtin_avr_delay_cycles(30);
}

void oledStop()
{
  sdaLow();  __builtin_avr_delay_cycles(12);
  sclHigh(); __builtin_avr_delay_cycles(30);
  sdaHigh(); __builtin_avr_delay_cycles(30);
}

void oledByte(uint8_t b)
{
  for (uint8_t i = 0; i < 8; i++) {
    sclLow();
    if (b & 0x80) sdaHigh(); else sdaLow();
    b <<= 1;
    __builtin_avr_delay_cycles(10);
    sclHigh();
    __builtin_avr_delay_cycles(40);
  }
  // 第 9 个时钟：释放 SDA，忽略 ACK
  sclLow(); sdaHigh();
  __builtin_avr_delay_cycles(10);
  sclHigh();
  __builtin_avr_delay_cycles(30);
  sclLow();
}

void oledCmd(uint8_t c)
{
  oledStart(); oledByte(0x78); oledByte(0x00); oledByte(c); oledStop();
}

void oledInit()
{
  // 总线恢复：若从机上次被中断卡住 SDA，用 9 个时钟放行
  for (uint8_t i = 0; i < 9; i++) {
    sclLow();  __builtin_avr_delay_cycles(30);
    sclHigh(); __builtin_avr_delay_cycles(30);
  }
  sdaLow();  __builtin_avr_delay_cycles(12);
  sclHigh(); __builtin_avr_delay_cycles(30);
  sdaHigh();
  delay(150);

  static const uint8_t initSeq[] PROGMEM = {
    0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40,
    0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x12,
    0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0x2E, 0xAF
  };
  for (uint8_t i = 0; i < sizeof(initSeq); i++) oledCmd(pgm_read_byte(&initSeq[i]));
  delay(5);
  oledCmd(0xAF);   // 再补一次开屏，防止偶发丢命令
}

bool oledOk = false;

// OLED 表情帧（Sylvie）
const uint8_t* FRAMES[7] = {FACE_NORMAL, FACE_SMILE, FACE_GIGGLE, FACE_SURPRISED, FACE_ALERT,
                            FACE_CLOSED_NORMAL, FACE_CLOSED_SMILE};
#define FRAME_NORMAL        0
#define FRAME_SMILE         1
#define FRAME_GIGGLE        2
#define FRAME_SURPRISED     3
#define FRAME_ALERT         4
#define FRAME_CLOSED_NORMAL 5
#define FRAME_CLOSED_SMILE  6
uint8_t oledFrame = 255;
unsigned long actionAt = 0;
unsigned long actionUntil = 0;
uint8_t actionFrame = 0;

// ---------------- 阈值参数 ----------------
const float T_NOTICE = 30.0, T_WARN = 35.0, T_DANGER = 40.0;  // 温度阈值 ℃
const float H_NOTICE = 65.0, H_WARN = 70.0, H_DANGER = 75.0;  // 湿度阈值 %（75 为危险）
const int   LIGHT_DARK = 700;                                 // 大于该值判为暗
const int   A_NOTICE = 500, A_WARN = 700, A_DANGER = 900;     // MQ-135 空气质量阈值（可按实测调）
const unsigned long SENSOR_INTERVAL  = 2000;                  // 传感器周期
const unsigned long LIGHT_INTERVAL   = 100;                   // 光照采样周期
const unsigned long AIR_INTERVAL     = 1000;                  // 空气质量采样周期
const unsigned long DISPLAY_INTERVAL = 500;                   // 屏幕刷新周期
const unsigned long JSON_INTERVAL    = 1000;                  // 串口上报周期

// ---------------- 运行状态 ----------------
const char* LEVEL_EN[4] = {"NORMAL", "NOTICE", "WARN", "DANGER"};

float temperature = NAN;
float humidity = NAN;
int lightValue = 0;
int airValue = 0;
bool sensorError = false;
bool mute = false;
bool relayOn = false;
bool lcdOk = false;
char shownL1[20] = {0};
char shownL2[20] = {0};
Level level = LV_NORMAL;
uint16_t alarms = 0;      // protocol_v2 告警位掩码
uint16_t seqNo = 0;       // protocol_v2 快照序号（上位机据此判新旧）
uint8_t page = 0;

unsigned long lastSensorMs = 0;
unsigned long lastLightMs = 0;
unsigned long lastAirMs = 0;
unsigned long lastDisplayMs = 0;
unsigned long lastJsonMs = 0;
unsigned long bootMs = 0;

// 光照滑动平均
int lightBuf[3] = {0, 0, 0};
uint8_t lightIdx = 0;

// 按键
bool lastBtn = HIGH;
unsigned long btnDownMs = 0;
bool longPressDone = false;

// 事件跟踪
Level prevLevel = LV_NORMAL;
bool prevSensorError = false;

// ---------------- OLED HUD：顶部状态栏 + 底部滚动字幕 ----------------
#define CN_COUNT 12

// 16x16 中文点阵（宋体 16px）：此作品献给最帅的老师
static const uint8_t CN_GLYPHS[12][32] PROGMEM = {
  {0x04,0x40,0x04,0x40,0x04,0x40,0x24,0x44,0x24,0x48,0x27,0x50,0x24,0x60,0x24,0x40,0x24,0x40,0x24,0x40,0x24,0x40,0x24,0x42,0x2F,0x42,0xF0,0x42,0x40,0x3E,0x00,0x00},
  {0x09,0x00,0x09,0x00,0x09,0x00,0x11,0xFE,0x12,0x80,0x32,0x80,0x34,0x80,0x50,0xF8,0x90,0x80,0x10,0x80,0x10,0x80,0x10,0xFC,0x10,0x80,0x10,0x80,0x10,0x80,0x10,0x80},
  {0x00,0x00,0x1F,0xF0,0x10,0x10,0x10,0x10,0x10,0x10,0x10,0x10,0x1F,0xF0,0x00,0x00,0x00,0x00,0x7C,0x7C,0x44,0x44,0x44,0x44,0x44,0x44,0x44,0x44,0x7C,0x7C,0x44,0x44},
  {0x08,0x10,0x08,0x14,0xFF,0x92,0x08,0x12,0x08,0x10,0x7F,0x7E,0x41,0x10,0x55,0x10,0x49,0x10,0x5D,0x10,0x49,0x28,0x7F,0x28,0x49,0x28,0x49,0x44,0x45,0x44,0x42,0x82},
  {0x10,0x40,0x10,0x40,0x20,0xA0,0x21,0x10,0x4A,0x08,0xF4,0x06,0x13,0xF8,0x20,0x00,0x40,0x00,0xFB,0xF8,0x42,0x08,0x02,0x08,0x1A,0x08,0xE2,0x08,0x43,0xF8,0x02,0x08},
  {0x1F,0xF0,0x10,0x10,0x1F,0xF0,0x10,0x10,0x1F,0xF0,0x00,0x00,0xFF,0xFE,0x22,0x00,0x3E,0xF8,0x22,0x88,0x3E,0x90,0x22,0x50,0x2F,0x20,0xF2,0x50,0x42,0x88,0x03,0x06},
  {0x08,0x20,0x08,0x20,0x48,0x20,0x48,0x20,0x49,0xFC,0x49,0x24,0x49,0x24,0x49,0x24,0x49,0x24,0x49,0x24,0x49,0x24,0x09,0x34,0x11,0x28,0x10,0x20,0x20,0x20,0x40,0x20},
  {0x10,0x40,0x10,0x40,0x20,0x40,0x7E,0x7C,0x42,0x84,0x42,0x84,0x43,0x04,0x42,0x44,0x7E,0x24,0x42,0x24,0x42,0x04,0x42,0x04,0x42,0x04,0x7E,0x04,0x42,0x28,0x00,0x10},
  {0x02,0x00,0x02,0x08,0x3F,0xD0,0x02,0x20,0x02,0x40,0xFF,0xFE,0x01,0x00,0x02,0x00,0x0C,0x10,0x18,0xE0,0x2F,0x00,0x48,0x08,0x88,0x08,0x08,0x08,0x07,0xF8,0x00,0x00},
  {0x08,0x00,0x0B,0xFE,0x48,0x20,0x48,0x20,0x48,0x20,0x49,0xFC,0x49,0x24,0x49,0x24,0x49,0x24,0x49,0x24,0x49,0x24,0x09,0x34,0x11,0x28,0x10,0x20,0x20,0x20,0x40,0x20},
  {0x01,0x00,0x00,0x80,0x3F,0xFE,0x20,0x80,0x2F,0xF8,0x20,0x88,0x3F,0xFE,0x20,0x88,0x2F,0xF8,0x20,0x80,0x2F,0xF8,0x28,0x08,0x48,0x08,0x48,0x08,0x8F,0xF8,0x08,0x08},
  {0x3F,0xF0,0x06,0x60,0x01,0x80,0x3F,0xF8,0x21,0x08,0x3F,0xF8,0x21,0x08,0x3F,0xF8,0x21,0x08,0x22,0x08,0x02,0x00,0x7F,0xF8,0x04,0x08,0x08,0x08,0x10,0x50,0x60,0x20},
};

// 16x16 状态字模：环境正常异
static const uint8_t STS_GLYPHS[5][32] PROGMEM = {
  {0x00,0x00,0x00,0x00,0xFD,0xFE,0x10,0x10,0x10,0x10,0x10,0x20,0x10,0x20,0x7C,0x68,0x10,0xA4,0x11,0x22,0x12,0x22,0x10,0x20,0x1C,0x20,0xE0,0x20,0x40,0x20,0x00,0x20},
  {0x20,0x80,0x20,0x40,0x23,0xF8,0x21,0x10,0xF8,0xA0,0x27,0xFE,0x20,0x00,0x23,0xF8,0x22,0x08,0x23,0xF8,0x22,0x08,0x3B,0xF8,0xE1,0x20,0x41,0x22,0x02,0x22,0x0C,0x1E},
  {0x00,0x00,0x7F,0xFC,0x01,0x00,0x01,0x00,0x01,0x00,0x01,0x00,0x11,0x00,0x11,0xF8,0x11,0x00,0x11,0x00,0x11,0x00,0x11,0x00,0x11,0x00,0x11,0x00,0xFF,0xFE,0x00,0x00},
  {0x01,0x00,0x11,0x10,0x09,0x20,0x7F,0xFE,0x40,0x02,0x9F,0xF4,0x10,0x10,0x1F,0xF0,0x01,0x00,0x3F,0xF8,0x21,0x08,0x21,0x08,0x21,0x28,0x21,0x10,0x01,0x00,0x01,0x00},
  {0x00,0x00,0x3F,0xF0,0x20,0x10,0x20,0x10,0x3F,0xF0,0x20,0x04,0x20,0x04,0x1F,0xFC,0x00,0x00,0x08,0x20,0x08,0x20,0xFF,0xFE,0x08,0x20,0x10,0x20,0x20,0x20,0x40,0x20},
};

static uint8_t hudSide[8][16];   // 右侧 16 列（x=112..127）
static uint16_t tickOff = 0;
static unsigned long lastBotMs = 0;
static uint8_t hudLeft[8][16];   // 左侧 16 列（x=0..15）
static bool envAbnormal = false;

// 动画状态
static uint8_t lastSentFrame = 255;
static int8_t lastSentDx = 99;
static uint8_t lastSentDy = 99;
static bool lastSentInv = false;
static bool blinkOn = false;
static unsigned long blinkUntil = 0, nextBlink = 0;
static unsigned long bobAt = 0;
static bool bobDown = false;
static unsigned long pulseUntil = 0;
static Level lastShownLevel = LV_NORMAL;

// 按键反馈：临时表情（仅正常状态下）
void oledReact(uint8_t f, uint16_t ms)
{
  if (level != LV_NORMAL || sensorError) return;
  unsigned long now = millis();
  actionFrame = f;
  actionUntil = now + ms;
  actionAt = actionUntil + 120;
}

// 右侧竖排中文：16x16 字模，向上滚动
static void hudComposeSide()
{
  memset(hudSide, 0, sizeof(hudSide));
  for (uint8_t i = 0; i < CN_COUNT; i++) {
    int16_t gy0 = 64 - (int16_t)tickOff + (int16_t)i * 16;
    if (gy0 >= 64 || gy0 <= -16) continue;
    const uint8_t* g = CN_GLYPHS[i];
    for (uint8_t row = 0; row < 16; row++) {
      int16_t y = gy0 + row;
      if (y < 0 || y >= 64) continue;
      uint8_t hi = pgm_read_byte(&g[row * 2]);
      uint8_t lo = pgm_read_byte(&g[row * 2 + 1]);
      uint8_t* dst = hudSide[y >> 3];
      uint8_t bit = y & 7;
      for (uint8_t c = 0; c < 16; c++) {
        uint8_t on = (c < 8) ? ((hi >> (7 - c)) & 1) : ((lo >> (15 - c)) & 1);
        if (on) dst[c] |= (1 << bit);
      }
    }
  }
}

// 发送右侧 16 列
static void oledSendSide(bool inv)
{
  for (uint8_t page = 0; page < 8; page++) {
    oledCmd(0xB0 | page);
    oledCmd(0x00 | (112 & 0x0F));
    oledCmd(0x10 | (112 >> 4));
    oledStart();
    oledByte(0x78);
    oledByte(0x40);
    for (uint8_t c = 0; c < 16; c++) {
      uint8_t b = hudSide[page][c];
      if (inv) b ^= 0xFF;
      oledByte(b);
    }
    oledStop();
  }
}

// 合成左侧状态列：环境正常 / 环境异常
static void hudComposeLeft()
{
  memset(hudLeft, 0, sizeof(hudLeft));
  uint8_t seq[4] = {0, 1, (uint8_t)(envAbnormal ? 4 : 2), 3};  // 环 境 [正|异] 常
  for (uint8_t i = 0; i < 4; i++) {
    const uint8_t* g = STS_GLYPHS[seq[i]];
    int16_t gy0 = (int16_t)i * 16;
    for (uint8_t row = 0; row < 16; row++) {
      int16_t y = gy0 + row;
      uint8_t hi = pgm_read_byte(&g[row * 2]);
      uint8_t lo = pgm_read_byte(&g[row * 2 + 1]);
      uint8_t* dst = hudLeft[y >> 3];
      uint8_t bit = y & 7;
      for (uint8_t c = 0; c < 16; c++) {
        uint8_t on = (c < 8) ? ((hi >> (7 - c)) & 1) : ((lo >> (15 - c)) & 1);
        if (on) dst[c] |= (1 << bit);
      }
    }
  }
}

// 发送左侧 16 列
static void oledSendLeft(bool inv)
{
  for (uint8_t page = 0; page < 8; page++) {
    oledCmd(0xB0 | page);
    oledCmd(0x00);
    oledCmd(0x10);
    oledStart();
    oledByte(0x78);
    oledByte(0x40);
    for (uint8_t c = 0; c < 16; c++) {
      uint8_t b = hudLeft[page][c];
      if (inv) b ^= 0xFF;
      oledByte(b);
    }
    oledStop();
  }
}

// 发送表情（列 0~111），支持水平/垂直位移与反色
static void oledShowComposed(const uint8_t* frame, int8_t dx, uint8_t dy, bool inv)
{
  for (uint8_t page = 0; page < 8; page++) {
    oledCmd(0xB0 | page);
    oledCmd(0x00 | (16 & 0x0F));
    oledCmd(0x10 | (16 >> 4));
    oledStart();
    oledByte(0x78);
    oledByte(0x40);
    for (uint8_t x = 16; x < 112; x++) {
      int16_t sx = (int16_t)x - dx;
      uint8_t b = 0;
      if (sx >= 0 && sx < 128) {
        uint8_t cur = pgm_read_byte(frame + page * 128 + sx);
        if (dy) {
          uint8_t prev = (page > 0) ? pgm_read_byte(frame + (page - 1) * 128 + sx) : 0;
          b = (uint8_t)((cur << 1) | (prev >> 7));
        } else {
          b = cur;
        }
      }
      if (inv) b ^= 0xFF;
      oledByte(b);
    }
    oledStop();
  }
}

// 动画：眨眼 / 呼吸 / 危险抖动+反色 / 等级切换闪白 / 竖排弹幕
void updateOLEDAnim()
{
  if (!oledOk) return;
  unsigned long now = millis();

  if (level != lastShownLevel) { lastShownLevel = level; pulseUntil = now + 90; }

  uint8_t base = (oledFrame < 5) ? oledFrame : FRAME_NORMAL;
  if (blinkOn && now >= blinkUntil) blinkOn = false;
  if (!blinkOn && now >= nextBlink && (base == FRAME_NORMAL || base == FRAME_SMILE)) {
    blinkOn = true;
    blinkUntil = now + 120;
    nextBlink = now + 2400 + (now % 2600);
  }
  uint8_t shown = base;
  if (blinkOn) shown = (base == FRAME_NORMAL) ? FRAME_CLOSED_NORMAL : FRAME_CLOSED_SMILE;

  if ((int32_t)(now - bobAt) >= 0) {
    bobAt = now + 1100;
    bobDown = !bobDown;
  }
  uint8_t dy = bobDown ? 1 : 0;

  int8_t dx = 0;
  bool inv = false;
  if (level == LV_DANGER) {
    dx = ((now / 150) % 2) ? 1 : -1;
    inv = ((now / 400) % 2 == 0);
  }
  if ((int32_t)(now - pulseUntil) < 0) inv = true;

  bool abn = (level != LV_NORMAL) || sensorError;
  if (abn != envAbnormal) { envAbnormal = abn; hudComposeLeft(); oledSendLeft(inv); }

  if (shown != lastSentFrame || dx != lastSentDx || dy != lastSentDy || inv != lastSentInv) {
    oledShowComposed(FRAMES[shown], dx, dy, inv);
    oledSendLeft(inv);
    lastSentFrame = shown; lastSentDx = dx; lastSentDy = dy; lastSentInv = inv;
  }

  if (now - lastBotMs >= 50) {
    lastBotMs = now;
    tickOff++;
    uint16_t span = CN_COUNT * 16 + 64;
    if (tickOff >= span) tickOff = 0;
    hudComposeSide();
    oledSendSide(inv);
  }
}

// ---------------- 初始化 ----------------
// RTC 初始化：首次使用（无备份电池/未设置）时用编译时间写入
void rtcInit()
{
  rtc.init();
  if (rtc.isHalted()) rtc.start();

  Ds1302::DateTime now;
  rtc.getDateTime(&now);
  bool valid = (now.month >= 1 && now.month <= 12 && now.day >= 1 && now.day <= 31);

  if (!valid) {
    static const char monNames[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    char m[4] = {__DATE__[0], __DATE__[1], __DATE__[2], 0};
    const char* p = strstr(monNames, m);

    Ds1302::DateTime nd;
    nd.year   = (uint8_t)(atoi(__DATE__ + 7) % 100);
    nd.month  = p ? (uint8_t)((p - monNames) / 3 + 1) : 1;
    nd.day    = (uint8_t)atoi(__DATE__ + 4);
    nd.hour   = (uint8_t)atoi(__TIME__);
    nd.minute = (uint8_t)atoi(__TIME__ + 3);
    nd.second = (uint8_t)atoi(__TIME__ + 6);
    nd.dow    = 1;
    rtc.setDateTime(&nd);
  }
}

void setup()
{
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_LASER, OUTPUT);
  pinMode(PIN_FAN_INA, OUTPUT);   // L9110 风扇
  pinMode(PIN_FAN_INB, OUTPUT);

  digitalWrite(PIN_BUZZER, HIGH);   // 上电先关蜂鸣器
  digitalWrite(PIN_RELAY, HIGH);    // 继电器低电平吸合，先断开
  analogWrite(PIN_LED, 0);
  digitalWrite(PIN_LASER, LOW);   // 激光先关
  fanApply();                     // 上电风扇静止

  Serial.begin(115200);  // 与 WiFi 透传模块波特率一致
  dht.begin();
  rtcInit();

  Wire.begin();
  Wire.setWireTimeout(3000, true);  // I2C 超时保护，接线异常时不卡死

  // 自动识别 LCD1602 的 I2C 地址（0x27 或 0x3F）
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
  }

  // OLED：软件 I2C（A3=SCL, A2=SDA），显示机器人表情
  oledInit();
  oledOk = true;
  oledFrame = FRAME_NORMAL;
  envAbnormal = (level != LV_NORMAL) || sensorError;
  hudComposeLeft();
  delay(200);

  bootMs = millis();
  lastSensorMs = millis() - SENSOR_INTERVAL;  // 上电立即采一次
}

// ---------------- 主循环 ----------------
void loop()
{
  pollSerial();
  readButton();
  readSensors();
  computeLevel();
  updateOutputs();
  updateDisplay();
  updateOLED();
  updateOLEDAnim();
  printJson();
  printEvents();
}

// ---------------- 下行命令（protocol_v2，固定数组 + strncmp，禁用 String） ----------------
bool ledManual = false;
uint8_t ledManualLevel = 0;
bool buzzerManual = false;
unsigned long buzzerManualUntil = 0;
unsigned long buzzerLastManualMs = 0;
// N 次模式音（非阻塞状态机）
bool patActive = false;
uint8_t patRemain = 0;
uint16_t patOnMs = 150, patOffMs = 200;
bool patPhaseOn = false;
unsigned long patPhaseUntil = 0;
unsigned long patDeadline = 0;
unsigned long patLastStartMs = 0;

void sendAck(const char* k, const char* v)
{
  Serial.print(F("ACK,"));
  Serial.print(k);
  Serial.print('=');
  Serial.println(v);
}

void sendErr(const char* code)
{
  Serial.print(F("ERR,"));
  Serial.println(code);
}

// 蜂鸣器手动音（单次或 N 次模式）是否仍在响
bool manualBeepActive(unsigned long now)
{
  if (buzzerManual && now >= buzzerManualUntil) buzzerManual = false;

  if (patActive) {
    if (now >= patDeadline) {            // 硬上限兜底
      patActive = false;
      patRemain = 0;
      patPhaseOn = false;
    } else if (now >= patPhaseUntil) {
      if (patPhaseOn) {                  // 响完一段，进入静音
        patPhaseOn = false;
        patPhaseUntil = now + patOffMs;
        if (patRemain) patRemain--;
      } else if (patRemain == 0) {       // 静音结束且无剩余 → 结束
        patActive = false;
      } else {                           // 继续下一段
        patPhaseOn = true;
        patPhaseUntil = now + patOnMs;
      }
    }
  }
  return buzzerManual || (patActive && patPhaseOn);
}

void startPattern(uint8_t count, uint16_t onMs, uint16_t offMs, unsigned long now)
{
  if (count == 0) count = 1;
  if (onMs < 30) onMs = 30;
  if (offMs < 30) offMs = 30;
  patRemain = count;
  patOnMs = onMs;
  patOffMs = offMs;
  patPhaseOn = true;
  patPhaseUntil = now + onMs;
  patDeadline = now + (unsigned long)count * ((unsigned long)onMs + offMs) + 60;
  if (patDeadline - now > 5000UL) patDeadline = now + 5000UL;   // 总时长硬限制 5s
  patActive = true;
  patLastStartMs = now;
}

void handleCommand(char* cmd)
{
  for (char* p = cmd; *p; ++p) if (*p >= 'a' && *p <= 'z') *p -= 32;
  char b[8];

  if (!strncmp(cmd, "LED_BRIGHT:", 11)) {
    int v = atoi(cmd + 11);
    if (v < 0) v = 0;
    if (v > 255) v = 255;
    ledManual = true;
    ledManualLevel = (uint8_t)v;
    snprintf(b, sizeof(b), "%d", v);
    sendAck("LED_BRIGHT", b);
    return;
  }
  if (!strncmp(cmd, "LED:", 4)) {
    int v = atoi(cmd + 4);
    ledManual = true;
    ledManualLevel = v ? 200 : 0;
    sendAck("LED", v ? "1" : "0");
    return;
  }
  if (!strncmp(cmd, "FAN:", 4)) {
#if !FAN_HARDWARE_READY
    sendErr("fan_pending");
    return;
#else
    if (!strcmp(cmd, "FAN:ON")) {
      fanLevel = 180;
      fanApply();
      sendAck("FAN", "ON");
      return;
    }
    if (!strcmp(cmd, "FAN:OFF")) {
      // 告警中散热优先：不许关
      if (!mute && level >= LV_WARN) { sendErr("alarm_active"); return; }
      fanLevel = 0;
      fanApply();
      sendAck("FAN", "OFF");
      return;
    }
    if (!strncmp(cmd, "FAN:SPEED:", 10)) {
      int v = atoi(cmd + 10);
      if (v < 0) v = 0;
      if (v > 255) v = 255;
      fanLevel = (uint8_t)v;
      fanApply();
      snprintf(b, sizeof(b), "%d", v);
      sendAck("FAN_SPEED", b);
      return;
    }
    sendErr("bad_cmd");
    return;
#endif
  }
  if (!strncmp(cmd, "BUZZER_PATTERN:", 15)) {
    unsigned long now = millis();
    if (!mute && level >= LV_WARN) { sendErr("alarm_active"); return; }
    // 两次模式音间隔 ≥5s（不受单次 BEEP 冷却影响，但保留自己的节流）
    if (patLastStartMs && now - patLastStartMs < 5000UL) { sendErr("too_frequent"); return; }
    char* p = cmd + 15;
    int cnt = atoi(p);
    int onMs = 150, offMs = 200;
    char* q = strchr(p, ':');
    if (q) { onMs = atoi(q + 1); q = strchr(q + 1, ':'); if (q) offMs = atoi(q + 1); }
    if (cnt <= 0) cnt = 1;
    if (cnt > 10) cnt = 10;
    if (onMs <= 0) onMs = 150;
    if (onMs > 1000) onMs = 1000;
    if (offMs <= 0) offMs = 200;
    if (offMs > 1500) offMs = 1500;
    buzzerManual = false;
    startPattern((uint8_t)cnt, (uint16_t)onMs, (uint16_t)offMs, now);
    snprintf(b, sizeof(b), "%d", cnt);
    sendAck("BUZZER_PATTERN", b);
    return;
  }
  if (!strncmp(cmd, "BUZZER_BEEP:", 12)) {
    unsigned long now = millis();
    if (!mute && level >= LV_WARN) { sendErr("alarm_active"); return; }
    if (buzzerLastManualMs && now - buzzerLastManualMs < 5000) { sendErr("too_frequent"); return; }
    int ms = atoi(cmd + 12);
    if (ms <= 0) ms = 200;
    if (ms > 3000) ms = 3000;
    buzzerManual = true;
    buzzerManualUntil = now + ms;
    buzzerLastManualMs = now;
    snprintf(b, sizeof(b), "%d", ms);
    sendAck("BUZZER_BEEP", b);
    return;
  }
  if (!strcmp(cmd, "BUZZER_OFF")) {
    // 真实告警优先，只能关手动测试音
    if (!mute && level >= LV_WARN) { sendErr("alarm_active"); return; }
    buzzerManual = false;
    patActive = false;
    patRemain = 0;
    patPhaseOn = false;
    sendAck("BUZZER_OFF", "1");
    return;
  }
  if (!strcmp(cmd, "AUTO")) {
    ledManual = false;
    buzzerManual = false;
    sendAck("AUTO", "1");
    return;
  }
  sendErr("unknown");
}

void pollSerial()
{
  static char buf[40];
  static uint8_t n = 0;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (n) { buf[n] = 0; handleCommand(buf); n = 0; }
    } else if (n < sizeof(buf) - 1) {
      buf[n++] = c;
    }
  }
}

// 按键：短按切页，长按 0.8s 切换静音
void readButton()
{
  bool cur = digitalRead(PIN_BUTTON);

  if (cur == LOW && lastBtn == HIGH) {        // 按下
    btnDownMs = millis();
    longPressDone = false;
  }

  if (cur == LOW && !longPressDone && millis() - btnDownMs >= 800) {
    longPressDone = true;
    mute = !mute;
    if (mute) {
      digitalWrite(PIN_BUZZER, HIGH);         // 立即停声
    }
    oledReact(FRAME_GIGGLE, 400);             // OLED 大笑回应
  }

  if (cur == HIGH && lastBtn == LOW) {        // 松开
    if (!longPressDone) {
      page = (page + 1) % 4;
      lastDisplayMs = 0;                      // 立即刷新页面
      oledReact(FRAME_SMILE, 300);            // OLED 微笑回应
    }
  }

  lastBtn = cur;
}

// 传感器：DHT11 每 2s 读一次，光敏每 200ms 采样并滑动平均
void readSensors()
{
  unsigned long now = millis();

  if (now - lastSensorMs >= SENSOR_INTERVAL) {
    lastSensorMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (isnan(t) || isnan(h)) {
      sensorError = true;
    } else {
      sensorError = false;
      temperature = t;
      humidity = h;
    }
  }

  if (now - lastLightMs >= LIGHT_INTERVAL) {
    lastLightMs = now;
    lightBuf[lightIdx] = analogRead(PIN_LIGHT);
    lightIdx = (lightIdx + 1) % 3;
    long sum = 0;
    for (uint8_t i = 0; i < 3; i++) sum += lightBuf[i];
    lightValue = sum / 3;
  }

  if (now - lastAirMs >= AIR_INTERVAL) {
    lastAirMs = now;
    airValue = analogRead(PIN_AIR);
  }
}

// 环境等级：由 alarms 位掩码派生，保证聚合与明细一致（protocol_v2）
Level levelFromAlarms(uint16_t a)
{
  if (a & AL_SENSOR) return LV_WARN;
  Level l = LV_NORMAL;
  if (a & (AL_T_NOTE | AL_H_NOTE | AL_A_NOTE)) l = LV_NOTICE;
  if (a & (AL_T_WARN | AL_H_WARN | AL_A_WARN)) l = LV_WARN;
  if (a & (AL_T_DANG | AL_H_DANG | AL_A_DANG | AL_LIGHT)) l = LV_DANGER;
  return l;
}

// 告警明细：位掩码，禁用 String
uint16_t buildAlarms()
{
  uint16_t a = 0;
  if (sensorError) a |= AL_SENSOR;
  if (temperature >= T_NOTICE) a |= AL_T_NOTE;
  if (temperature >= T_WARN)   a |= AL_T_WARN;
  if (temperature >= T_DANGER) a |= AL_T_DANG;
  if (humidity >= H_NOTICE) a |= AL_H_NOTE;
  if (humidity >= H_WARN)   a |= AL_H_WARN;
  if (humidity >= H_DANGER) a |= AL_H_DANG;
  if (lightValue >= LIGHT_DARK) a |= AL_LIGHT;
  // MQ-135 预热 1 分钟后参与
  if (millis() - bootMs > 60000) {
    if (airValue >= A_NOTICE) a |= AL_A_NOTE;
    if (airValue >= A_WARN)   a |= AL_A_WARN;
    if (airValue >= A_DANGER) a |= AL_A_DANG;
  }
  return a;
}

void computeLevel()
{
  alarms = buildAlarms();
  level = levelFromAlarms(alarms);
}

// 声光与继电器输出（全部非阻塞）
void updateOutputs()
{
  unsigned long now = millis();

  // 双色 LED：手动优先，否则正常灭/注意常亮/警告慢闪/危险快闪
  bool ledOn = false;
  if (level == LV_NOTICE) {
    ledOn = true;
  } else if (level == LV_WARN) {
    ledOn = ((now / 500) % 2 == 0);
  } else if (level == LV_DANGER) {
    ledOn = ((now / 200) % 2 == 0);
  }
  if (ledManual && level < LV_WARN) analogWrite(PIN_LED, ledManualLevel);
  else analogWrite(PIN_LED, ledOn ? 200 : 0);

  // 蜂鸣器：手动测试音优先；否则告警优先（注意不响，警告每2s响200ms，危险每600ms响120ms）
  bool beep = false;
  if (manualBeepActive(now)) {
    beep = true;
  } else if (!mute) {
    if (level == LV_WARN)        beep = ((now % 2000) < 200);
    else if (level == LV_DANGER) beep = ((now % 600) < 120);
  }
  digitalWrite(PIN_BUZZER, beep ? LOW : HIGH);

  // 继电器（通风）：达到警告阈值吸合，回差 2℃/2% 避免临界抖动
  bool relayWant = (temperature >= T_WARN || humidity >= H_WARN);
  if (relayOn) {
    relayWant = (temperature >= T_WARN - 2.0 || humidity >= H_WARN - 2.0);
  }
  relayOn = !sensorError && relayWant;
  digitalWrite(PIN_RELAY, relayOn ? LOW : HIGH);

  // KY-008 激光：控制代码已删除，硬件保留，物理默认关（仅 setup 里置低一次）
}

// 串口 JSON：上位机按行解析
void printJson()
{
  unsigned long now = millis();
  if (now - lastJsonMs < JSON_INTERVAL) return;
  lastJsonMs = now;

  // 温度/湿度用整数×10 拼接，避免浮点 printf 占用 Flash（保留 t/h 字段格式不变）
  int t10 = (int)(temperature * 10 + 0.5);
  int h10 = (int)(humidity * 10 + 0.5);
  if (t10 < 0) t10 = 0;
  if (h10 < 0) h10 = 0;
  Serial.print(F("{\"t\":"));
  Serial.print(t10 / 10);
  Serial.print('.');
  Serial.print(t10 % 10);
  Serial.print(F(",\"h\":"));
  Serial.print(h10 / 10);
  Serial.print('.');
  Serial.print(h10 % 10);
  Serial.print(F(",\"light\":"));
  Serial.print(lightValue);
  Serial.print(F(",\"dark\":"));
  Serial.print(lightValue > LIGHT_DARK ? 1 : 0);
  Serial.print(F(",\"air\":"));
  Serial.print(airValue);
  Serial.print(F(",\"level\":"));
  Serial.print((int)level);
  Serial.print(F(",\"mute\":"));
  Serial.print(mute ? 1 : 0);
  Serial.print(F(",\"relay\":"));
  Serial.print(relayOn ? 1 : 0);
  Serial.print(F(",\"alarms\":"));
  Serial.print(alarms);
  Serial.print(F(",\"seq\":"));
  Serial.print(seqNo++);
  Serial.print(F(",\"ver\":"));
  Serial.print(PROTO_VER);
  Serial.print(F(",\"up\":"));
  Serial.print((now - bootMs) / 1000);
  Serial.println(F("}"));
}

// 事件日志：状态变化时输出一行文本（上位机忽略非 JSON 行）
void printEvents()
{
  if (level != prevLevel) {
    Serial.print(F("EVENT level -> "));
    Serial.println(LEVEL_EN[level]);
    prevLevel = level;
  }
  if (sensorError != prevSensorError) {
    Serial.println(sensorError ? F("EVENT sensor error") : F("EVENT sensor recovered"));
    prevSensorError = sensorError;
  }
}

// LCD1602 两页显示（16x2，手动补空格清行）
void lcdLine(uint8_t row, const char* s)
{
  lcd->setCursor(0, row);
  uint8_t n = 0;
  for (; s[n] && n < LCD_COLS; n++) lcd->print(s[n]);
  for (; n < LCD_COLS; n++) lcd->print(' ');
}

void updateDisplay()
{
  if (!lcdOk) return;
  unsigned long now = millis();
  if (now - lastDisplayMs < DISPLAY_INTERVAL) return;
  lastDisplayMs = now;

  char l1[20];
  char l2[20];

  if (page == 0) {
    // 环境页（AVR 的 snprintf 不支持 %f，用 dtostrf 转字符串）
    if (sensorError) {
      snprintf(l1, sizeof(l1), "T:--.-C H:--.-%%");
    } else {
      char ts[10], hs[10];
      dtostrf(temperature, 4, 1, ts);
      dtostrf(humidity, 4, 1, hs);
      snprintf(l1, sizeof(l1), "T:%sC H:%s%%", ts, hs);
    }
    snprintf(l2, sizeof(l2), "L:%d %s", lightValue, LEVEL_EN[level]);
  } else if (page == 1) {
    // 系统页
    snprintf(l1, sizeof(l1), "UP:%lus R:%s", (now - bootMs) / 1000, relayOn ? "ON" : "OFF");
    snprintf(l2, sizeof(l2), "S:%s M:%s", sensorError ? "ERR" : "OK", mute ? "ON" : "OFF");
  } else if (page == 2) {
    // 时钟页
    Ds1302::DateTime dt;
    rtc.getDateTime(&dt);
    if (dt.month < 1 || dt.month > 12 || dt.day < 1 || dt.day > 31) {
      snprintf(l1, sizeof(l1), "RTC NO DATA");
      snprintf(l2, sizeof(l2), "");
    } else {
      snprintf(l1, sizeof(l1), "20%02u-%02u-%02u", dt.year, dt.month, dt.day);
      snprintf(l2, sizeof(l2), "%02u:%02u:%02u", dt.hour, dt.minute, dt.second);
    }
  } else {
    // 空气质量页
    snprintf(l1, sizeof(l1), "AIR Q:%d", airValue);
    const char* st = (airValue >= A_DANGER) ? "BAD" :
                     (airValue >= A_WARN)   ? "POOR" :
                     (airValue >= A_NOTICE) ? "FAIR" : "GOOD";
    snprintf(l2, sizeof(l2), "STATUS:%s", st);
  }

  if (strcmp(l1, shownL1) != 0) {
    lcdLine(0, l1);
    strcpy(shownL1, l1);
  }
  if (strcmp(l2, shownL2) != 0) {
    lcdLine(1, l2);
    strcpy(shownL2, l2);
  }
}

// 画一只眼睛（白圆角矩形 + 黑瞳孔）

// OLED 表情：按等级切表情，正常时随机眨眼/单眼/大笑/犯困
void updateOLED()
{
  if (!oledOk) return;
  unsigned long now = millis();

  uint8_t f;
  if (level == LV_DANGER) {
    f = FRAME_ALERT;                        // 危险：惊讶 + !!
  } else if (sensorError) {
    f = FRAME_SURPRISED;                    // 传感器异常
  } else if (level == LV_WARN) {
    f = FRAME_SURPRISED;                    // 警告：惊讶（不带 !!）
  } else {
    if (actionFrame && now >= actionUntil) {
      actionFrame = 0;
      actionAt = now + 120 + (now % 280);
    }
    if (!actionFrame && now >= actionAt) {
      uint8_t r = (uint8_t)((now / 17) % 100);
      if (r < 55) { actionFrame = FRAME_SMILE;  actionUntil = now + 600; }
      else        { actionFrame = FRAME_GIGGLE; actionUntil = now + 700; }
    }
    f = actionFrame ? actionFrame : FRAME_NORMAL;
  }

  oledFrame = f;
}

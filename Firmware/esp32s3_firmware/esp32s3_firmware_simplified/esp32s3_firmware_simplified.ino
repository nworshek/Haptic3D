
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>

// ==================================================
// RE:GAIN - SINGLE MOTOR CONTROLLER
// XIAO ESP32-S3 + PCA9685
// M2 = Index Finger = LED2
// ==================================================

#define SDA_PIN 5
#define SCL_PIN 6
#define PCA_ADDR 0x40
#define MOTOR_CH 2

#define BAUD 115200
#define PWM_FREQ 1000
#define WATCHDOG_MS 1500

Adafruit_PWMServoDriver pwm(PCA_ADDR, Wire);

int intensity = 0;
bool ready = false;
bool fault = false;
bool timedOut = false;

unsigned long lastHeartbeat = 0;

// Serial input
char buffer[32];
int pos = 0;
bool overflow = false;

// ==================================================
// MOTOR CONTROL (ACTIVE LOW)
// HIGH = OFF, LOW = ON
// ==================================================

bool setMotor(int value) {
  value = constrain(value, 0, 100);

  uint16_t on = 0;
  uint16_t off = 0;

  if (value == 0) {
    on = 4096;       // Full HIGH = OFF
  }
  else if (value == 100) {
    off = 4096;      // Full LOW = ON
  }
  else {
    off = (100 - value) * 4096UL / 100;
  }

  if (pwm.setPWM(MOTOR_CH, on, off) != 0) {
    fault = true;
    ready = false;

    // Best-effort motor shutdown
    pwm.setPWM(MOTOR_CH, 4096, 0);

    Serial.println("ERROR:PCA9685_WRITE_FAILED");
    return false;
  }

  intensity = value;
  return true;
}

// ==================================================
// WATCHDOG
// ==================================================

void heartbeat() {
  lastHeartbeat = millis();
  timedOut = false;
}

void checkWatchdog() {
  if (!ready || intensity == 0 || timedOut) {
    return;
  }

  if (millis() - lastHeartbeat >= WATCHDOG_MS) {
    timedOut = true;

    if (setMotor(0)) {
      Serial.println("WATCHDOG:TIMEOUT:MOTOR_OFF");
    }
  }
}

// ==================================================
// COMMAND PROCESSING
// ==================================================

void processCommand(const char* cmd) {

  // Heartbeat
  if (strcmp(cmd, "PING") == 0) {
    heartbeat();
    Serial.println("PONG");
    return;
  }

  // Status
  if (strcmp(cmd, "STATUS") == 0) {
    Serial.printf(
      "STATUS:M2=%d,PCA=%s,WATCHDOG=%s,FAULT=%s\n",
      intensity,
      ready ? "OK" : "ERROR",
      timedOut ? "EXPIRED" : "OK",
      fault ? "YES" : "NO"
    );
    return;
  }

  // Motor OFF
  if (strcmp(cmd, "OFF") == 0) {
    if (!ready) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }

    if (setMotor(0)) {
      heartbeat();
      Serial.println("OK:OFF");
    }
    return;
  }

  // Motor intensity: M2:0 through M2:100
  if (strncmp(cmd, "M2:", 3) == 0) {

    const char* p = cmd + 3;

    if (*p == '\0') {
      Serial.println("ERROR:INVALID_INTENSITY");
      return;
    }

    int value = 0;

    while (*p) {
      if (*p < '0' || *p > '9') {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }

      value = value * 10 + (*p - '0');

      if (value > 100) {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }

      p++;
    }

    if (!ready) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }

    if (setMotor(value)) {
      heartbeat();
      Serial.printf("OK:M2:%d\n", value);
    }
    return;
  }

  Serial.println("ERROR:UNKNOWN_COMMAND");
}

// ==================================================
// SETUP
// ==================================================

void setup() {
  Serial.begin(BAUD);
  delay(1000);

  Serial.println("REGAIN Controller Starting");

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  if (!pwm.begin()) {
    fault = true;
    Serial.println("ERROR:PCA9685_INIT_FAILED");
    return;
  }

  pwm.setPWMFreq(PWM_FREQ);
  delay(10);

  // Always start with the motor OFF
  if (!setMotor(0)) {
    return;
  }

  ready = true;
  heartbeat();

  Serial.println("M2=INDEX:LED2");
  Serial.println("READY");
}

// ==================================================
// MAIN LOOP
// ==================================================

void loop() {

  checkWatchdog();

  while (Serial.available()) {
    char c = Serial.read();

    if (c == '\r') continue;

    if (c == '\n') {
      if (overflow) {
        Serial.println("ERROR:COMMAND_TOO_LONG");
      }
      else if (pos > 0) {
        buffer[pos] = '\0';
        processCommand(buffer);
      }

      pos = 0;
      overflow = false;
    }
    else if (!overflow) {
      if (pos < (int)sizeof(buffer) - 1) {
        buffer[pos++] = c;
      }
      else {
        overflow = true;
      }
    }
  }
}

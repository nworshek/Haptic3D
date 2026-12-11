#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>
#include <esp_system.h>
#include <string.h>

// RE:GAIN Shape2D — reviewed firmware, XIAO ESP32-S3 + PCA9685.
// SDA GPIO5, SCL GPIO6, I2C address 0x40, index motor PCA LED2 = M2.
// Serial protocol used by existing Python GUIs remains unchanged:
//   PING -> PONG
//   OFF -> OK:OFF (only after an acknowledged PCA9685 write)
//   M2:0..100 -> OK:M2:value (only after an acknowledged write)
//   STATUS -> original status fields
// Added diagnostic command: DIAG? (never issued by participant GUI).
//
// SAFETY: This code cannot guarantee physical motor shutdown if the PCA9685
// becomes unresponsive. Use a motor driver rated for the load and an independent
// hardware means of disabling motor power before using with participants.

static const uint8_t SDA_PIN = 5;
static const uint8_t SCL_PIN = 6;
static const uint8_t PCA_ADDR = 0x40;
static const uint8_t MOTOR_CH = 2;
static const uint32_t BAUD = 115200;
static const uint16_t PWM_FREQ = 1000;
static const unsigned long WATCHDOG_MS = 1500;
static const unsigned long OFF_RETRY_MS = 250;
static const unsigned long RETRY_LOG_MS = 1500;

Adafruit_PWMServoDriver pwm(PCA_ADDR, Wire);

int intensity = 0;  // Last successfully written intensity, NOT a physical measurement.
bool initialized = false;
bool ready = false;
bool fault = false;
bool timedOut = false;
bool offPending = true;
unsigned long lastHeartbeat = 0;
unsigned long lastOffRetry = 0;
unsigned long lastRetryLog = 0;
uint32_t failedPcaWrites = 0;
uint32_t successfulPcaWrites = 0;
uint32_t offRetries = 0;

char buffer[32];
size_t pos = 0;
bool overflow = false;

void heartbeat() {
  lastHeartbeat = millis();
  // Do not conceal an already-expired watchdog while OFF is unconfirmed.
  if (!offPending) timedOut = false;
}

// Write OFF even in the fault state; never acknowledge an unconfirmed OFF.
bool writeOff() {
  if (!initialized) {
    ready = false;
    fault = true;
    offPending = true;
    return false;
  }
  const uint8_t result = pwm.setPWM(MOTOR_CH, 4096, 0);  // Full HIGH, active-low OFF.
  if (result != 0) {
    ++failedPcaWrites;
    ready = false;
    fault = true;
    offPending = true;
    return false;
  }
  ++successfulPcaWrites;
  intensity = 0;
  offPending = false;
  fault = false;
  ready = true;
  return true;
}

bool writeIntensity(unsigned int value) {
  if (value == 0) return writeOff();
  if (!initialized || !ready || fault || offPending || value > 100) return false;
  const uint16_t off = (value == 100)
      ? 4096
      : static_cast<uint16_t>((100UL - value) * 4096UL / 100UL);
  if (pwm.setPWM(MOTOR_CH, 0, off) != 0) {
    ++failedPcaWrites;
    fault = true;
    ready = false;
    offPending = true;
    // Start OFF recovery on the next loop, instead of waiting an extra 250 ms.
    lastOffRetry = millis() - OFF_RETRY_MS;
    return false;
  }
  ++successfulPcaWrites;
  intensity = static_cast<int>(value);
  return true;
}

void checkWatchdogAndRetryOff() {
  const unsigned long now = millis();
  if (intensity > 0 && now - lastHeartbeat >= WATCHDOG_MS) {
    if (!timedOut) Serial.println("WATCHDOG:TIMEOUT:OFF_REQUESTED");
    timedOut = true;
    offPending = true;
  }
  if (offPending && now - lastOffRetry >= OFF_RETRY_MS) {
    lastOffRetry = now;
    ++offRetries;
    if (writeOff()) {
      Serial.println(timedOut ? "WATCHDOG:TIMEOUT:MOTOR_OFF"
                              : "RECOVERY:MOTOR_OFF_CONFIRMED");
    } else if (now - lastRetryLog >= RETRY_LOG_MS) {
      lastRetryLog = now;
      Serial.println("WARN:OFF_RETRY_FAILED");
    }
  }
}

// Non-intrusive I2C presence check. This does NOT prove that PWM outputs
// are configured correctly or that the motor has stopped.
uint8_t probeI2c() {
  Wire.beginTransmission(PCA_ADDR);
  return Wire.endTransmission();
}

void processCommand(const char* cmd) {
  if (strcmp(cmd, "PING") == 0) {
    heartbeat();
    Serial.println("PONG");
    return;
  }
  if (strcmp(cmd, "STATUS") == 0) {
    Serial.printf("STATUS:M2=%d,PCA=%s,WATCHDOG=%s,FAULT=%s,OFF_PENDING=%s\n",
                  intensity, ready ? "OK" : "ERROR", timedOut ? "EXPIRED" : "OK",
                  fault ? "YES" : "NO", offPending ? "YES" : "NO");
    return;
  }
  if (strcmp(cmd, "DIAG?") == 0) {
    // Helpful when Arduino IDE is connected with motor power isolated.
    Serial.printf("DIAG:RESET_REASON=%d,I2C_PROBE=%u,INITIALIZED=%u,"
                  "PWM_WRITES_OK=%lu,PWM_WRITES_FAILED=%lu,OFF_RETRIES=%lu\n",
                  static_cast<int>(esp_reset_reason()),
                  static_cast<unsigned int>(probeI2c()),
                  initialized ? 1U : 0U,
                  static_cast<unsigned long>(successfulPcaWrites),
                  static_cast<unsigned long>(failedPcaWrites),
                  static_cast<unsigned long>(offRetries));
    return;
  }
  if (strcmp(cmd, "OFF") == 0) {
    offPending = true;
    lastOffRetry = millis();
    if (writeOff()) {
      heartbeat();
      Serial.println("OK:OFF");
    } else {
      Serial.println(initialized ? "ERROR:PCA9685_WRITE_FAILED"
                                 : "ERROR:PCA_NOT_READY");
    }
    return;
  }
  if (strncmp(cmd, "M2:", 3) == 0) {
    const char* p = cmd + 3;
    if (*p == '\0') {
      Serial.println("ERROR:INVALID_INTENSITY");
      return;
    }
    unsigned int value = 0;
    for (; *p != '\0'; ++p) {
      if (*p < '0' || *p > '9') {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }
      value = value * 10U + static_cast<unsigned int>(*p - '0');
      if (value > 100) {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }
    }
    if (value == 0) {
      offPending = true;
      lastOffRetry = millis();
      if (writeOff()) {
        heartbeat();
        Serial.println("OK:M2:0");
      } else {
        Serial.println(initialized ? "ERROR:PCA9685_WRITE_FAILED"
                                   : "ERROR:PCA_NOT_READY");
      }
      return;
    }
    if (!initialized || !ready || fault || offPending) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }
    if (!writeIntensity(value)) {
      Serial.println("ERROR:PCA9685_WRITE_FAILED");
      return;
    }
    heartbeat();
    Serial.printf("OK:M2:%u\n", value);
    return;
  }
  Serial.println("ERROR:UNKNOWN_COMMAND");
}

void setup() {
  Serial.begin(BAUD);
  delay(1000);
  Serial.println("REGAIN Controller Starting");
  Serial.printf("BOOT:RESET_REASON=%d\n", static_cast<int>(esp_reset_reason()));

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  initialized = pwm.begin();
  if (!initialized) {
    fault = true;
    ready = false;
    offPending = true;
    Serial.println("ERROR:PCA9685_INIT_FAILED");
    return;  // Main loop remains alive. Recovery requires a verified restart.
  }
  // Adafruit begin() sets 1000 Hz in current versions. Explicitly configure
  // the intended frequency; this function has no write-error return value.
  pwm.setPWMFreq(PWM_FREQ);
  delay(10);
  if (!writeOff()) {
    Serial.println("ERROR:PCA9685_WRITE_FAILED");
    return;
  }
  heartbeat();
  Serial.println("M2=INDEX:LED2");
  Serial.println("READY");
}

void loop() {
  checkWatchdogAndRetryOff();
  while (Serial.available() > 0) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      if (overflow) {
        Serial.println("ERROR:COMMAND_TOO_LONG");
      } else if (pos > 0) {
        buffer[pos] = '\0';
        // Trim leading/trailing ASCII spaces and tabs; leave command case exact.
        char* start = buffer;
        while (*start == ' ' || *start == '\t') ++start;
        size_t len = strlen(start);
        while (len > 0 && (start[len-1] == ' ' || start[len-1] == '\t')) {
          start[--len] = '\0';
        }
        if (*start != '\0') processCommand(start);
      }
      pos = 0;
      overflow = false;
    } else if (!overflow) {
      if (pos < sizeof(buffer) - 1) buffer[pos++] = c;
      else overflow = true;
    }
  }
}

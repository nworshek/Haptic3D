#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>

// RE:GAIN Shape2D - one motor, protocol compatible with the existing Python GUI.
// XIAO ESP32-S3: I2C SDA=GPIO5, SCL=GPIO6; PCA9685 address 0x40;
// physical index motor = PCA9685 LED2, exposed as serial M2.
//
// IMPORTANT: A PCA9685 output is not rated to drive the Adafruit #1201 motor
// directly. Use a correctly rated external motor driver and independent
// hardware disable before powering the motor or using it with participants.
// This firmware corrects a SOFTWARE FAULT-RECOVERY BUG but is NOT a
// physical fail-safe: an I2C outage can leave the PCA9685 at its last output.

#define SDA_PIN      5
#define SCL_PIN      6
#define PCA_ADDR     0x40
#define MOTOR_CH     2
#define BAUD         115200
#define PWM_FREQ     1000

static const unsigned long WATCHDOG_MS = 1500;
static const unsigned long OFF_RETRY_MS = 250;
static const unsigned long RETRY_LOG_MS = 1500;

Adafruit_PWMServoDriver pwm(PCA_ADDR, Wire);

int intensity = 0;                     // Last CONFIRMED requested intensity.
bool initialized = false;              // pwm.begin() succeeded in setup().
bool ready = false;                    // Output can be controlled; ON permitted.
bool fault = false;
bool timedOut = false;
bool offPending = true;                // Keep retrying OFF until acknowledged.
unsigned long lastHeartbeat = 0;
unsigned long lastOffRetry = 0;
unsigned long lastRetryLog = 0;

char buffer[32];
size_t pos = 0;
bool overflow = false;

void heartbeat() {
  lastHeartbeat = millis();
  timedOut = false;
}

// Always attempt the OFF register write, even when ready==false.
// The previous firmware blocked OFF and watchdog retries after one I2C error.
bool writeOff() {
  const uint8_t result = pwm.setPWM(MOTOR_CH, 4096, 0); // full HIGH, active-low OFF
  if (result == 0) {
    intensity = 0;
    if (initialized) {
      offPending = false;
      fault = false;
      ready = true;
      return true;
    }
    // Writing an OFF register without a successful begin() is not enough to
    // verify that the PCA9685 was fully configured. Require a power-off reset.
    offPending = true;
    fault = true;
    ready = false;
    return false;
  }

  // Do NOT declare motor OFF, do NOT discard the last known nonzero intensity,
  // and do NOT prevent later attempts to write the OFF register.
  fault = true;
  ready = false;
  offPending = true;
  return false;
}

bool writeIntensity(int value) {
  value = constrain(value, 0, 100);
  if (value == 0) return writeOff();
  if (!initialized || !ready || fault || offPending) return false;

  uint16_t on = 0;
  uint16_t off = 0;
  if (value == 100) {
    off = 4096;                         // full LOW, active-low ON
  } else {
    off = (uint16_t)((100UL - (unsigned long)value) * 4096UL / 100UL);
  }

  if (pwm.setPWM(MOTOR_CH, on, off) != 0) {
    fault = true;
    ready = false;
    offPending = true;                 // Fail closed; continue attempting OFF.
    return false;
  }

  intensity = value;
  return true;
}

void checkWatchdogAndRetryOff() {
  const unsigned long now = millis();

  if (intensity > 0 && now - lastHeartbeat >= WATCHDOG_MS) {
    if (!timedOut) Serial.println("WATCHDOG:TIMEOUT:OFF_REQUESTED");
    timedOut = true;
    offPending = true;
  }

  // Independent of ready and PING: retry OFF after a failed I2C write.
  if (offPending && now - lastOffRetry >= OFF_RETRY_MS) {
    lastOffRetry = now;
    if (writeOff()) {
      Serial.println(timedOut ? "WATCHDOG:TIMEOUT:MOTOR_OFF" : "RECOVERY:MOTOR_OFF_CONFIRMED");
    } else if (now - lastRetryLog >= RETRY_LOG_MS) {
      lastRetryLog = now;
      Serial.println("WARN:OFF_RETRY_FAILED");
    }
  }
}

void processCommand(const char* cmd) {
  if (strcmp(cmd, "PING") == 0) {
    heartbeat();
    Serial.println("PONG");
    return;
  }

  if (strcmp(cmd, "STATUS") == 0) {
    Serial.printf("STATUS:M2=%d,PCA=%s,WATCHDOG=%s,FAULT=%s,OFF_PENDING=%s\n",
                  intensity,
                  ready ? "OK" : "ERROR",
                  timedOut ? "EXPIRED" : "OK",
                  fault ? "YES" : "NO",
                  offPending ? "YES" : "NO");
    return;
  }

  if (strcmp(cmd, "OFF") == 0) {
    // OFF is never blocked by the fault flag or 'ready' state.
    offPending = true;
    lastOffRetry = millis();
    if (writeOff()) {
      heartbeat();
      Serial.println("OK:OFF");
    } else {
      Serial.println(initialized ? "ERROR:PCA9685_WRITE_FAILED" : "ERROR:PCA_NOT_READY");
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
    while (*p != '\0') {
      if (*p < '0' || *p > '9') {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }
      value = value * 10U + (unsigned int)(*p - '0');
      if (value > 100) {
        Serial.println("ERROR:INVALID_INTENSITY");
        return;
      }
      ++p;
    }

    if (value == 0) {
      offPending = true;
      lastOffRetry = millis();
      if (writeOff()) {
        heartbeat();
        Serial.println("OK:M2:0");
      } else {
        Serial.println(initialized ? "ERROR:PCA9685_WRITE_FAILED" : "ERROR:PCA_NOT_READY");
      }
      return;
    }

    if (!initialized || !ready || fault || offPending) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }
    if (!writeIntensity((int)value)) {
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

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  initialized = pwm.begin();
  if (!initialized) {
    fault = true;
    ready = false;
    offPending = true;
    Serial.println("ERROR:PCA9685_INIT_FAILED");
    return;                             // loop still attempts OFF; never permits ON.
  }

  pwm.setPWMFreq(PWM_FREQ);
  delay(10);
  offPending = true;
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
    const char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (overflow) {
        Serial.println("ERROR:COMMAND_TOO_LONG");
      } else if (pos > 0) {
        buffer[pos] = '\0';
        processCommand(buffer);
      }
      pos = 0;
      overflow = false;
    } else if (!overflow) {
      if (pos < sizeof(buffer) - 1) {
        buffer[pos++] = c;
      } else {
        overflow = true;
      }
    }
  }
}

#include <Arduino.h>

// RE:GAIN Shape2D - Arduino Nano (ATmega328P) firmware.
// Temporary replacement for the XIAO ESP32-S3 + PCA9685 controller while that
// board is in use elsewhere. Drives ONE index-finger vibration motor directly
// from a PWM pin, instead of over I2C through a PCA9685.
//
// ===========================================================================
// TEMPORARY HARDWARE - READ BEFORE CHANGING
// ===========================================================================
// This Nano build exists only because the XIAO ESP32-S3 + PCA9685 was moved to
// another project. If/when that hardware comes back, the intended controller is
// the ESP32 firmware in:   Firmware/esp32s3_firmware/
// That version drives the motor over I2C through a PCA9685 (SDA=GPIO5,
// SCL=GPIO6, addr 0x40, channel LED2 = M2) and has extra PCA-fault recovery
// this Nano build cannot do (no PCA to fault).
//
// Both speak the SAME serial protocol, so switching back is just a reflash of
// the ESP32 - no Unity changes either way. Key differences to remember:
//   - ESP32 PCA9685 drive is ACTIVE-LOW; this Nano direct-PWM drive is
//     ACTIVE-HIGH by default (see ACTIVE_LOW below).
//   - ESP32 has I2C init/fault/OFF-retry recovery; Nano only has the watchdog.
//   - ESP32 DIAG? reports esp_reset_reason() + I2C probe + PCA write counters;
//     Nano DIAG? reports only MCUSR reset flags.
// ===========================================================================
//
// Serial protocol is kept IDENTICAL to the ESP32 firmware so the Unity side
// (ESP32Serial.cs) needs no changes:
//   PING          -> PONG
//   M2:0..100     -> OK:M2:value   (or ERROR:INVALID_INTENSITY)
//   OFF           -> OK:OFF
//   STATUS        -> STATUS:M2=..,PWM=OK,WATCHDOG=..
//   DIAG?         -> DIAG:RESET_FLAGS=..,INITIALIZED=1
//   anything else -> ERROR:UNKNOWN_COMMAND
// Unity also sends M1:/M3: for a 3-motor rig; this hardware has only the index
// motor, so those return ERROR:UNKNOWN_COMMAND, exactly as the ESP32 did.
//
// SAFETY: This drives a motor against a participant's finger. Keep these
// safety features from the original firmware:
//   - WATCHDOG: if no command arrives for WATCHDOG_MS while the motor is on,
//     the motor is forced OFF. Covers a Unity crash / unplugged USB / freeze.
//   - OFF-on-boot and OFF-on-any-error.
// This code cannot guarantee physical shutdown if the motor driver itself
// fails. Use a driver rated for the load and an independent hardware means of
// cutting motor power before any participant use. BENCH-TEST WITH MOTOR POWER
// ISOLATED FIRST.

// ----- Hardware configuration -------------------------------------------------
// MOTOR_PIN must be a PWM-capable pin. On the Nano (ATmega328P) those are
// D3, D5, D6, D9, D10, D11. D9/D10 (Timer1) are avoided here because the
// Arduino tone()/Servo libraries use Timer1; D3 is a safe default.
static const uint8_t MOTOR_PIN = 3;

// Set true if your motor driver is active-LOW (0 duty = full on). A Nano
// driving a transistor/MOSFET or a typical small driver board is active-HIGH,
// so this is false. The ESP32's PCA9685 wiring was active-low; that does NOT
// carry over to direct PWM drive.
static const bool ACTIVE_LOW = false;

static const unsigned long BAUD = 115200;
static const unsigned long WATCHDOG_MS = 1500;  // Matches the ESP32 firmware.

// ----- State ------------------------------------------------------------------
int intensity = 0;              // Last commanded intensity, 0..100. Not a measurement.
bool initialized = false;
bool timedOut = false;
unsigned long lastHeartbeat = 0;

char buffer[32];
size_t pos = 0;
bool overflow = false;

// MCUSR reset cause, captured in .init3 before main() (see bottom of file).
uint8_t resetFlags __attribute__((section(".noinit")));

// ----- Motor control ----------------------------------------------------------
// Map 0..100 to an 8-bit PWM duty, honoring ACTIVE_LOW wiring.
void applyPwm(int value) {
  int duty = map(value, 0, 100, 0, 255);
  if (duty < 0) duty = 0;
  if (duty > 255) duty = 255;
  if (ACTIVE_LOW) duty = 255 - duty;
  analogWrite(MOTOR_PIN, duty);
}

void heartbeat() {
  lastHeartbeat = millis();
  if (intensity == 0) timedOut = false;  // No active motor to protect.
}

void writeOff() {
  intensity = 0;
  applyPwm(0);
}

bool writeIntensity(unsigned int value) {
  if (value > 100) return false;
  intensity = static_cast<int>(value);
  applyPwm(intensity);
  return true;
}

// Force OFF if commands stopped arriving while the motor was on.
void checkWatchdog() {
  if (intensity > 0 && millis() - lastHeartbeat >= WATCHDOG_MS) {
    if (!timedOut) Serial.println("WATCHDOG:TIMEOUT:MOTOR_OFF");
    timedOut = true;
    writeOff();
  }
}

// ----- Command parsing --------------------------------------------------------
// Parse the integer after "M2:" into [0,100]. Returns false on any non-digit
// or out-of-range value, matching the ESP32 firmware's strict rules.
bool parseIntensity(const char* p, unsigned int* out) {
  if (*p == '\0') return false;
  unsigned int value = 0;
  for (; *p != '\0'; ++p) {
    if (*p < '0' || *p > '9') return false;
    value = value * 10U + static_cast<unsigned int>(*p - '0');
    if (value > 100) return false;
  }
  *out = value;
  return true;
}

void processCommand(const char* cmd) {
  if (strcmp(cmd, "PING") == 0) {
    heartbeat();
    Serial.println("PONG");
    return;
  }
  if (strcmp(cmd, "STATUS") == 0) {
    Serial.print("STATUS:M2=");
    Serial.print(intensity);
    Serial.print(",PWM=OK,WATCHDOG=");
    Serial.println(timedOut ? "EXPIRED" : "OK");
    return;
  }
  if (strcmp(cmd, "DIAG?") == 0) {
    // Arduino Nano has no esp_reset_reason(); report the MCUSR reset flags
    // captured at boot instead.
    Serial.print("DIAG:RESET_FLAGS=");
    Serial.print(resetFlags);
    Serial.print(",INITIALIZED=");
    Serial.println(initialized ? 1 : 0);
    return;
  }
  if (strcmp(cmd, "OFF") == 0) {
    writeOff();
    heartbeat();
    Serial.println("OK:OFF");
    return;
  }
  if (strncmp(cmd, "M2:", 3) == 0) {
    unsigned int value = 0;
    if (!parseIntensity(cmd + 3, &value)) {
      Serial.println("ERROR:INVALID_INTENSITY");
      return;
    }
    if (value == 0) {
      writeOff();
      heartbeat();
      Serial.println("OK:M2:0");
      return;
    }
    writeIntensity(value);
    heartbeat();
    Serial.print("OK:M2:");
    Serial.println(value);
    return;
  }
  Serial.println("ERROR:UNKNOWN_COMMAND");
}

// ----- Reset-flag capture -----------------------------------------------------
// MCUSR holds the reset cause but must be read and cleared very early, before
// the bootloader/watchdog can overwrite it. Captured in .init3 before main().
// (resetFlags is declared near the top so processCommand can reference it.)
void captureResetFlags(void) __attribute__((naked, used, section(".init3")));
void captureResetFlags(void) {
  resetFlags = MCUSR;
  MCUSR = 0;
}

// ----- Arduino entry points ---------------------------------------------------
void setup() {
  pinMode(MOTOR_PIN, OUTPUT);
  writeOff();  // Motor OFF before anything else.

  Serial.begin(BAUD);
  delay(1000);
  Serial.println("REGAIN Controller Starting");
  Serial.print("BOOT:RESET_FLAGS=");
  Serial.println(resetFlags);

  initialized = true;
  heartbeat();
  Serial.println("M2=INDEX:PWM_PIN");
  Serial.println("READY");
}

void loop() {
  checkWatchdog();
  while (Serial.available() > 0) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      if (overflow) {
        Serial.println("ERROR:COMMAND_TOO_LONG");
      } else if (pos > 0) {
        buffer[pos] = '\0';
        // Trim leading/trailing spaces and tabs; keep command case exact.
        char* start = buffer;
        while (*start == ' ' || *start == '\t') ++start;
        size_t len = strlen(start);
        while (len > 0 && (start[len - 1] == ' ' || start[len - 1] == '\t')) {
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

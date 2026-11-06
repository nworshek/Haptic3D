
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>
#include <ctype.h>
#include <stdlib.h>
#include <string.h>

// ============================================================
// RE:GAIN - SINGLE MOTOR HAPTIC CONTROLLER
//
// Board: Seeed XIAO ESP32-S3
// Driver: PCA9685
// Motor: M2 = Index Finger = LED2
// ============================================================

// HARDWARE CONFIGURATION
#define SDA_PIN 5
#define SCL_PIN 6
#define PCA_ADDRESS 0x40
#define MOTOR_CHANNEL 2

#define SERIAL_BAUD 115200
#define PWM_FREQUENCY 1000

// COMMUNICATION WATCHDOG
const unsigned long WATCHDOG_TIMEOUT_MS = 1500;

unsigned long lastHeartbeatTime = 0;

bool watchdogExpired = false;
bool pcaReady = false;
bool hardwareFault = false;

// MOTOR STATUS
int motorIntensity = 0;

// SERIAL BUFFER
char commandBuffer[48];
size_t commandLength = 0;
bool commandOverflow = false;

// PCA9685 DRIVER
Adafruit_PWMServoDriver pwm(PCA_ADDRESS, Wire);

// ============================================================
// PCA9685 COMMUNICATION
// ============================================================

bool pcaDetected() {
  Wire.beginTransmission(PCA_ADDRESS);
  return Wire.endTransmission() == 0;
}

bool writePWM(uint16_t on, uint16_t off) {
  return pwm.setPWM(MOTOR_CHANNEL, on, off) == 0;
}

// ============================================================
// MOTOR CONTROL
//
// Active-low:
// HIGH = OFF
// LOW  = ON
// ============================================================

bool motorOff() {
  bool success = writePWM(4096, 0);

  if (success) {
    motorIntensity = 0;
  }

  return success;
}

bool setMotorIntensity(int intensity) {
  
  if (intensity < 0 || intensity > 100) {
    return false;
  }

  bool success = false;

  if (intensity == 0) {
    success = motorOff();
  }
  else if (intensity == 100) {
    success = writePWM(0, 4096);
  }
  else {
    uint16_t highTicks =
      (uint16_t)((100UL - intensity) * 4096UL / 100UL);

    success = writePWM(0, highTicks);
  }

  if (success) {
    motorIntensity = intensity;
  }

  return success;
}

// ============================================================
// HARDWARE FAULT
// ============================================================

void enterHardwareFault() {
  hardwareFault = true;
  pcaReady = false;

  // Best-effort shutdown
  motorOff();

  Serial.println("ERROR:PCA9685_WRITE_FAILED");
  Serial.println("FAULT:RESET_REQUIRED");
}

// ============================================================
// WATCHDOG
// ============================================================

void refreshHeartbeat() {
  lastHeartbeatTime = millis();
  watchdogExpired = false;
}

void checkWatchdog() {
  if (!pcaReady || hardwareFault || watchdogExpired) {
    return;
  }

  if (WATCHDOG_TIMEOUT_MS == 0) {
    return;
  }

  if (millis() - lastHeartbeatTime >=
      WATCHDOG_TIMEOUT_MS) {

    watchdogExpired = true;

    if (!motorOff()) {
      enterHardwareFault();
      return;
    }

    Serial.println("WATCHDOG:TIMEOUT:MOTOR_OFF");
  }
}

// ============================================================
// INTENSITY VALIDATION
// ============================================================

bool parseIntensity(const char* text, int &value) {
  if (*text == '\0') {
    return false;
  }

  for (const char* p = text; *p; ++p) {
    if (!isdigit((unsigned char)*p)) {
      return false;
    }
  }

  char* endPointer;
  long parsed = strtol(text, &endPointer, 10);

  if (*endPointer != '\0' ||
      parsed < 0 ||
      parsed > 100) {
    return false;
  }

  value = (int)parsed;
  return true;
}

// ============================================================
// STATUS
// ============================================================

void printStatus() {
  Serial.print("STATUS:M2=");
  Serial.print(motorIntensity);

  Serial.print(",PCA=");
  Serial.print(pcaReady ? "OK" : "ERROR");

  Serial.print(",WATCHDOG=");
  Serial.print(watchdogExpired ? "EXPIRED" : "OK");

  Serial.print(",FAULT=");
  Serial.println(hardwareFault ? "YES" : "NO");
}

// ============================================================
// COMMAND PROCESSOR
// ============================================================

void processCommand(char* command) {

  // Convert to uppercase
  for (char* p = command; *p; ++p) {
    *p = (char)toupper((unsigned char)*p);
  }

  // PING
  if (strcmp(command, "PING") == 0) {
    refreshHeartbeat();
    Serial.println("PONG");
    return;
  }

  // STATUS
  if (strcmp(command, "STATUS") == 0) {
    printStatus();
    return;
  }

  // OFF
  if (strcmp(command, "OFF") == 0) {

    if (!pcaReady || hardwareFault) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }

    if (!motorOff()) {
      enterHardwareFault();
      return;
    }

    refreshHeartbeat();

    Serial.println("OK:OFF");
    return;
  }

  // M2 = INDEX FINGER = LED2
  if (strncmp(command, "M2:", 3) == 0) {

    int intensity;

    if (!parseIntensity(command + 3, intensity)) {
      Serial.println("ERROR:INVALID_INTENSITY");
      return;
    }

    if (!pcaReady || hardwareFault) {
      Serial.println("ERROR:PCA_NOT_READY");
      return;
    }

    if (!setMotorIntensity(intensity)) {
      enterHardwareFault();
      return;
    }

    refreshHeartbeat();

    Serial.print("OK:M2:");
    Serial.println(intensity);
    return;
  }

  Serial.print("ERROR:UNKNOWN_COMMAND:");
  Serial.println(command);
}

// ============================================================
// NONBLOCKING SERIAL COMMUNICATION
// ============================================================

void handleSerial() {

  while (Serial.available() > 0) {

    char c = (char)Serial.read();

    if (c == '\r') {
      continue;
    }

    if (c == '\n') {

      if (commandOverflow) {
        Serial.println("ERROR:COMMAND_TOO_LONG");
      }
      else if (commandLength > 0) {

        commandBuffer[commandLength] = '\0';

        processCommand(commandBuffer);
      }

      commandLength = 0;
      commandOverflow = false;

      continue;
    }

    if (commandOverflow) {
      continue;
    }

    if (commandLength < sizeof(commandBuffer) - 1) {
      commandBuffer[commandLength++] = c;
    }
    else {
      commandOverflow = true;
    }
  }
}

// ============================================================
// SETUP
// ============================================================

void setup() {

  Serial.begin(SERIAL_BAUD);
  delay(1000);

  Serial.println();
  Serial.println("REGAIN Single Motor Controller Starting");

  // Use verified I2C configuration
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  Serial.println("Checking PCA9685...");

  if (!pcaDetected()) {
    hardwareFault = true;
    Serial.println("ERROR:PCA9685_NOT_FOUND");
    return;
  }

  Serial.println("PCA9685 DETECTED");

  Serial.println("Initializing PCA9685...");

  if (!pwm.begin()) {
    hardwareFault = true;
    Serial.println("ERROR:PCA9685_INIT_FAILED");
    return;
  }

  Serial.println("PCA9685 INITIALIZED");

  pwm.setPWMFreq(PWM_FREQUENCY);
  delay(10);

  if (!motorOff()) {
    enterHardwareFault();
    return;
  }

  pcaReady = true;
  refreshHeartbeat();

  Serial.println("M2=INDEX:LED2");
  Serial.println("PWM=1000HZ");
  Serial.println("WATCHDOG=1500MS");
  Serial.println("READY");
}

// ============================================================
// MAIN LOOP
// ============================================================

void loop() {
  checkWatchdog();
  handleSerial();
}

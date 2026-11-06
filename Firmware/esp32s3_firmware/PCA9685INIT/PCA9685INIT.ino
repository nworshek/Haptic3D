
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>

#define SDA_PIN 5
#define SCL_PIN 6
#define PCA_ADDRESS 0x40

Adafruit_PWMServoDriver pwm(PCA_ADDRESS, Wire);

void setup() {
  Serial.begin(115200);
  delay(1000);

  Serial.println("REGAIN PCA9685 Initialization Test");

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  Serial.println("Checking PCA9685...");

  Wire.beginTransmission(PCA_ADDRESS);

  if (Wire.endTransmission() != 0) {
    Serial.println("ERROR: PCA9685 NOT DETECTED");
    return;
  }

  Serial.println("PCA9685 DETECTED");

  Serial.println("Initializing Adafruit library...");

  if (!pwm.begin()) {
    Serial.println("ERROR: LIBRARY INITIALIZATION FAILED");
    return;
  }

  Serial.println("PCA9685 INITIALIZED");

  pwm.setPWMFreq(1000);

  Serial.println("PWM FREQUENCY CONFIGURED");
  Serial.println("TEST COMPLETE");
}

void loop() {
}


#include <Arduino.h>
#include <Wire.h>

#define SDA_PIN 5
#define SCL_PIN 6

#define PCA_ADDRESS 0x40

void setup() {
  Serial.begin(115200);
  delay(1000);

  Serial.println();
  Serial.println("REGAIN I2C Diagnostic");
  Serial.println("SDA = GPIO5");
  Serial.println("SCL = GPIO6");

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);
  Wire.setTimeOut(50);

  Serial.println("I2C initialized.");
}

void loop() {
  Serial.println();
  Serial.println("Scanning I2C bus...");

  int devicesFound = 0;

  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);

    uint8_t error = Wire.endTransmission();

    if (error == 0) {
      Serial.print("FOUND: 0x");

      if (address < 16) {
        Serial.print("0");
      }

      Serial.println(address, HEX);
      devicesFound++;
    }
  }

  if (devicesFound == 0) {
    Serial.println("ERROR:NO_I2C_DEVICES");
  }

  Wire.beginTransmission(PCA_ADDRESS);

  uint8_t result = Wire.endTransmission();

  if (result == 0) {
    Serial.println("PCA9685: DETECTED");
  }
  else {
    Serial.print("PCA9685: NOT FOUND, I2C ERROR=");
    Serial.println(result);
  }

  delay(2000);
}

# Arduino Nano firmware (temporary ESP32 replacement)

Drop-in replacement for the XIAO ESP32-S3 + PCA9685 haptic controller while that
board is in use on another project. Drives the **single index-finger vibration
motor** directly from a Nano PWM pin.

The Unity side (`Assets/scripts/Hardware/ESP32Serial.cs`) needs **no changes**:
the serial protocol here is identical to the ESP32 firmware.

## Serial protocol

- Baud **115200**, newline (`\n`) terminated, same as the ESP32.

| Unity sends | Nano replies |
|---|---|
| `PING` | `PONG` |
| `M2:<0-100>` | `OK:M2:<value>` |
| `M2:` with a bad or out-of-range value | `ERROR:INVALID_INTENSITY` |
| `OFF` | `OK:OFF` |
| `STATUS` | `STATUS:M2=<v>,PWM=OK,WATCHDOG=<OK\|EXPIRED>` |
| `DIAG?` | `DIAG:RESET_FLAGS=<n>,INITIALIZED=1` |
| `M1:`, `M3:`, anything else | `ERROR:UNKNOWN_COMMAND` |

`M1:`/`M3:` are rejected because this rig has only the index motor. The ESP32
firmware also only implemented `M2`, so behavior is unchanged.

## Wiring (set these in the `.ino` before flashing)

- `MOTOR_PIN` — PWM-capable pin driving the motor through a transistor/MOSFET or
  small motor-driver board. Default `D3`. Valid Nano PWM pins: D3, D5, D6, D9,
  D10, D11. D9/D10 are avoided (Timer1 is used by tone()/Servo).
- `ACTIVE_LOW` — leave `false` for a normal active-high driver (0 duty = off).
  Set `true` only if your driver is active-low. Note the ESP32's PCA9685 path was
  active-low; that wiring does **not** carry over to direct PWM drive.

Do **not** drive a motor straight from a Nano GPIO pin. Use a driver stage; the
pin cannot source the motor current.

## Safety

Carried over from the ESP32 firmware:

- **Watchdog** — if no command arrives for 1500 ms while the motor is on, the
  motor is forced OFF and `WATCHDOG:TIMEOUT:MOTOR_OFF` is printed. Covers a Unity
  crash, unplugged USB, or frozen app.
- Motor is OFF on boot and OFF on any parse error.

The Nano cannot guarantee physical shutdown if the motor-driver stage itself
fails. Use a driver rated for the load and an independent hardware means of
cutting motor power. **Bench-test with motor power isolated before any
participant use.**

## Build / flash

Not compile-tested in this repo (no toolchain present). Build with the Arduino
IDE (Board: *Arduino Nano*, Processor: *ATmega328P*; older Nanos need the *Old
Bootloader* option) or `arduino-cli compile --fqbn arduino:avr:nano`.

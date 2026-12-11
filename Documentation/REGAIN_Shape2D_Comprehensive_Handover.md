# RE:GAIN / Shape2D — Comprehensive Technical and Research Handover

**As-of date:** 11 December 2026  
**Document version:** 1.0 (handover reference; not an approved protocol)  
**Primary focus:** Shape2D mixed-reality tactile perception study and its direct dependencies in NSF RE:GAIN glove development  
**Principal investigator:** Dr. Dhaval Solanki  
**Researcher / developer:** Nicholas Worshek  
**Institution:** University of Rhode Island  
**Study setting:** Fascitelli Center for Advanced Engineering, Room 280, Kingston, Rhode Island  
**Handover audience:** New team member, maintainer, research assistant, or AI coding/research agent

> **Status warning.** This document assembles the latest accessible source files and project decisions from multiple iterations. It does **not** certify that these source files exactly match the version currently deployed on the HoloLens, nor that the physical glove has passed a documented electrical safety review. The study remains in IRB preparation. Do not collect participant data or run human-subject research without the required approval. Throughout this document, distinguish **confirmed in supplied source**, **reported by the project developer**, **planned**, and **requires verification**.

**Navigation / chapter map:** 1–3 study overview and protocol; 4–5 architecture and hardware; 6–8 firmware, Unity and TCP; 9–10 Python and data; 11–12 deployment and troubleshooting; 13–16 IRB, validation and follow-up work; 17–19 AI-agent transfer instructions, provenance and glossary.

## 1. Executive brief: the project in one page

Shape2D is a researcher-supervised, single-visit pilot experiment investigating whether a wearable vibration motor on the **right index finger** can help a participant identify two-dimensional virtual shapes displayed or hidden in a Microsoft HoloLens mixed-reality environment. The study is part of the user's broader RE:GAIN research trajectory; Haptic3D is a related precursor/software context, not the same experiment. The current study is designed for **up to 15 URI students aged 18–65**, with **one 30–45-minute session** and **$10 cash compensation**, including those who withdraw early, subject to final PI/IRB approval.

The finalized software design has **12 trials**, divided into four three-trial blocks: T0 (visual baseline, no vibration), T1 (haptic recognition of familiar shapes), and T2/T3 (two separate random haptic blocks from the same eight-shape pool). The eight shapes are **Square, Circle, Triangle, Diamond, Pentagon, Hexagon, Trapezoid, and Star**. The former ninth shape, `CylinderSilhouette`, has been intentionally retired.

The runtime stack is **HoloLens / Unity C# -> TCP status and command exchange over Wi-Fi -> Python Tkinter experimenter application on Windows -> USB serial -> Seeed XIAO ESP32-S3 -> I2C PCA9685 -> index-finger haptic actuator**. Unity uses logical motor **M1**; Python maps it to physical serial **M2**, corresponding to **PCA9685 LED2**. The system uses **right-hand tracking only** for the study.

The experimenter has two different Python programs. The **participant application** shows Prepare, Start, End, trial and connection status, and Emergency Stop; it does **not** ask for participant IDs, save participant responses, write CSV files, or write hardware diagnostic logs. The researcher instead writes each spoken response and presented shape on a **coded paper trial form**, as well as administering paper pre-/post-questionnaires. The **troubleshooting application** provides calibration, shape test mode, full trial simulation, motor tests, and `shape2d_hardware_diagnostics.log`; it must not be used to collect participant research data.

**The five most important rules for anyone taking over:**

1. **Do not change the 12-trial schedule, eight-shape library, or right-hand-only protocol** without a coordinated software/protocol/PI review.
2. **Do not reinstate participant CSV logging or response-entry UI**. The coded paper form is the intended research data source of truth.
3. **Do not confuse logical Unity M1 with physical ESP32 M2 / PCA9685 LED2**.
4. **Do not equate `OK`, a successful I2C write, or a green GUI label with physically verified motor shutdown**. Check the actual device and the approved shutdown path.
5. **Never assume a file in this handover snapshot is deployed**. First check the laptop's working repository, Unity scene/Inspector, firmware flash, and HoloLens build.

### Current state at handover

| Workstream | What is known | Status / qualification |
|---|---|---|
| Unity logic | Twelve-trial manager and eight-shape detector source available | Source inspected; current deployed build not verified |
| Shape visuals | Eight named render roots and an Editor builder script | Scene assignments and rendered appearance require verification |
| Planar interaction | Separate `Shape2DPlanarCursor.cs` available | Presence in deployed scene and tracking connections unverified |
| Participant Python GUI | Simplified 538-line program recovered from prior ZIP | Source inspected; live hardware operation not recently verified |
| Troubleshooting Python GUI | Separate debugging GUI recovered from cleanup ZIP | Technical diagnostic log retained; source inspected |
| ESP32 firmware | Reviewed single-motor `.ino` with `DIAG?`, watchdog, retry logic | Candidate source exists; flashed revision not independently established |
| Earlier shutdown issue | Researcher reported haptic shutdown problem resolved | Record **reported resolved**, not formally characterized root cause |
| Paper data collection | PI-review response sheet, read-aloud script and protocol | Drafts; final approved version and storage arrangements pending |
| IRB | Application, consent, appendices, flyer, protocol, script, questionnaires drafted | No IRB approval established; no recruitment or participant testing |
| Parent RE:GAIN PCB | Magnetic pogo connector, LED/haptic/sensor PCB and enclosure under development | Separate from the single-index Shape2D experiment; prototype revisions ongoing |

## 2. Project boundaries, origin, and roles

**Project relationship.** The broad RE:GAIN effort concerns wearable haptic feedback and glove engineering. Shape2D is a derivative study implemented with mixed reality and currently using a single motor on one fingertip. Haptic3D is an earlier/parallel 3D interaction application and codebase; the existing `ExperimenterTCPServer.cs` still contains both Haptic3D and Shape2D functionality. Do not remove Haptic3D behavior solely to simplify Shape2D without confirming that the separate application is no longer needed.

**Scope included here:** right-hand Shape2D experiment, HoloLens/Unity interactions, TCP, Windows Python GUIs, ESP32/PCA9685 actuation, lab troubleshooting, paper records and IRBNet drafts; plus relevant glove/PCB background. **Scope excluded:** Zebra printer-scanner engineering capstone, robotics coursework, counseling internship, and other unrelated work.

**Personnel and approvals.** PI: Dhaval Solanki. Research development and experimental operation: Nicholas Worshek. An incoming team member should obtain from the PI an authorized researcher list, current IRBNet package, and a documented safety sign-off. Undergraduate student personnel should be listed in the IRB application according to URI's allowable roles, rather than automatically under 'Co-Investigator'.

**Project terminology.** `T0`–`T3` refer to condition blocks, not motor channels. `M1` in Unity is a logical motor slot and **not** the motor on PCA9685 channel 1. `M2` in Python/ESP32 is a serial command and maps to physical PWM channel LED2. `PAPER_SESSION` and `TEST_DIAGNOSTIC` are software protocol tokens, **not** participant identifiers. `MANUAL_PAPER` and `TEST_DONE` are trial-progression markers, **not** the participant's spoken responses.

## 3. Study objectives and non-negotiable protocol design

**Primary outcome:** whether the participant correctly identifies each presented shape from the experiment, with the presented shape, actual spoken answer, accuracy and interruptions recorded on paper. Pre- and post-study questionnaires assess prior experience and usability/comfort. The protocol does not currently plan audio or video recording. Automatically logged millisecond trial durations and continuous motor events were part of an earlier digital-logging design but are not current participant research records.

### 3.1 Twelve-trial design

| Block | Trial numbers | Shape assignment | What participant sees | Motor behavior |
|---|---|---|---|---|
| T0 — visual baseline | 1–3 | Square, then Circle, then Triangle; fixed order | Identifying shape visible | OFF throughout |
| T1 — haptic/familiar | 4–6 | Random permutation of Square, Circle, Triangle | Shape hidden | Eligible for vibration when index fingertip is detected inside active shape |
| T2 — haptic/random | 7–9 | Three distinct shapes sampled without replacement from the **eight-shape pool** | Shape hidden | Same active-area haptic rule |
| T3 — haptic/random repeat | 10–12 | Another **independent** three-shape sample from the same pool | Shape hidden | Same active-area haptic rule |

A shape cannot repeat **within** a T2 or T3 block but can repeat **between** those blocks. The trial manager generates a sequence at session start. The study's paper record must preserve the presented shape; no software-generated participant sequence CSV is relied upon. If an interrupted trial needs to be repeated, retain its assigned shape and follow the PI-approved repetition procedure; don't draw a substitute shape.

**Current eight-shape enum (indices are important to Unity serialization):** `Square=0, Circle=1, Triangle=2, Diamond=3, Pentagon=4, Hexagon=5, Trapezoid=6, Star=7`. Never renumber these casually. `CylinderSilhouette` was an old ninth shape and must not be restored accidentally through legacy prefabs, Python dropdowns, or protocols.

**Active area, not edge-only.** The detector implements two-dimensional **filled region** containment. The haptic is intended to activate when a tracked fingertip is inside the active shape, provided depth, tracking, session, serial, and safety conditions allow it. A participant must move the **right index finger** through the plane-facing X/Y workspace. T2 and T3 are the **same haptic condition repeated**, not distinct feedback technologies.

### 3.2 Visit procedure (researcher-facing)

1. Before arrival, complete safe hardware, connection, tracking, visualization and right-hand calibration checks **without a participant**. Exit troubleshooting/test mode; confirm the actuator is physically inactive.
2. Provide the approved recruitment/consent information; obtain **signed written consent before research procedures**, then assign a coded paper ID and administer the approved pre-study questionnaire.
3. Fit the HoloLens and **right-hand** glove, verify the right index-finger contact position, seat the participant, explain planar motion and the option to stop. Perform only PI/IRB-approved familiarization.
4. Launch **only** the participant Python program. Verify that the Unity trial state is initially idle and the motor is OFF. Keep the paper response sheet private from the participant to avoid revealing stimuli.
5. For each trial: `PREPARE -> verify trial/condition/presented shape -> START -> explore -> END -> verify motor OFF -> ask for one spoken answer -> write it on paper -> verify the entry -> PREPARE next trial`.
6. Use standardized T0/T1/T2/T3 transition prompts; avoid hints, correctness feedback, or revealing randomized shapes in haptic blocks. Allow breaks.
7. After trial 12, ensure the coded paper sheet is complete, stop all haptics, remove equipment, administer the approved post-study questionnaire, provide approved debrief and $10 cash compensation.
8. Secure coded response sheet/questionnaires separately from signed consent, any name–ID key, and any payment documentation at the **PI-approved on-campus location**. Do not fabricate or assume that location.

**Withdrawals:** Participant can withdraw without penalty and still receive the planned $10 payment. Follow the exact approved consent and data-destruction policy for their response sheet and questionnaires; preserve required institutional consent/payment records if policy requires them. Record any technical or safety incident through the approved lab procedure, not in an uncontrolled participant-data log.

## 4. End-to-end system architecture

```text
Participant's RIGHT index finger
  |
  v
HoloLens hand tracking -> fingertip proxy -> planar projected cursor (X/Y only)
  |                                         |
  +------------------- Unity Shape2DDetector (2D filled area + depth tolerance)
                            |
                            v
                    Shape2DHapticController
                            |
                  Unity logical index motor M1
                            |
            ExperimenterTCPServer: SHAPE2D:STATUS (Wi-Fi TCP)
                            |
                            v
              Windows experimenter Python application
          (validates 13-field status; safety gates; 12-trial controls)
                            |
                USB serial: PING/OFF/M2:0..100
                            |
                            v
                     Seeed XIAO ESP32-S3
                            |
                  I2C SDA GPIO5, SCL GPIO6
                            |
                            v
                     PCA9685 at address 0x40
                            |
                  PWM channel LED2 (active-low)
                            |
                   Appropriate motor drive stage
                            |
                  RIGHT index-finger vibration motor
```

**Note on the actuator path:** the project's historical tests sometimes connected a motor directly to PCA9685 LED2. The PCA9685 is a PWM controller, not a power motor driver. The actual current driving stage, motor supply, motor disable switch and final wiring must be verified in the current hardware. This handover does not assume that a rated external driver was installed. The developer has since reported the shutdown problem resolved, but there is not a reviewed electrical drawing and final acceptance-test record in the supplied snapshot.

### 4.1 Machine and network settings (historical reference only)

| Parameter | Last seen in recovered Python code | Verify at lab startup |
|---|---|---|
| Windows project root | `C:\Users\nwors\Unity\Haptic3D` | Confirm repo path and active branch |
| Python apps directory | `ExperimenterApp\Shape2D` | Confirm files on disk match handover snapshot |
| HoloLens TCP endpoint | `192.168.1.48:5055` | IP can change; verify device/network connectivity |
| ESP32 USB COM port | `COM3` | Re-enumerate Device Manager; may change |
| Serial baud | `115200` | Must match flashed sketch |
| ESP32 -> PCA I2C | GPIO5 SDA / GPIO6 SCL | Physical connections and 3.3-V logic supply |
| PCA9685 address | `0x40` | Verify address scan and any solder jumpers |
| PWM frequency | `1000 Hz` | Actual flashed firmware and signal measurement |
| Heartbeat cadence | ~250 ms | See actual Python settings; watchdog 1500 ms |
| Study hand | `RIGHT` | Fixed by study; no per-person selection |

**Network architecture:** The HoloLens and experimenter computer must be on a network with permitted TCP reachability. The ESP32 appears as a USB serial device on the experimenter Windows computer. The HoloLens does not directly own that Windows COM port. TCP `OK` generally indicates an accepted/queued command, **not** a completed Unity state transition; both GUIs subsequently poll `SHAPE2D:STATUS` to confirm the expected transition.

## 5. Hardware and electrical reference

### 5.1 Shape2D single-motor rig

| Item / net | Current Shape2D reference | Comments |
|---|---|---|
| Controller | Seeed Studio XIAO ESP32-S3 | Some earlier bench tests used SparkFun ESP32-S2/S3 Thing Plus; don't confuse prototype versions |
| PWM controller | PCA9685 | Address `0x40`, I2C from ESP32 |
| SDA/SCL | GPIO5 / GPIO6 | As set in current sketch |
| PCA9685 VDD | **3.3 V logic power** | Equivalent to chip logic VCC, not the motor's load supply |
| PCA9685 VSS | Ground | Shared logic/reference ground, as required by chosen driver topology |
| PCA9685 V+ if breakout has one | External motor/servo supply rail | Distinct from VDD; confirm specific breakout or custom PCB |
| Index output | LED2, firmware `M2` | Active-low: full HIGH is OFF; full LOW is ON |
| Vibration motor | Adafruit #1201 was discussed | Verify final exact motor and loaded current |
| Motor driver / disable | **Undocumented in current source snapshot** | PI/engineer to verify current-rated stage and independent shutdown |
| Suggested series resistor | 220 ohms was discussed with the PI | Its actual intended circuit position and performance were **not finalized**; don't place across VDD/VSS or assume it is a sufficient motor driver |

**Electrical caution:** The PCA9685's VDD and VSS labels are logic supply and ground; V+ on a particular breakout is a separate power rail. A resistor in series with a motor's positive lead does not magically convert an I2C PWM output into a safe high-current motor drive. Determine actual load current, rated driver stage, flyback protection (if needed), power/ground configuration and physical OFF control before powered participant operation. Measure the dynamic circuit under load—not just DC rails at idle.

### 5.2 Parent RE:GAIN glove platform (do not conflate with Shape2D)

Broader RE:GAIN work includes a **five-finger** wearable board with individually controllable haptics and planned flex/bend sensing, plus **five WS2812B RGB LEDs** and a **20-pin magnetic pogo connector**. Reported examples are five LEDs numbered 1–5 from thumb to pinky and haptics numbered 6–10 in the multi-actuator serial tester. These numbers are **not** the same as Shape2D's single physical `M2` channel. Separate code configurations exist and should not be swapped into Shape2D without explicit migration.

Historical design notes: approximately **33 × 35 mm** double-sided custom PCB; magnetic pogo connector female on PCB; nominal ~1.75-mm pin pitch, ~3.00-mm row spacing, 0.8-mm contact diameter and ~19-mm outside pin-1-to-pin-10 width. Contact orientation in design discussion: top-right `TP1`, bottom-right `TP10`, top-left `TP11`, bottom-left `TP20`; a test example mapped J1 pad 15 to TP15. These are **prototype measurements**, not guaranteed fabrication-ready footprints. Custom housing work included taller supports for the MCU board, a more forgiving magnetic slot, internal cable routing and a larger USB-C channel. Only the connector portion was intended to be separately printed in one design iteration.

December 2026 separate hardware notes: an ESP32 board mounted in the RE:GAIN PCB received 3.3/5-V power but Windows reported USB descriptor failures (`Code 43`) and disconnected-device history (`Code 45`). The developer indicated the MCU would need to be fully removed from the PCB for further isolation. **Do not assume this is the same hardware fault as the November Shape2D COM3 disconnects.** Confirm which physical PCB and MCU is on the bench.

### 5.3 Measurement and bench equipment

Reported tools include a digital multimeter and oscilloscope. For a new maintainer, prioritize a verified I2C bus, ground reference, power at VDD under load, output PWM, USB power stability, and actuator state when the firmware says OFF. A USB-to-UART adapter had been considered as a diagnostic workaround for USB enumeration problems but is not evidence that a working debug port is installed.

## 6. ESP32 firmware: behavior, serial API and failover

**Recovered source:** `source_snapshot/ESP32/REGAIN_Shape2D_ESP32_Reviewed.ino` (a reviewed candidate sketch, not confirmed flashed binary). Uses `Arduino.h`, `Wire.h`, `Adafruit_PWMServoDriver.h`, and ESP32 reset reporting. Board target is the XIAO ESP32-S3; use compatible Espressif core and Adafruit PCA9685 library revisions. **Never upload a different multi-motor RE:GAIN bench sketch to the Shape2D controller without rechecking mapping and Python compatibility.**

### 6.1 Arduino / USB serial commands

| Command sent from laptop | Expected response / meaning |
|---|---|
| `PING` | `PONG`; refreshes firmware heartbeat |
| `STATUS` | `STATUS:M2=<0–100>,PCA=<OK|ERROR>,WATCHDOG=<OK|EXPIRED>,FAULT=<YES|NO>,OFF_PENDING=<YES|NO>` |
| `OFF` | `OK:OFF` only after the PCA9685 OFF-register write is acknowledged; otherwise an error |
| `M2:0` | `OK:M2:0` on acknowledged OFF write |
| `M2:60` | `OK:M2:60` on successful write; illustrative 60% requested output |
| `M2:100` | Full active-low motor drive request; not a recommended routine test level |
| `DIAG?` | Firmware-specific reset reason, I2C acknowledgment code, initialized flag, count of PWM writes/failed writes and OFF retries |
| Unsupported command | `ERROR:UNKNOWN_COMMAND` |
| Malformed `M2:` value | `ERROR:INVALID_INTENSITY` |

The firmware's active-low PWM logic treats **full HIGH as OFF** (`pwm.setPWM(2,4096,0)`) and **full LOW as ON** (`pwm.setPWM(2,0,4096)`). Partial intensity maps to an inverted PWM duty value. I2C is initialized at **100 kHz** and PWM frequency set to **1000 Hz**. Only LED2 is used in the single-motor sketch.

### 6.2 Watchdog and recovery states

- `WATCHDOG_MS=1500`: without a fresh heartbeat after nonzero intensity, OFF is requested.
- `OFF_RETRY_MS=250`: if OFF cannot be confirmed by an I2C acknowledgment, retry without allowing further ON commands.
- `RETRY_LOG_MS=1500`: rate-limits repeated `WARN:OFF_RETRY_FAILED` reports.
- `ready`, `fault`, `timedOut` and `offPending` are **software state variables**, not independent physical motor sensors.
- A successful `writeOff()` clears the pending/fault state; a failed I2C write latches `offPending` and disarms further ON requests. Python similarly requires verified OFF acknowledgment and safety gates before sending ON.
- Opening a USB serial port can coincide with device reset/re-enumeration depending on board configuration. The reviewed sketch reports `BOOT:RESET_REASON` and accepts `DIAG?` for diagnosis; interpretation requires the exact build/core.

**Critical nuance:** `PCA=OK`, `OK:OFF`, and a successful low-level write imply a successful **communication operation**, not a galvanically independent measurement that the motor supply was removed. Even if the motor visually or audibly stops, record what was physically tested. Any design review must include the physical disable path.

**Illustrative offline bench sequence** (only with motor power isolated):

```text
Serial Monitor: 115200 baud, Newline
PING        -> PONG
STATUS      -> STATUS:M2=0,...
DIAG?       -> DIAG:RESET_REASON=...,I2C_PROBE=...
M2:60       -> OK:M2:60
(wait >1.5 s with no PING)
             -> WATCHDOG:TIMEOUT:OFF_REQUESTED
             -> WATCHDOG:TIMEOUT:MOTOR_OFF
STATUS      -> STATUS:M2=0,PCA=OK,WATCHDOG=EXPIRED,FAULT=NO,OFF_PENDING=NO
```

A watchdog expiration alone is not a failure: Arduino Serial Monitor does not automatically send the `PING` messages that the Python application sends. Bench output and in-study behavior therefore differ. Repeated I2C errors require checking the I2C/power/load/driver arrangement rather than suppressing fault checks in firmware.

## 7. Unity/HoloLens subsystem

### 7.1 Recovered files and responsibilities

| Script | Purpose | Important caution |
|---|---|---|
| `Shape2DTrialManager.cs` | Owns trial sequence, T0–T3 block state, Prepare/Start/End/response transition and haptic enable/disable | Requires internal completion marker after END before next Prepare |
| `Shape2DDetector.cs` | Determines 2D filled-shape contact using fingertip coordinates transformed to interaction-plane local space | Visual size and mathematical containment must match |
| `ExperimenterTCPServer.cs` | Receives TCP commands, returns 11-field legacy Haptic3D and 13-field Shape2D status, bridges commands to managers and logger | **Use the companion ARM-capable version in this handover**, not the incompatible standalone file; retains some legacy CSV-worded comments |
| `Shape2DLogger.cs` | **In-memory coordinator**, validates session token/arm and trial sequence state; **no Shape2D file I/O** | Recovered from companion ZIP; must be paired with correct TCP server |
| `Shape2DPlanarCursor.cs` | Projects source fingertip X/Y onto fixed plane-local Z for rendering/detection | Must be separately connected; does not alter tracker source transform |
| `Shape2DCurrentHapticShapesBuilder.cs` | **Unity Editor-only** generator for eight 2D meshes/renderers and Inspector assignments | Store in `Assets/Editor`; do not put `UnityEditor` references into runtime scripts |
| `Shape2DHapticController.cs` | Haptic activation and Unity logical M1 intensity | **Not in recovered source snapshot**; obtain from actual Unity Assets |
| `Shape2DWorkspaceBoundary.cs` | Workspace containment, optional warning | **Not in snapshot**; preserve safety/ready logic even if visual warning hidden |
| `Shape2DStartMarker.cs` | Start-position detection | **Not in snapshot**; its depth/proximity must align with projected cursor |
| `Shape2DWorkspaceCalibration.cs` | Positions/rotates interaction workspace relative to participant | **Not in snapshot**; inspect in Unity scene |
| `HoloLensFingertipProxy.cs`, tracker scripts | Source right-hand fingertip position | **Not in snapshot**; verify right-hand selection and update order |

### 7.2 Likely Unity hierarchy

The last provided scene description showed a hierarchy resembling:

```text
Shape2D
└── Shape2DExperiment
    ├── Shape2DTrialManager
    ├── ShapeInteractionPlane
    └── CurrentHapticShapes
        ├── Shape_Square
        ├── Shape_Circle
        │   └── Circle_render (older scene variation)
        ├── Shape_Triangle
        ├── Shape_Diamond
        ├── Shape_Pentagon
        ├── Shape_Hexagon
        ├── Shape_Trapezoid
        └── Shape_Star
```

This is a remembered working hierarchy, not a reconstructed Unity scene. Check for prefab overrides, duplicates and scene-specific names before binding references. A `Shape2DCurrentHapticShapesBuilder` menu utility can create/update mesh assets under `Assets/Shape2DGenerated`, align visuals to the detector and assign eight GameObject refs in the Trial Manager. It preserves existing children and may update existing assets; back up the scene and save after running it.

**Required Inspector relationships to verify:**

- TrialManager -> Detector, HapticController, WorkspaceBoundary, StartMarker and each of the eight `Shape_*` render roots.
- Detector -> the **projected** fingertip Transform rather than an unrelated free-3D marker.
- Boundary and StartMarker -> correct projected fingertip and corresponding interaction coordinate frame.
- PlanarCursor -> original tracked source, separate projectedSphere, ShapeInteractionPlane and optional handTracker.
- TCP server -> current TrialManager, in-memory logger, HoloLens fingertip proxy, calibration and any legacy references still used.
- Shape2DLogger -> TrialManager reference, `enableLogging` true (means **protocol coordinator armed**, not on-device CSV writing).
- No `CylinderSilhouette` in shape enum, stimulus pool, Python allowed-shape list or visual hierarchy.

### 7.3 Geometry and update order

`Shape2DDetector` converts the world fingertip position with `transform.InverseTransformPoint(fingertip.position)`; shape containment is evaluated on local X/Y. The recovered default dimensions are **0.15 m square width/height**, **0.075 m circle radius**, **0.15 m triangle width/height**, and approximately **0.15 m** bounding dimensions for additional shapes. `planeDepthTolerance=0.02 m` to enter contact; `planeExitTolerance=0.03 m` to remain in contact; `shapeExitMargin=0.005 m` supplies edge hysteresis. Polygonal shapes use point-in-polygon and edge-distance tolerance as appropriate.

The recovered planar cursor is marked `[DefaultExecutionOrder(150)]`; Detector is `[DefaultExecutionOrder(200)]`. It projects only X/Y while setting local Z to approximately `-0.008 m`. The negative sign was selected for an earlier workspace orientation and **must be checked against the actual face normal**. If another tracker updates later or the projected sphere is at the wrong depth, the detector can report no contact even when a cursor visually overlaps the shape. Source tracker and projected cursor must remain separate transforms, or feedback can contaminate tracking.

If shapes are too large for HoloLens field of view, **do not shrink only the rendered mesh**: adjust the detector's geometric dimensions and rebuild/synchronize the visual assets together. The HoloLens FOV and apparent placement depend on the actual scene, start-marker calibration, and distance. The `workspaceVisualRenderers` field lets the manager hide only visual backdrop/guides without disabling tracking or boundary components. Disabling a warning-text GameObject is not equivalent to bypassing workspace readiness.

**Visibility invariant:** current TrialManager determines show/hide per block. T0 shapes are visible while active and the motor is OFF. T1–T3 are haptic-only and should hide identifying renderers; physical collision/detection logic remains active. Test-mode visuals are restricted to the familiar Square/Circle/Triangle selection commands in the supplied troubleshooting UI even though eight are in the study pool.

### 7.4 Trial-state machine and logger dependency

State is `Idle -> Prepared -> Active -> Complete`, with a separate test mode. The manager will not `PrepareNextTrial()` after a completed trial until its `responseRecorded` internal flag becomes true. Current Python applications satisfy that legacy compatibility requirement using **non-answer markers** after confirmed `END`:

- Participant app sends `SHAPE2D:RESPONSE:MANUAL_PAPER`.
- Troubleshooting app sends `SHAPE2D:RESPONSE:TEST_DONE`.

The compatible TCP server passes those tokens to the in-memory `Shape2DLogger.RecordShape2DResponse(...)` and then `TrialManager.RecordResponse(...)`. In-memory `participantResponse` fields may therefore contain a **protocol marker rather than the actual participant's answer**. Do not analyze those software values as research data. The actual spoken answer exists **only on the coded paper response sheet**. The current server still calls several methods with stale names and comments such as 'CSV write failed'; the companion logger implements these as in-memory validation, so comments do not imply current disk writes.

**Compatibility finding: a separate 1,557-line `ExperimenterTCPServer.cs` recovered in the working directory does NOT contain the `SHAPE2D:LOGGER:ARM` command handler. Both simplified Python GUIs send that command, so this standalone server is incompatible as-is. The handover intentionally bundles the 1,586-line companion server from `REGAIN_Shape2D_Laptop_Logging.zip` alongside the corresponding in-memory `Shape2DLogger.cs`. Verify the actual Unity project has this compatible pair and only one definition of `ExperimenterTCPServer` and `Shape2DLogger`; a stale HoloLens deployment will not gain ARM support until rebuilt and redeployed.**

**Important edge case:** a programmatic `SHAPE2D:RESPONSE` succeeds only after the prior trial is in the `Complete` state and the logger has an ended trial to acknowledge. The GUI waits for a confirmed `COMPLETE` status before sending the marker. If progression stalls, inspect both the logger arm state and the internal answer-status field rather than adding a manual answer-entry control.

## 8. HoloLens TCP command protocol

The TCP server exchanges newline-delimited text with the Windows Python application at the configured network endpoint. The server's `OK` reply confirms the command was received/queued, while client status polling confirms the Unity state changed. The **legacy Haptic3D `STATUS` packet has 11 fields**; the dedicated `SHAPE2D:STATUS` packet has **13**. Do not silently change the field count.

### 8.1 Command reference

| Command | Purpose |
|---|---|
| `SHAPE2D:STATUS` | Return dedicated 13-field Shape2D snapshot |
| `SHAPE2D:PARTICIPANT:PAPER_SESSION` | Establish fixed participant protocol token; not an actual study ID |
| `SHAPE2D:LOGGER:ARM:PAPER_SESSION` | Arm in-memory coordinator for the session |
| `HAND:RIGHT` | Select study's right-hand tracking; old server may still accept LEFT, but the study must not use it |
| `SHAPE2D:TRIAL:PREPARE` | Advance one trial if state/arm checks pass |
| `SHAPE2D:TRIAL:START` | Activate a prepared trial |
| `SHAPE2D:TRIAL:END` | End an active trial and disable haptics |
| `SHAPE2D:RESPONSE:MANUAL_PAPER` | Internal completion marker only; no participant answer saved |
| `SHAPE2D:CALIBRATE` | Experimenter-only workspace calibration |
| `SHAPE2D:TEST:ENTER` / `EXIT` | Enter or exit experimenter test mode (before trial 1) |
| `SHAPE2D:TEST:SQUARE` / `CIRCLE` / `TRIANGLE` | Select familiar test stimulus |
| `SHAPE2D:TEST:HAPTICS:ON` / `OFF` | Experimenter-only haptic test flag |
| `SHAPE2D:EMERGENCY` | Best-effort Unity emergency stop command; also cease Python heartbeat and request serial OFF |

The troubleshooting GUI substitutes `TEST_DIAGNOSTIC` for its session token and `TEST_DONE` for the completion marker. The two programs must **not** run at the same time or share the COM port. Restart Unity and the GUI when changing between participant and troubleshooting sessions: the logger rejects changing an armed token mid-session.

### 8.2 Shape2D status packet map (zero-based fields)

```text
STATUS | trial | total | condition | stimulus | state | espStatus
       | motorOverall | motor1 | motor2 | motor3 | responseOrTestFlag | participantReady
```

| Position | Value examples | Meaning |
|---|---|---|
| 0 | `STATUS` | Packet discriminator |
| 1 | `0`–`12` | Current Shape2D trial index |
| 2 | `12` | Total trials; Python requires exactly 12 |
| 3 | `None`, `T0`–`T3` | Condition consistent with trial index |
| 4 | `Square`, `Diamond`, `None` | Current stimulus; participant display is experimenter-only |
| 5 | `IDLE`, `PREPARED`, `ACTIVE`, `COMPLETE`, `TEST MODE`, `EXPERIMENT COMPLETE` | State |
| 6 | ESP32/Unity status string | Legacy Unity-side status; not a substitute for laptop serial verification |
| 7 | `0`–`100` | Overall logical motor intensity |
| 8 | `0`–`100` | **Unity logical motor M1: right index stimulus** |
| 9 | `0`–`100` | Unity motor M2 (not physical PCA LED2) |
| 10 | `0`–`100` | Unity motor M3 |
| 11 | `NONE`, `PENDING`, `RECORDED`, `TEST_ON`, `TEST_OFF` | Internal progression/test-haptics state |
| 12 | `0` or `1` | Unity participant-ready flag |

The GUI validates the thirteen fields and checks trial/condition, allowed shape, answer state, and motor range. A stale, malformed or unexpectedly short `STATUS` must **disarm** haptics rather than be treated as valid contact. Unity's `motor1` value is mapped to physical serial `M2:x`; the remaining logical values are not intended to activate unrelated Shape2D glove channels.

## 9. Python applications and data boundaries

### 9.1 Participant control: `Shape2D_Participant_Collection.py`

This is the study operator's application. The recovered current simplified version has **538 lines** and lives in the source bundle under `source_snapshot/Python/`.

- GUI displays HoloLens connection, ESP32 verification, motor status, current trial, condition, experimenter-only shape and state.
- Controls include **PREPARE, START, END (motors OFF), Reconnect ESP32, Motors OFF, EMERGENCY STOP**.
- **No participant ID input, spoken-answer dropdown, CSV writer, technical diagnostic log, calibration controls or development shape test buttons.**
- Uses fixed `PAPER_SESSION` token with matching `SHAPE2D:LOGGER:ARM` request. No actual coded study ID is sent to Unity.
- Automatically supplies `MANUAL_PAPER` after a confirmed `END`, solely to make the older Unity trial state machine advance. **This is not the participant answer.**
- Forces `STUDY_HAND='RIGHT'`; does not present a hand chooser.
- Requires accepted Unity state, successfully acknowledged serial OFF, a verified serial connection, fresh nonzero logical M1, and active T1–T3 haptics arming before sending physical serial ON.
- No research files are created by this Python program. Paper sheets and approved questionnaires are the data collection tools.

**Launch on Windows (after installing Python 3 and pyserial):**

```powershell
cd C:\Users\nwors\Unity\Haptic3D\ExperimenterApp\Shape2D
python -m pip install pyserial
python Shape2D_Participant_Collection.py
```

Do not run this for participant procedures before the IRB authorizes the study. Reconfirm actual PC folder, HoloLens address and COM port first.

### 9.2 Troubleshooting: `Shape2D_Test_Troubleshooting.py`

Development-only program recovered from the later `REGAIN_Shape2D_Troubleshooting_Cleanup.zip` (the handover copy). It is separate from the participant app and preserves the ability to reproduce T0–T3 without collecting participant research data.

- Test mode supports **CALIBRATE**, ENTER/EXIT TEST MODE, manual Square/Circle/Triangle selection, and Enable/Disable Test Haptics.
- Also simulates the full twelve-trial progression using a fixed `TEST_DIAGNOSTIC` protocol token and the internal `TEST_DONE` completion marker. It **automatically advances internal Unity response state after END is confirmed**.
- No participant-ID field or manual response recording is required; no results/sequence CSVs are generated.
- Writes diagnostic entries such as `TX OFF`, `RX OK:OFF`, `PCA9685_WRITE_FAILED`, COM enumeration, and `HAPTIC_GATE` reason to `shape2d_hardware_diagnostics.log` **beside the Python script**. This is for technical logs only; do not enter subject identifiers or answers into diagnostics.
- The diagnostic haptic gate can distinguish zero Unity M1 intensity, an unarmed trial, an unverified ESP32 connection, stale Unity status, pending command or emergency state and an allowed activation.

**Launch:**

```powershell
cd C:\Users\nwors\Unity\Haptic3D\ExperimenterApp\Shape2D
python Shape2D_Test_Troubleshooting.py
```

**Source/version caveat:** multiple earlier scripts exist (`experimenter_control_shape2d_watchdog(4).py`, `experimenter_control_12Trials_shape2d.py`, old laptop logging GUI and old diagnostic variants). These are **historical branches**, not alternatives to run during current research. Match deployed script contents, not merely filenames.

### 9.3 Required dependencies and concurrency

- Python 3, standard modules `tkinter`, `socket`, `threading`, `queue`, `time`, and the external `pyserial` package for USB serial.
- Windows machine and HoloLens should have working TCP connectivity at the configured address/port; host firewall and Wi-Fi isolation can block the traffic.
- **Only one** Python experimenter GUI owns COM3 and the Shape2D session at a time. Close Arduino Serial Monitor before launching Python, and vice versa.
- Both apps use worker threads for TCP so GUI remains responsive; serial motor commands and state verification are managed by the GUI. Avoid 'quick' modifications that remove status/command confirmation or allow stale haptic commands after END/emergency.

## 10. Data, logs, retention, and source control

### 10.1 Current participant study recording rules

| Record | Collected? | Owner / location |
|---|---|---|
| Coded study ID | Yes | Paper study sheet only; not Python participant GUI |
| Presented shape per trial | Yes | Researcher transcribes experimenter-only Unity display onto coded paper form |
| Participant spoken shape | Yes | Researcher writes paper response after END |
| Correctness | Yes | Scored on paper with approved rules |
| Condition and trial number | Yes | Paper form; 12 numbered trials |
| Pre/post questionnaires | Planned | PI/IRB-approved paper questionnaires, coded study ID |
| Participant name | Consent/payment records only as required | Separately stored, restricted paper documents |
| CSV sequence/results | **No** in current participant workflow | Old laptop CSV versions are archived, not study defaults |
| `shape2d_hardware_diagnostics.log` | **No** for participant sessions | Troubleshooting app only, local development folder |
| Audio/video/HoloLens screen recording | **No** under current study plan | Not included unless separately approved |
| Legacy Haptic3D local logs | Potentially, if old `TrialLogger` still active | **Audit Unity scene**; do not assume Shape2D logger controls Haptic3D files |

The in-memory `Shape2DLogger.cs` does not write files. However, an older independent Haptic3D `TrialLogger.cs`, another Unity component, or a mistakenly launched old Python CSV script could still write logs. Before running any participant session, audit active Unity scene components, file I/O calls and Windows processes to verify the intended **no participant CSV / no HoloLens data export** setup.

**Privacy and retention:** the exact locked location and room number for coded forms and signed consent/payment records, whether any identity-to-code linkage is created, and the retention/destruction schedule **require PI/IRB sign-off**. Don't put identifiable records, raw research responses, consent scans or subject-linked data in a GitHub repository. The study's confidentiality/withdrawal terms must be identical across application, consent, protocol, script and forms.

### 10.2 Repository hygiene

The earlier `.gitignore` guidance included research output folders and `*.log`; its optional `*.csv` blanket can also hide legitimate configuration assets. Prefer targeted exclusions for research data plus diagnostics; confirm actual filenames and whether any data was ever committed. Example policy-oriented entries (adapt to repo structure):

```gitignore
# RE:GAIN / Shape2D generated research data and diagnostics
**/REGAIN_Shape2D_Data/
**/REGAIN_Shape2D_Test_Data/
**/Shape2D Test Data/
**/Haptic3D Test Data/
**/shape2d_hardware_diagnostics.log
**/Shape2DResults.csv
**/Shape2DSequence.csv
# Optional only when no tracked data/config CSVs are needed: *.csv
```

`.gitignore` doesn't erase earlier tracked/committed files or history. If sensitive participant files have been pushed, escalate through the PI and institutional data procedures rather than assuming a normal commit deletion resolves exposure. Avoid copying log files into public AI prompts or the handover bundle. The handover snapshot provided here intentionally excludes participant data and diagnostic log contents.

## 11. Development, build and deployment workflow

### 11.1 Reconstruct the environment before editing

1. Obtain the **actual Unity repository** from the lab Windows computer (historically `C:\Users\nwors\Unity\Haptic3D`); collect current Git branch/commit, Unity Editor version, MRTK/HoloLens package versions, scene and prefab references. Those are **not** present in this snapshot.
2. Make a repository backup or new branch before replacing scripts. Do not copy all archived versions of a C# class into `Assets` simultaneously: duplicate definitions will break builds.
3. Compare the live project with the **companion `ExperimenterTCPServer.cs` and `Shape2DLogger.cs`** in the handover snapshot. Confirm `SHAPE2D:LOGGER:ARM` support and 13-field `SHAPE2D:STATUS`. A separate recovered standalone TCP server lacks the ARM handler and cannot be used unchanged with simplified Python apps.
4. Open the required Shape2D scene; inspect the Hierarchy and every public Unity Inspector reference. Verify all eight shapes, right-hand source, projected cursor, trial manager and in-memory logger.
5. If regenerating visuals, use `Assets/Editor/Shape2DCurrentHapticShapesBuilder.cs` via `Tools > Shape2D > Build CurrentHapticShapes` after selecting `CurrentHapticShapes` in the Unity Editor; check mesh scaling/detection alignment and save the scene.
6. Resolve all Unity Console compilation, missing-reference and asset errors before building. Preserve other Haptic3D scripts unless intentionally migrating them.
7. Build for the HoloLens model and correct Unity/UWP toolchain actually used in the lab. **The project snapshot does not contain a reproducible Unity Editor/SDK version manifest**, so obtain it from the repo or lab machine instead of guessing settings.
8. Deploy the new build to HoloLens and verify that the running binary—not just the Unity Editor—returns the expected `SHAPE2D:STATUS` and responds to `SHAPE2D:LOGGER:ARM`. An update to local C# files alone does not update an installed HoloLens app.
9. Upload the verified single-motor firmware sketch to the correct XIAO ESP32-S3 and capture the compiled sketch/core/library versions. Confirm the COM port, `PING/PONG`, `OFF`, `STATUS` and `DIAG?` with motor power isolated before any supervised loaded checks.
10. Use either the participant or troubleshooting Python application, never both, after verifying its hard-coded IP and COM settings. Keep the actual deployed source and firmware revision/commit in an equipment-version log **without participant data**.

### 11.2 Bench startup (no human participant)

```text
[ ] Verify current lab computer, Wi-Fi and HoloLens IP; confirm port 5055.
[ ] Inspect right-hand glove, actuator driver, ground, I2C VDD, motor power and OFF method.
[ ] Inspect current Unity scene: 8 shape roots, detector, cursor, tracking and logger refs.
[ ] Confirm Python/Unity both support SHAPE2D:LOGGER:ARM and 13-field status.
[ ] With motor power isolated, verify ESP32 USB recognition and stable serial.
[ ] PING -> PONG; OFF -> OK:OFF; STATUS -> ready/no pending fault.
[ ] Confirm T0 motor OFF and visible shapes; T1-T3 hidden shapes.
[ ] In troubleshooting app, confirm calibration and right-index active-area detection.
[ ] Exercise END/emergency/connection-loss handling and independent shutdown.
[ ] Verify no participant research CSV, identifiable logs or HoloLens Shape2D files.
[ ] Document controlled bench test results and unresolved deviations.
```

### 11.3 Participant startup (only after IRB authorization)

Use the finalized PI/IRB-approved protocol and script **instead of treating this technical handover as a consent document**. Prepare the coded paper form and questionnaires, verify right-hand-only setup and motor-OFF behavior, run **only** `Shape2D_Participant_Collection.py`, and confirm each trial's shape/answer was transcribed on paper. Do not use the troubleshooting app during participant data collection. The current Python code has **no participant-ID text field** by design.

## 12. Troubleshooting guide: symptoms, evidence, and next check

| Symptom / log | What it does and does not establish | Next diagnostic / action |
|---|---|---|
| Python repeatedly transmits `TX OFF`, with `OK:OFF`, but no `TX M2:...` ON command | ESP32 is not being asked to vibrate. This is a **software gating/Unity contact/condition** issue, not proof the motor is defective | Use troubleshooting `HAPTIC_GATE` entries; check active T1–T3, confirmed START, fresh status, nonzero Unity M1, right-hand tracking, plane contact and connection verification |
| Unity state says `ACTIVE`, motor still OFF | Can be normal in T0 or while fingertip is outside shape; also possible stale cursor or unarmed Python gate | Check current condition, `motor1` status field 8, detector `touchingBoundary`, depth from plane and Python `serial_verified`/`haptics_armed` |
| No haptics in T1 but manual test shapes work | Trial-mode arming or participant interaction differs from test mode | Confirm automatic START transition acknowledged, that trial 4 was prepared, Unity M1 changes inside shape, and no stale `TEST MODE` state |
| `ERROR:PCA9685_WRITE_FAILED` on `OFF` | I2C write failed; firmware cannot verify OFF | Check current I2C supply/bus, motor drive path, connections and `DIAG?`; don't suppress failed-ack safety gate |
| Repeated `WARN:OFF_RETRY_FAILED` | Firmware is retrying OFF while communication failure persists | Isolate load, monitor VDD/SDA/SCL and verify return to `OFF_PENDING=NO`; do not treat printed warning as proof motor continues running |
| `STATUS:M2=0,PCA=OK,WATCHDOG=EXPIRED,FAULT=NO,OFF_PENDING=NO` | Firmware has acknowledged an OFF after heartbeat timeout | Verify physical OFF separately; watchdog expiration is expected after standalone `M2:60` with no PING |
| Windows `SerialException`, `ClearCommError`, `WriteFile failed`, COM port disappears | USB serial device dropped/re-enumerated; not necessarily a deliberate firmware shutdown | Record ESP32 reset reason, USB power/cable/connector, MCU driver and Device Manager status; check motor load correlation |
| `COM3` unavailable | Port name is stale, disconnected, or owned by another program | Check Windows Device Manager and `python -m serial.tools.list_ports`, then close Arduino Serial Monitor/other Python windows |
| `ERROR:UNKNOWN_COMMAND` | Serial input unrecognized, often malformed text or monitor settings | Send exact newline-terminated commands at 115200; log actual input before altering firmware |
| `ERROR:INVALID_INTENSITY` | `M2:` value contained invalid text or exceeded 100 | Inspect GUI serialization and manual command entry, without relaxing range validation |
| Python times out after `SHAPE2D:LOGGER:ARM` | TCP server version may be incompatible or server/Unity state invalid | **Check that deployed TCP server contains `SHAPE2D:LOGGER:ARM` handler** and paired logger; old standalone server lacks it |
| END acknowledged but PREPARE stays disabled | Unity still needs protocol-only completion marker or failed state confirmation | Check 13-field status[11] `PENDING` -> `RECORDED`; verify only after END; don't re-add digital participant responses |
| Visual shape and haptic boundary disagree | Renderer geometry and detector mathematical dimensions diverged | Verify matching 0.15-m dimensions and root scales; rebuild visuals from detector after checking scene |
| Cursor appears on shape but no contact | Z separation, updater execution order, wrong trackedSource or right-hand tracking failure | Check projected cursor local Z, detector depth tolerance, parent transforms, tracking validity and active face orientation |
| USB descriptor error `Code 43` on later PCB | Host cannot enumerate USB device; independent of GUI haptic-gate logic | Isolate the board/MCU, compare powered standalone MCU, inspect USB D+/D- and protection; don't assume original COM3 workaround solves this PCB |
| Python UI says ESP32 connected while motor stays off | Connection verifier succeeded but no trial ON command or valid physical drive may exist | Check `TX M2:n`, PWM output and coil/load behavior; connection alone does not imply haptics enabled |

### 12.1 Documented historical incident sequence

- **Oct 21, 2026:** old Haptic3D CSV data and local app folder showed earlier logging. Later work moved first to laptop CSVs, then to **paper-only** participant Shape2D collection. Old CSV files are not current participant data architecture.
- **Nov 4–6, 2026:** tests distinguished Windows serial/ESP32 success when HoloLens was off from network/TCP and trial gating problems. HoloLens historical IP `192.168.1.48`, TCP 5055, ESP32 COM3.
- **Nov 6, 2026:** original Unity source retained legacy CSV and participant-response dependencies. Revised **in-memory logger** and simplified Python apps use protocol tokens and response-completion markers to satisfy state transitions without collecting actual answers electronically.
- **Nov 6 trial logs:** multiple `OFF` writes, intermittent `PCA9685_WRITE_FAILED`, Windows USB serial exceptions and COM disappearances. Logs also showed **no ON (`M2:60`) commands**, so a separate Unity/Python haptic activation gate issue existed.
- **Later standalone firmware tests:** `M2:60` followed by watchdog expired, successful `MOTOR_OFF` and `STATUS:M2=0,PCA=OK,...OFF_PENDING=NO`. Some earlier OFF retries failed intermittently. The developer subsequently reported **the haptic shutdown problem resolved**; the exact corrective hardware/firmware revision and test evidence are **not documented in this handover snapshot**.
- **Nov 16, 2026:** PI-review documents were revised to eight shapes, 12 trials, $10 payment and paper study records. Later right-hand-only questionnaire changes require a cross-document consistency pass.
- **Dec 9, 2026:** in the broader glove PCB work, a mounted XIAO/ESP32 remained powered but was not enumerating properly via USB. Investigation and PCB detachment were discussed; treat this as a separate prototype branch unless the same hardware is explicitly identified.

## 13. Human-subjects and IRBNet documentation status

**State:** preparation phase. There is no established IRB approval in available materials. The PI should review all participant-facing material before submission and no human testing should be treated as research until approval is received.

### 13.1 Current PI-review documentation set in the snapshot

| File group | Snapshot document | Role |
|---|---|---|
| IRB Application | `01_URI_IRB_Application_Updated_PI_Review.docx` | Main human-subjects application |
| Consent | `02_URI_Informed_Consent_Updated_PI_Review.docx` | Written participant consent; still review placeholders |
| Appendix B | `03_Appendix_B_Expedited_Review_Title_Corrected_PI_Review.pdf` | Requested expedited review, category 7 rationale for PI review |
| Appendix E | `04_Appendix_E_Device_Description_Cleaned_PI_Review.pdf` | Custom glove description; **device regulatory/risk classification open** |
| Appendix M1 | `05_Appendix_M1_Consent_Alteration_PENDING_PI_DETERMINATION.pdf` | Possible verbal recruitment/consent alteration; **necessity not established** |
| Recruitment | `06_Shape2D_Recruitment_Flyer_PI_Review.docx` | Recruitment notice; $10 plan |
| Protocol | `07_Shape2D_Research_Protocol_v0.2_PI_Review.docx` | Working study design and paper procedures |
| Researcher script | `08_Shape2D_Researcher_Script_v0.2_PI_Review.docx` | Standardized spoken language and operator cues |
| Paper response form | `09_Shape2D_Paper_Trial_Response_Sheet_Draft.docx` | One coded participant's 12-trial answers and presented shapes |
| Readiness checklist | `10_PI_Submission_Readiness_Checklist.docx` | Open submission decisions |
| Pre questionnaire | `Shape2D_Pre_Study_Questionnaire_v0.2_Right_Hand_PI_Review.docx` | Recreated draft; **not verified identical to lost original** |
| Post questionnaire | `Shape2D_Post_Study_Questionnaire_v0.2_Right_Hand_PI_Review.docx` | Recreated draft; same provenance caution |

### 13.2 Unresolved PI/IRB decisions

1. **Right-hand-only consistency:** the latest questionnaire drafts explicitly mandate the **right hand/right index finger**, but the 16-Nov application, protocol, consent and script still contain generic 'index finger' or 'hand' language. Update all to make the fixed laterality explicit without implying that participants may choose a hand.
2. **Device classification:** decide with PI/URI regulatory staff whether the custom glove is under FDA investigational device requirements, and if so determine appropriate risk/IDE approach. Do not select NSR or IDE-exempt on an assumed basis.
3. **Appendix M1:** normal preliminary study information and an expression of interest are not automatically a consent alteration. Confirm with PI/IRB whether M1 is needed and justify practicability if used. Separate initial verbal recruitment from required formal signed consent.
4. **NSF award attribution:** Shape2D derives from RE:GAIN. The exact financial support, award number, and language about whether Shape2D is directly NSF-funded must be confirmed by PI.
5. **Secure paper-record storage:** supply actual URI campus building/room, cabinet/security, access, coded ID-link policy, payment-record separation, retention period and destruction/withdrawal handling. Avoid fictitious locations.
6. **Questionnaires:** have PI approve the recreated right-hand v0.2 instruments and check whether their actual contents match desired constructs, allowable demographic items, and consent language. Replace approved title/version placeholders in the researcher script.
7. **Practice and scoring:** decide precise non-scored familiarization, response choices, whether a participant is told the full eight-shape list, trial interruptions/repeats, no-response handling and calculation of correctness.
8. **Study procedures and compensation:** confirm 30–45-minute estimate, up to 15 URI students ages 18–65, $10 cash even after withdrawal, eligibility, no-credit/voluntary approach and procedures for remuneration documentation.
9. **Team administrative:** complete CITI human-subjects documentation for key personnel, IRB role classifications, application assurances, training declarations and required funding materials.
10. **Hardware before recruitment:** verify glove electrical shutdown and final powered operation, right-hand tracking, HoloLens visual exposure (no shape leaks in T1–T3), full trial progression and the exact source/binary revisions used in final tests.

**Study documents are not code specifications for overriding software safety.** If trial logic or hardware changes, reconcile the amendment/submission documents and obtain the required PI/IRB review before participant use.

## 14. Acceptance test matrix for a new maintainer

Use a versioned **nonparticipant** test report with date, operator, repo commit, firmware build hash, HoloLens build identifier, hardware/PCB revision, test conditions and actual observations. The checks below are proposed acceptance criteria, not claims that they already passed.

| Test | Pass criterion | Blocking if failed? |
|---|---|---|
| Source compatibility | Exactly one ARM-capable `ExperimenterTCPServer` and paired in-memory logger; Python syntax checks pass | Yes |
| TCP network | HoloLens responds on configured **TCP** endpoint; 13-field Shape2D packet validates; idle/active transitions are fresh | Yes |
| USB serial | ESP32 enumerates stably; PING/PONG; OFF ACK; no serial ownership conflicts | Yes |
| Power and independent OFF | Hardware review confirms appropriate drive, current ratings, actual motor OFF on forced hardware disable and loss of communication | Yes |
| Right-hand-only | Right index finger tracked and correctly projected; left-only input is not used to run study | Yes |
| Visual T0 | Exactly Square, Circle, Triangle in order; visible while active; no vibration | Yes |
| Haptic T1 | Exactly three familiar shapes in randomized order; hidden; nonzero M1 only when inside active filled area | Yes |
| T2 and T3 pool | Each block picks three distinct shapes from eight; cross-block duplicates permitted; no cylinder | Yes |
| Shape geometry | Eight visuals match detector bounds; no cursor-depth phantom contact; no shape information leaks in haptic conditions | Yes |
| Trial state | Prepare/Start/End confirmed; auto completion marker makes next Prepare available without recorded spoken answer | Yes |
| GUI isolation | Participant GUI has no manual shape tests, no ID/answer entries and no CSV/log files; troubleshooting GUI writes diagnostics only | Yes |
| Data recording | Coded paper form captures shape, response and accuracy for all 12; consent/payment records separated | Yes |
| Emergency and disconnect | Serial haptics disarm; physical disable procedure works; no stale reactivation after recovery | Yes |
| Documentation | PI/IRB approves procedures, instrument versions and safety plan before participant use | Yes |

### 14.1 Minimum useful test artifacts

Save **nonidentifying** proof of the Unity scene hierarchy, Inspector references, approved pin mapping, firmware build details, serial `STATUS`/`DIAG?`, HoloLens 13-field packet, T0–T3 bench results, independent motor-OFF validation and a blank/example paper form. Store them in restricted lab engineering documentation, not in a public research-data repository. Use neutral test IDs only; no participant-linked trials.

## 15. Known gaps, contradictions, and what NOT to assume

- **Major compatibility gap found during this handover:** one standalone recovered TCP server is **not ARM-capable**. The bundled snapshot uses its compatible companion from the laptop-logging ZIP, but installed Unity/HoloLens version must be checked.
- **No full Unity project** (scenes, package manifest, prefabs, tracking and haptic-controller source) was provided in this handover session. Do not claim it builds on a specific Editor or HoloLens device without accessing the live repo.
- **No compiled ESP32 firmware build ID** or current electrical schematic is supplied. Reviewed sketch is a strong source reference, not proof of deployed version or current driver topology.
- **Two different software eras coexist in files:** earlier laptop CSV/instrumented Shape2D and current paper-only participant GUI. Do not merge them unconsciously. A companion class named `Shape2DLogger` is retained for coordination despite performing **no disk logging**.
- **Right-hand protocol was clarified after some documents were drafted.** Review the full submission set for ambiguous hand-choice language before finalization.
- **The most recent report says shutdown issue resolved**, but the exact root cause, repair, and repeatability results are not documented. Treat prior PCA9685/USB incident as historical, not necessarily active, while still testing fail-safe behavior.
- **'VDD is VCC' is not 'VDD should power the motor.'** Physical actuation supply must be separated from logic power according to the actual circuit design. A suggested 220-ohm resistor is an unresolved implementation discussion, not an approved schematic change.
- **No live GUI output can establish participant answer accuracy** in the paper-only system; the physical coded sheet is the authoritative source.
- **Current HoloLens IP, COM3 and Unity scene paths are examples**, not discovery mechanisms. Hardware and local paths may differ on another workstation.
- **No current IRB approval or recruitment authorization is established**. PI-reviewed drafts are not approved participant materials.

## 16. Recommended next work, in order

**Priority A — recover and validate the runnable system**

1. Get the lab's current Unity repo/scene, branch and project manifest. Compare installed `ExperimenterTCPServer.cs` with the ARM-capable paired version; rebuild and redeploy the correct one with `Shape2DLogger.cs` if needed.
2. Collect missing tracking, HapticController, workspace and start-marker scripts; confirm right-hand projection and actual Inspector references.
3. Confirm the flashed ESP32 build and current driver schematic; capture nonparticipant USB/I2C/PWM and independent shutdown test results. Record the actual change that resolved the previous haptic failure.
4. Run a complete 12-trial **nonparticipant** end-to-end simulation with the troubleshooting app, then verify the simplified participant app's paper workflow without an actual participant. Check all shape visibility and haptic gate transitions.
5. Freeze known-good source versions; record commit IDs and device build identifiers, and separate historical scripts from the active build.

**Priority B — finish research governance and data procedures**

6. Update the full IRBNet package to explicitly say **right-hand-only** and right-index motor throughout.
7. PI review of device status, Appendix M1, NSF award attribution, storage/retention, exact screening and familiarization details, and recreated questionnaires.
8. Finalize consent, recruitment, standardized script, blank coded paper form and participant withdrawal/payment process; reconcile every document to the same protocol.
9. Verify CITI personnel records and submit for IRB review. Do not recruit or collect research data before authorization.

**Priority C — maintainability**

10. Refactor protocol-only session/completion naming in Unity and Python **only in a coordinated future revision**, with regression tests and PI awareness; do not remove state gates by editing one file in isolation.
11. Document a deployment manifest: Unity version, MRTK/HoloLens build settings, script commit hashes, XIAO board/core, Arduino libraries, firmware binary ID, PCA board revision, power/driver schematic, serial COM and TCP endpoint.
12. Consider moving network/COM settings into an explicit lab-only configuration file once secured and tested; avoid silently changing port/protocol behavior in participant sessions.

## 17. Instructions for an incoming AI agent

> **Mission.** Maintain and safely advance the University of Rhode Island RE:GAIN / Shape2D mixed-reality tactile perception study. Keep its four-condition, 12-trial, eight-shape, RIGHT-index-finger protocol and paper-only participant data workflow intact unless the user and PI expressly approve a change. The two Python programs are purposefully separate; the participant app is simplified, the troubleshooting app retains technical logs. Unity's logical M1 maps to ESP32 serial M2 / PCA9685 LED2. The latest *supplied source snapshot* is in `source_snapshot/`, but actual deployed versions must be verified first. HoloLens/Unity and ESP32 firmware are independent processes. Use the 13-field `SHAPE2D:STATUS` and a companion ARM-capable TCP server plus in-memory logger; an older standalone TCP server lacks `SHAPE2D:LOGGER:ARM`. After END, Python sends an **internal completion marker**, not the participant's response. All actual responses and study IDs go on coded paper. Maintain Haptic3D compatibility where used. Do not bypass OFF confirmation, stale-status checks, or emergency stop. IRB is in preparation; no participant testing until approval. Ask for the exact current file/scene/hardware state before making code changes, explain conflicts, back up sources, and validate behavior using nonparticipant bench tests. Do not claim an electrical fault is impossible because one DC voltage measurement was correct, and don't claim unresolved faults are ongoing when the developer has reported them resolved; report provenance.

**How to use the evidence:**

- **Level 1:** most recent explicit user decisions and the physically observed deployed behavior.
- **Level 2:** actual inspected current Unity/ESP32/Python source from the lab machine, with current repository/version identifiers.
- **Level 3:** PI/IRB-approved protocol and consent once approval is available. Pending drafts describe intent, not permission.
- **Level 4:** this handover's snapshot and archived chat decisions. Verify differences rather than forcing an older implementation.

**Before any AI-generated code revision, identify:** (a) which app/build, (b) exact filename and source revision, (c) what must remain backward compatible, (d) the expected serial/TCP status contract, (e) safety gating, (f) test plan, (g) whether the change affects the IRB description. Produce a full replaceable file when asked and distinguish tests performed by the assistant from tests still needed on the real hardware.

## 18. Handover package, source provenance and readme

This package contains:

```text
REGAIN_Shape2D_Comprehensive_Handover.docx     # Editable research/engineering handover
REGAIN_Shape2D_Comprehensive_Handover.md       # Machine-readable copy for another AI agent
source_snapshot/
  Unity/       # trial manager, 8-shape detector, ARM-capable paired server,
               # in-memory logger, projected cursor, Editor visual builder
  Python/      # simplified paper-only participant app; cleaned troubleshooting app
  ESP32/       # reviewed one-motor firmware source
  IRBNet/      # 16-Nov-2026 PI-review package (not IRB-approved)
  Questionnaires/ # 18-Nov right-hand-only recreated v0.2 drafts
SOURCE_MANIFEST_SHA256.txt
README_START_HERE.txt
```

**Important:** The source snapshot is a **reference collection of recovered candidate files**, NOT a complete ready-to-build Unity project or a certification of any deployed build. The two Python files were extracted from the later simplified/corrected ZIPs; the compatible TCP server and in-memory logger were extracted together from the earlier laptop-logging companion ZIP. The exact code should be compared to the user's working repository before installation or execution. The manifest includes each file's SHA-256 digest so new maintainers can detect accidental alterations.

**Historical sources intentionally not selected as canonical:** older nine-shape protocols, Haptic3D CSV logger, the old 804-line participant experiment GUI, older motor-only bench scripts, older CSV writer and a standalone `ExperimenterTCPServer.cs` without logger ARM support. Preserve these in an archive outside the active code paths if needed for project history.

## 19. Glossary / quick reference

| Term | Meaning |
|---|---|
| RE:GAIN | Broader NSF-related wearable haptic-glove research project |
| Shape2D | Single-motor mixed-reality right-fingertip shape identification experiment |
| Haptic3D | Related earlier or parallel three-dimensional interaction system, with shared server legacy code |
| HoloLens | Microsoft mixed-reality headset executing Unity experiment |
| PCA9685 | I2C-controlled PWM expander/controller at address `0x40` |
| XIAO ESP32-S3 | Microcontroller for serial-to-I2C haptic command bridge |
| VDD / VSS | Logic positive supply / ground on PCA9685 |
| V+ | On some breakout boards, separate external load/servo positive supply rail |
| `M1` vs `M2` | Unity logical motor 1 maps in Python to ESP32 serial motor 2 / PCA LED2 |
| T0/T1/T2/T3 | Four three-trial blocks; visual baseline, familiar haptic, random haptic, random haptic repeat |
| ARM | In-memory logger protocol arming (`SHAPE2D:LOGGER:ARM`) |
| `MANUAL_PAPER` | Internal progression marker, **not** experimental response |
| `TEST_DONE` | Internal testing completion marker, **not** experimental response |
| `OFF_PENDING` | Firmware is still attempting to confirm an OFF write via I2C |
| IRBNet | University research ethics submission platform; current files are drafts |
| PI | Principal investigator responsible for final research/scientific approvals |

---

**End of handover.** The central principle for future changes is to keep **hardware safety, Unity state, Python gating, coded paper records, and PI/IRB-approved participant procedures** synchronized. A change that looks local to one script can have implications for the others.

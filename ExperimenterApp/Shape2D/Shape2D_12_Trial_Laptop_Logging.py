"""Shape2D 12-trial experimenter panel (Python 3 + tkinter + pyserial).

Uses SHAPE2D commands and sends the existing shared HAND:RIGHT command on PREPARE.
Compatible with the Step 5 ExperimenterTCPServer.cs 13-field SHAPE2D:STATUS packet,
which uses TEST_ON/TEST_OFF in field 12 during test mode.
The separate Haptic3D GUI and Unity commands are not modified.
Participant data is written ONLY to this laptop, via shape2d_laptop_csv.py.
Requires updated Shape2DLogger.cs and ExperimenterTCPServer.cs on HoloLens.

NOT a substitute for an independent hardware/firmware haptic fail-safe.
"""

import queue
import re
import socket
import threading
import time
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

from shape2d_laptop_csv import (LaptopSessionLogger, parse_sequence, SHAPES, DEFAULT_OUTPUT_DIR)

try:
    import serial
except ImportError:
    serial = None

# Adjust these for the lab's current network and PC.
HOLOLENS_IP = "192.168.1.48"
HOLOLENS_PORT = 5055
ESP32_PORT = "COM3"
ESP32_BAUD = 115200
# Existing Shape2DHapticController uses logical Unity motor 1 for the index finger.
# Current ESP32 firmware maps M2 to the PCA9685 physical LED2 output.
# Verify the actual PCB wiring before enabling the physical glove.
UNITY_INDEX_MOTOR_SLOT = 1
ESP32_INDEX_MOTOR_SLOT = 2
ESP32_RESET_SETTLE_SECONDS = 2.0
ESP32_CONNECT_REPLY_SECONDS = 1.5
ESP32_REPLY_SECONDS = 0.55

POLL_SECONDS = 0.10  # Active trial / experimenter test mode
IDLE_POLL_SECONDS = 0.30  # Reduces TCP load between trials
WATCHDOG_SECONDS = 1.0
COMMAND_CONFIRM_SECONDS = 3.0
ESP32_HEARTBEAT_SECONDS = 0.25
RESPONSES = SHAPES + ("Unsure", "No Response")
# The experiment always uses the right hand; no per-participant hand selector.
STUDY_HAND = "RIGHT"

# Hardware-only diagnostic log: no participant IDs or Unity trial responses.
HARDWARE_LOG_PATH = Path(__file__).resolve().with_name("shape2d_hardware_diagnostics.log")

def hardware_log(event):
    """Record ESP32/I2C/USB diagnostic information without changing safety state."""
    entry = "{} | {}".format(datetime.now().isoformat(timespec="milliseconds"), event)
    print("[HW]", entry)
    try:
        with HARDWARE_LOG_PATH.open("a", encoding="utf-8") as output:
            output.write(entry + "\n")
    except OSError as exc:
        print("[HW] Cannot write diagnostic log:", exc)


def parse_shape_status(raw):
    """Return validated 13-field shape-specific status; reject legacy STATUS."""
    parts = (raw or "").strip().split("|")
    if len(parts) != 13 or parts[0] != "STATUS":
        raise ValueError("Expected 13-field SHAPE2D:STATUS")
    trial = int(parts[1]); total = int(parts[2])
    if not (0 <= trial <= 12 and total == 12):
        raise ValueError("Invalid Shape2D trial index/count")
    condition = parts[3].upper()
    expected = "None" if trial == 0 else "T" + str((trial - 1) // 3)
    if condition.upper() != expected.upper():
        raise ValueError("Condition and trial index disagree")
    stimulus = parts[4]
    if trial > 0 and stimulus not in SHAPES:
        raise ValueError("Unrecognized stimulus")
    state = parts[5].upper()
    if state not in ("IDLE", "PREPARED", "ACTIVE", "COMPLETE", "TEST MODE", "EXPERIMENT COMPLETE"):
        raise ValueError("Unknown trial state")
    motors = tuple(int(parts[i]) for i in (8, 9, 10))
    if any(x < 0 or x > 100 for x in motors):
        raise ValueError("Motor intensity outside 0-100")
    answer_state = parts[11].upper()
    valid_answer_states = ("TEST_ON", "TEST_OFF") if state == "TEST MODE" else ("NONE", "PENDING", "RECORDED")
    if answer_state not in valid_answer_states:
        raise ValueError("Unknown response/test-haptics state")
    if parts[12] not in ("0", "1"):
        raise ValueError("Invalid ready flag")
    if state == "ACTIVE" and answer_state == "RECORDED":
        raise ValueError("Inconsistent active/recorded status")
    return {
        "trial": trial, "total": total, "condition": condition,
        "stimulus": stimulus, "state": state,
        "unity_esp32": parts[6], "motor": motors,
        "answer": answer_state, "ready": parts[12] == "1",
    }


def tcp_exchange(command):
    """Single ASCII line request. OK means *queued*, not executed."""
    with socket.create_connection((HOLOLENS_IP, HOLOLENS_PORT), timeout=0.6) as sock:
        sock.settimeout(0.6)
        sock.sendall((command + "\n").encode("utf-8"))
        data = bytearray()
        while len(data) < 4096 and b"\n" not in data:
            chunk = sock.recv(4096 - len(data))
            if not chunk:
                break
            data.extend(chunk)
        return data.decode("utf-8", errors="replace").strip()


class NetworkWorker(threading.Thread):
    """Keeps TCP timeouts away from the Tk main thread; serial stays on Tk thread."""
    def __init__(self, output_queue):
        super().__init__(daemon=True)
        self.output = output_queue
        self.requests = queue.Queue()
        self.shutdown = threading.Event()
        self.cancel_requested = threading.Event()
        self.last_trial_state = "IDLE"

    def run(self):
        next_poll = 0.0
        while not self.shutdown.is_set():
            try:
                batch_id, commands = self.requests.get_nowait()
            except queue.Empty:
                batch_id = None
            if batch_id is not None:
                try:
                    if commands == ["SHAPE2D:SEQUENCE"]:
                        sequence_reply = tcp_exchange("SHAPE2D:SEQUENCE")
                        self.output.put(("sequence_ok", batch_id, sequence_reply))
                        next_poll = 0.0
                        continue
                    for command in commands:
                        if self.cancel_requested.is_set():
                            raise RuntimeError("Commands canceled following emergency stop")
                        reply = tcp_exchange(command)
                        if reply != "OK":
                            raise RuntimeError("Unexpected TCP acknowledgement: " + repr(reply))
                    self.output.put(("command_ok", batch_id))
                except (OSError, ValueError, RuntimeError) as error:
                    self.output.put(("sequence_failed" if commands == ["SHAPE2D:SEQUENCE"]
                                     else "command_failed", batch_id, str(error)))
                next_poll = 0.0

            now = time.monotonic()
            if now >= next_poll:
                try:
                    started_at = time.monotonic()
                    raw_status = tcp_exchange("SHAPE2D:STATUS")
                    try:
                        packet = parse_shape_status(raw_status)
                    except ValueError as error:
                        # Identify malformed/legacy packets separately from Wi-Fi failures.
                        raise ValueError("{}; Unity replied {!r}".format(
                            error, raw_status[:180])) from error
                    self.last_trial_state = packet["state"]
                    latency_ms = round((time.monotonic() - started_at) * 1000)
                    self.output.put(("status", packet, time.monotonic(), latency_ms))
                except (OSError, ValueError) as error:
                    self.output.put(("status_failed", str(error)))
                # Keep full-rate contact updates while haptics may be active.
                interval = (POLL_SECONDS if self.last_trial_state in
                            ("ACTIVE", "TEST MODE") else IDLE_POLL_SECONDS)
                next_poll = time.monotonic() + interval
            time.sleep(0.01)

    def send(self, action_id, commands):
        self.requests.put((action_id, commands))

    def cancel_queued(self):
        """Stop an unstarted request after emergency stop; in-flight TCP can still finish."""
        self.cancel_requested.set()
        while True:
            try:
                self.requests.get_nowait()
            except queue.Empty:
                break


class Shape2DApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Shape2D — 12 Trial Experimenter Control")
        self.root.geometry("690x930")
        self.root.minsize(620, 650)
        self.events = queue.Queue()
        self.worker = NetworkWorker(self.events)
        self.ser = None
        self.serial_verified = False
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.off_confirmed = False
        self.last_heartbeat = 0.0
        self.last_status_at = 0.0
        self.status = None
        self.online = False
        self.last_status_error = None
        self.last_status_error_logged_at = 0.0
        self.pending = None
        self.next_action_id = 1
        self.participant_armed = False
        self.test_armed = False
        self.test_selected = None
        self.test_haptics_on = False
        self.emergency_latched = False
        self.active_participant_id = None
        self.serial_generation = 0
        self.local_logger = None
        self.logging_fault = False
        self.preflight_in_progress = False
        self.preflight_pid = None
        self.preflight_request_id = -1

        self.participant_id = tk.StringVar()
        self.logging_text = tk.StringVar(value="LAPTOP-ONLY CSV: " + str(DEFAULT_OUTPUT_DIR))
        self.response = tk.StringVar(value="")
        self.connection_text = tk.StringVar(value="HoloLens: offline")
        self.trial_text = tk.StringVar(value="0 / 12")
        self.condition_text = tk.StringVar(value="None")
        self.stimulus_text = tk.StringVar(value="None")
        self.state_text = tk.StringVar(value="IDLE")
        self.response_text = tk.StringVar(value="NONE")
        self.ready_text = tk.StringVar(value="Unknown (optional)")
        self.esp_text = tk.StringVar(value="Disconnected")
        self.motor_text = tk.StringVar(value="OFF (not verified)")
        self.feedback_text = tk.StringVar(value="Connect HoloLens and ESP32, then prepare trial 1.")
        self.test_text = tk.StringVar(value="Not armed")
        self.build_ui()
        self.connect_serial()
        self.worker.start()
        self.root.after(80, self.update_loop)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def build_ui(self):
        canvas = tk.Canvas(self.root, highlightthickness=0)
        bar = ttk.Scrollbar(self.root, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        main = ttk.Frame(canvas, padding=16)
        window_id = canvas.create_window((0, 0), window=main, anchor="nw")
        main.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))

        ttk.Label(main, text="Shape2D — 12-Trial Experiment", font=("Segoe UI", 17, "bold")).pack(anchor="w", pady=(0, 8))
        ttk.Label(main, textvariable=self.connection_text).pack(anchor="w")
        ttk.Label(main, textvariable=self.feedback_text, wraplength=600).pack(anchor="w", pady=(3, 10))

        person = ttk.LabelFrame(main, text="Participant setup", padding=10)
        person.pack(fill="x", pady=6)
        ttk.Label(person, text="Coded participant ID").grid(row=0, column=0, sticky="w")
        ttk.Entry(person, textvariable=self.participant_id, width=26).grid(row=0, column=1, padx=10, sticky="ew")
        person.columnconfigure(1, weight=1)
        output = ttk.LabelFrame(main, text="Research data — saved on this laptop only", padding=10)
        output.pack(fill="x", pady=6)
        ttk.Label(output, textvariable=self.logging_text, wraplength=590).pack(anchor="w")
        ttk.Label(output, text="CSV files: Shape2DResults.csv and Shape2DSequence.csv. No Shape2D CSV is written on HoloLens by the companion Unity logger.", wraplength=590).pack(anchor="w", pady=(4,0))

        status_box = ttk.LabelFrame(main, text="Verified Unity trial state", padding=10)
        status_box.pack(fill="x", pady=6)
        for i, (label, variable) in enumerate((
            ("Trial", self.trial_text), ("Condition", self.condition_text),
            ("Stimulus (experimenter only)", self.stimulus_text),
            ("State", self.state_text), ("Response", self.response_text),
            ("Fingertip at start (optional)", self.ready_text))):
            ttk.Label(status_box, text=label + ":").grid(row=i, column=0, sticky="w", pady=2)
            ttk.Label(status_box, textvariable=variable, font=("Segoe UI", 10, "bold")).grid(row=i, column=1, sticky="w", padx=12)

        trials = ttk.LabelFrame(main, text="Participant controls — T0 → T1 → T2 → T3", padding=10)
        trials.pack(fill="x", pady=6)
        self.prepare_btn = ttk.Button(trials, text="1. PREPARE NEXT TRIAL", command=self.prepare)
        self.prepare_btn.grid(row=0, column=0, columnspan=3, sticky="ew", padx=3, pady=4)
        self.start_btn = ttk.Button(trials, text="2. START", command=self.start_trial)
        self.start_btn.grid(row=1, column=0, sticky="ew", padx=3, pady=4)
        self.end_btn = ttk.Button(trials, text="3. END (motors OFF)", command=self.end_trial)
        self.end_btn.grid(row=1, column=1, columnspan=2, sticky="ew", padx=3, pady=4)
        ttk.Label(trials, text="4. Record participant's spoken answer (not the actual stimulus):").grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 4))
        self.answer_select = ttk.Combobox(trials, textvariable=self.response, values=RESPONSES, state="readonly", width=25)
        self.answer_select.grid(row=3, column=0, columnspan=2, sticky="ew", padx=3)
        self.record_btn = ttk.Button(trials, text="RECORD RESPONSE", command=self.record_response)
        self.record_btn.grid(row=3, column=2, sticky="ew", padx=3)
        ttk.Label(trials, text="START does not require fingertip detection. Haptics still require valid tracking; next trial unlocks after Unity confirms the response.", wraplength=570).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        for c in range(3):
            trials.columnconfigure(c, weight=1)

        hw = ttk.LabelFrame(main, text="Physical glove", padding=10)
        hw.pack(fill="x", pady=6)
        ttk.Label(hw, text="ESP32:").grid(row=0, column=0, sticky="w")
        ttk.Label(hw, textvariable=self.esp_text).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(hw, text="Motors:").grid(row=1, column=0, sticky="w")
        ttk.Label(hw, textvariable=self.motor_text).grid(row=1, column=1, sticky="w", padx=8)
        ttk.Button(hw, text="Reconnect ESP32", command=self.connect_serial).grid(row=2, column=0, sticky="w", pady=5)
        ttk.Button(hw, text="ALL MOTORS OFF", command=lambda: self.motors_off(force=True)).grid(row=2, column=1, sticky="w", padx=8)
        ttk.Label(hw, text="Shape2D index: Unity M{} -> ESP32 M{} (PCA9685 LED2)".format(
            UNITY_INDEX_MOTOR_SLOT, ESP32_INDEX_MOTOR_SLOT), wraplength=590).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        test = ttk.LabelFrame(main, text="Experimenter test mode — not participant trials", padding=10)
        test.pack(fill="x", pady=6)
        ttk.Label(test, textvariable=self.test_text).grid(row=0, column=0, columnspan=3, sticky="w")
        self.calibrate_btn = ttk.Button(test, text="CALIBRATE", command=self.calibrate)
        self.calibrate_btn.grid(row=1, column=0, padx=3, pady=5, sticky="ew")
        self.test_enter_btn = ttk.Button(test, text="ENTER TEST MODE", command=self.test_enter)
        self.test_enter_btn.grid(row=1, column=1, columnspan=2, padx=3, pady=5, sticky="ew")
        self.test_shape_buttons = []
        for col, shape in enumerate(("Square", "Circle", "Triangle")):
            btn = ttk.Button(test, text=shape.upper(), command=lambda s=shape: self.test_shape(s))
            btn.grid(row=2, column=col, padx=3, pady=5, sticky="ew")
            self.test_shape_buttons.append(btn)
        self.test_on_btn = ttk.Button(test, text="ENABLE TEST HAPTICS", command=self.test_on)
        self.test_on_btn.grid(row=3, column=0, columnspan=2, padx=3, pady=5, sticky="ew")
        self.test_off_btn = ttk.Button(test, text="DISABLE HAPTICS", command=self.test_off)
        self.test_off_btn.grid(row=3, column=2, padx=3, pady=5, sticky="ew")
        self.test_exit_btn = ttk.Button(test, text="EXIT TEST MODE", command=self.test_exit)
        self.test_exit_btn.grid(row=4, column=0, columnspan=3, padx=3, pady=5, sticky="ew")
        for c in range(3):
            test.columnconfigure(c, weight=1)

        danger = tk.Button(main, text="EMERGENCY STOP — MOTORS OFF", bg="#8e2020", fg="white",
                           activebackground="#ac2727", font=("Segoe UI", 12, "bold"),
                           command=self.emergency_stop)
        danger.pack(fill="x", pady=(15, 9), ipady=12)
        ttk.Label(main, text="Safety: after emergency stop, restart Unity and this panel to begin a new session. Never run a participant with untested hardware.", wraplength=600).pack(anchor="w", pady=4)
        self.refresh_buttons()

    def tell(self, message):
        self.feedback_text.set(message)
        print(message)

    # ---------- serial / motors (always Tk thread) ----------
    def connect_serial(self):
        """Open COM port without freezing Tk while the ESP32 resets."""
        self.serial_generation += 1
        generation = self.serial_generation
        self.participant_armed = False
        self.test_armed = False
        self.test_haptics_on = False
        if self.ser is not None:
            self.motors_off(force=True)  # Best effort; hardware watchdog remains mandatory.
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.serial_verified = False
        self.off_confirmed = False
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.motor_text.set("OFF NOT CONFIRMED — CHECK HARDWARE")
        if serial is None:
            self.esp_text.set("pyserial missing: python -m pip install pyserial")
            return
        try:
            self.ser = serial.Serial(
                ESP32_PORT, ESP32_BAUD, timeout=0.06, write_timeout=0.35
            )
        except Exception as exc:
            self.esp_text.set("Disconnected: " + str(exc))
            return
        hardware_log("ESP32 COM open: {}".format(ESP32_PORT))
        self.esp_text.set("COM port open; checking ESP32 startup...")
        self.root.after(
            int(ESP32_RESET_SETTLE_SECONDS * 1000),
            lambda: self.finish_serial_connect(generation)
        )

    def finish_serial_connect(self, generation):
        if generation != self.serial_generation or self.ser is None:
            return
        # Record startup messages instead of deleting an early PCA9685 fault.
        try:
            for _ in range(40):
                if self.ser.in_waiting <= 0:
                    break
                line = self.ser.readline().decode(errors="replace").strip()
                if line:
                    hardware_log("ESP32 STARTUP: " + line)
        except Exception as exc:
            hardware_log("ESP32 STARTUP READ ERROR: " + repr(exc))
            self.esp_text.set("COM read error: " + str(exc))
            self.off_confirmed = False
            return
        off_ok = self.serial_exchange("OFF", "OK:OFF", ESP32_CONNECT_REPLY_SECONDS)
        pong_ok = self.serial_exchange("PING", "PONG", ESP32_CONNECT_REPLY_SECONDS)
        if off_ok and pong_ok:
            self.serial_verified = True
            self.off_confirmed = True
            self.last_heartbeat = time.monotonic()
            hardware_log("ESP32 CONNECTED: OFF ACK and PONG verified")
            self.esp_text.set("CONNECTED (PONG + OFF ACK verified)")
            self.motor_text.set("OFF acknowledged by ESP32")
        else:
            self.serial_verified = False
            self.off_confirmed = False
            hardware_log("ESP32 RECONNECT FAILED: OFF ACK={}, PONG={}".format(off_ok, pong_ok))
            self.esp_text.set("NO PONG / OFF ACK — check firmware, COM port, serial monitor")
            self.motor_text.set("OFF NOT CONFIRMED — CHECK HARDWARE")
            # Do not drive motors; intentionally stop sending heartbeats.
        self.refresh_buttons()

    def serial_exchange(self, command, expected_reply, timeout=ESP32_REPLY_SECONDS):
        """Send an ESP32 command and capture fault text before it is discarded.

        No buffer reset before commands: unsolicited PCA9685 fault messages
        may be the first indication of intermittent power/I2C problems.
        """
        if self.ser is None or not self.ser.is_open:
            hardware_log("SERIAL CLOSED before TX {}".format(command))
            return False
        try:
            if command != "PING":
                hardware_log("TX {}".format(command))
            self.ser.write((command + "\n").encode("utf-8"))
            self.ser.flush()
            deadline = time.monotonic() + timeout
            unexpected = []
            while time.monotonic() < deadline:
                line = self.ser.readline().decode(errors="replace").strip()
                if not line:
                    continue
                # Avoid writing 4 routine PONGs per second to the log.
                if command != "PING" or line != "PONG":
                    hardware_log("RX {} (in response to {})".format(line, command))
                if line == expected_reply:
                    return True
                if line.startswith(("ERROR:", "FAULT:")):
                    hardware_log("ESP32 FAULT while awaiting {}: {}".format(command, line))
                    return False
                if len(unexpected) < 8:
                    unexpected.append(line)
            hardware_log("REPLY TIMEOUT cmd={} expected={} unexpected={}".format(
                command, expected_reply, repr(unexpected)))
            return False
        except Exception as exc:
            hardware_log("USB/SERIAL EXCEPTION cmd={} error={}".format(command, repr(exc)))
            try:
                import serial.tools.list_ports
                current_ports = [port.device for port in serial.tools.list_ports.comports()]
                hardware_log("AVAILABLE COM PORTS: {}".format(repr(current_ports)))
            except Exception as ports_exc:
                hardware_log("COM port enumeration failed: {}".format(repr(ports_exc)))
            self.serial_verified = False
            self.esp_text.set("Serial error: " + str(exc))
            self.motor_text.set("OFF NOT CONFIRMED — CHECK HARDWARE")
            return False

    def motors_off(self, force=False):
        """OFF is considered verified only if firmware replies OK:OFF."""
        if not force and self.off_confirmed and not any(self.motor_cache.values()):
            return True
        acknowledged = self.serial_exchange("OFF", "OK:OFF", timeout=ESP32_REPLY_SECONDS)
        self.off_confirmed = acknowledged
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.motor_text.set(
            "OFF acknowledged by ESP32" if acknowledged
            else "OFF NOT CONFIRMED — CHECK HARDWARE"
        )
        if not acknowledged:
            self.serial_verified = False
            self.participant_armed = False
            self.test_armed = False
            self.test_haptics_on = False
        return acknowledged

    def set_motor(self, motor, value):
        """Command physical ESP32 motor channel, with acknowledgement."""
        value = max(0, min(100, int(value)))
        if not self.serial_verified:
            return False
        if self.motor_cache[motor] == value:
            return True
        cmd = "M{}:{}".format(motor, value)
        if self.serial_exchange(cmd, "OK:" + cmd, timeout=ESP32_REPLY_SECONDS):
            self.motor_cache[motor] = value
            if value:
                self.off_confirmed = False
            return True
        self.serial_verified = False
        self.participant_armed = False
        self.test_armed = False
        self.test_haptics_on = False
        self.esp_text.set("MOTOR ACK MISSING — verify hardware, reconnect")
        self.motors_off(force=True)
        return False

    @staticmethod
    def physical_motor_targets(unity_motor_triplet):
        """Shape2D has one fingertip motor; avoid driving unrelated channels.

        Unity's logical M1 controls the index motor. For the user's current
        firmware, index motor wiring is on PCA9685 LED2, exposed as ESP32 M2.
        """
        targets = [0, 0, 0]
        targets[ESP32_INDEX_MOTOR_SLOT - 1] = int(
            unity_motor_triplet[UNITY_INDEX_MOTOR_SLOT - 1]
        )
        return tuple(targets)

    # ---------- laptop-only research CSV ----------
    def fail_logging(self, problem):
        """Never continue a participant session after a laptop write fails."""
        self.logging_fault = True
        self.logging_text.set("DATA SAVE ERROR — session stopped: " + str(problem))
        self.tell("LAPTOP DATA SAVE FAILED. Session stopped; check disk and the CSV files: " + str(problem))
        if self.local_logger is not None:
            try:
                self.local_logger.interrupt_active("Data write failure")
            except Exception:
                pass
        self.emergency_stop()

    def _send_prepare(self, pid):
        s = self.status
        if not self.local_logger or not s or self.logging_fault:
            self.tell("Cannot PREPARE without laptop CSV files.")
            return
        if self.local_logger.pid != pid:
            self.tell("Participant ID differs from the saved laptop session.")
            return
        commands = ["SHAPE2D:PARTICIPANT:" + pid,
                    "SHAPE2D:LOGGER:ARM:" + pid,
                    "HAND:" + STUDY_HAND,
                    "SHAPE2D:TRIAL:PREPARE"]
        if self.issue("PREPARE", commands, ("state", "PREPARED", s["trial"] + 1)):
            self.pending["participant_id"] = pid

    def _finish_preflight(self, raw):
        if not self.preflight_in_progress:
            return
        pid = self.preflight_pid
        self.preflight_in_progress = False
        self.preflight_pid = None
        try:
            if not self.status or self.status["trial"] != 0 or self.status["state"] != "IDLE":
                raise ValueError("Unity trial state changed during setup; restart the session")
            sequence = parse_sequence(raw)
            self.local_logger = LaptopSessionLogger(pid, sequence)
            self.logging_text.set("ACTIVE LAPTOP SESSION: " + str(self.local_logger.directory))
            print("[Shape2D DATA] Research CSVs on laptop:", self.local_logger.directory)
        except (OSError, ValueError) as error:
            self.fail_logging(error)
            return
        self._send_prepare(pid)

    def _log_confirmed_action(self, completed, packet):
        """Persist after Unity confirms the transition; timings use laptop clock."""
        action = completed["action"]
        if action not in ("PREPARE", "START", "END", "RESPONSE"):
            return
        if self.local_logger is None:
            raise RuntimeError("No laptop session to record confirmed Unity action")
        if action == "PREPARE":
            self.local_logger.prepared_event(packet)
        elif action == "START":
            self.local_logger.started_event(packet)
        elif action == "END":
            self.local_logger.ended_event(packet)
        elif action == "RESPONSE":
            self.local_logger.response_event(packet, completed["response_answer"])

    # ---------- commands / verification ----------
    def issue(self, action, commands, expected=None):
        if not self.online or self.emergency_latched or self.pending or self.logging_fault:
            self.tell("Cannot send {}: offline, emergency-stopped, or another command pending.".format(action))
            return False
        action_id = self.next_action_id
        self.next_action_id += 1
        self.pending = {"id": action_id, "action": action, "expected": expected,
                        "issued_at": time.monotonic(), "acked": False}
        self.worker.send(action_id, commands)
        self.tell("{} sent; waiting for Unity confirmation...".format(action))
        self.refresh_buttons()
        return True

    def prepare(self):
        s = self.status
        if not s or s["state"] not in ("IDLE", "COMPLETE") or (s["trial"] > 0 and s["answer"] != "RECORDED") or s["trial"] == 12:
            self.tell("Finish and record the current trial before preparing the next one.")
            return
        pid = self.participant_id.get().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid):
            messagebox.showwarning("Participant ID", "Use a coded ID: letters, numbers, - or _ (1–64 characters).")
            return
        if self.active_participant_id is not None and pid != self.active_participant_id:
            messagebox.showwarning("Participant ID", "Do not change participant ID during a 12-trial session.")
            return
        if self.preflight_in_progress or self.logging_fault:
            self.tell("Laptop logging setup pending or failed; cannot prepare.")
            return
        if not self.motors_off(force=True):
            self.tell("ESP32 OFF acknowledgement required before preparing.")
            return
        if self.local_logger is None:
            if s["trial"] != 0 or s["state"] != "IDLE":
                self.fail_logging("Cannot start laptop logging midway through a Unity session")
                return
            self.preflight_in_progress = True
            self.preflight_pid = pid
            self.worker.send(self.preflight_request_id, ["SHAPE2D:SEQUENCE"])
            self.tell("Checking Unity sequence and creating laptop CSVs before PREPARE...")
            self.refresh_buttons()
            return
        self._send_prepare(pid)

    def start_trial(self):
        s = self.status
        if not s or s["state"] != "PREPARED":
            self.tell("Prepare a trial first.")
            return
        # Even visual-only T0 must verify that the connected glove is OFF.
        # For offline visual simulations, physically disconnect motor power
        # and use a dedicated no-hardware test configuration instead.
        if self.local_logger is None or self.logging_fault:
            self.tell("START blocked: laptop experiment CSVs not ready.")
            return
        if not self.serial_verified or not self.off_confirmed:
            messagebox.showwarning("ESP32", "ESP32 PONG and motor-OFF acknowledgement are required before any participant trial.")
            return
        # Starting a trial does not require a tracked fingertip or a start-marker contact.
        # Finger tracking is still required for actual haptic output on the HoloLens.
        if not self.motors_off(force=True):
            self.tell("Cannot start: ESP32 did not acknowledge motor OFF.")
            return
        if self.issue("START", ["SHAPE2D:TRIAL:START"], ("state", "ACTIVE", s["trial"])):
            self.participant_armed = False  # Only arm AFTER Unity confirms ACTIVE.

    def end_trial(self):
        s = self.status
        self.participant_armed = False
        self.motors_off(force=True)
        if s and s["state"] == "ACTIVE":
            self.issue("END", ["SHAPE2D:TRIAL:END"], ("state", "COMPLETE", s["trial"]))
        else:
            self.tell("No active trial; motors forced OFF.")

    def record_response(self):
        s = self.status
        answer = self.response.get()
        if not s or s["state"] != "COMPLETE" or s["answer"] != "PENDING":
            self.tell("End the trial before recording an oral response.")
            return
        if answer not in RESPONSES:
            messagebox.showwarning("Oral answer", "Select a response, Unsure, or No Response.")
            return
        if not self.local_logger or self.logging_fault:
            self.tell("RESPONSE blocked: laptop CSVs not writable/initialized.")
            return
        self.motors_off(force=True)
        # Keep the selected response until Unity confirms it was recorded.
        if self.issue("RESPONSE", ["SHAPE2D:RESPONSE:" + answer], ("answer", "RECORDED", s["trial"])):
            self.pending["response_answer"] = answer

    # ---------- experimenter test ----------
    def calibrate(self):
        self.test_haptics_on = False
        self.test_armed = False
        self.motors_off(force=True)
        self.issue("CALIBRATE", ["SHAPE2D:CALIBRATE"])

    def test_enter(self):
        if not self.status or self.status["trial"] != 0 or self.status["state"] != "IDLE":
            self.tell("Test mode is allowed only before participant trial 1.")
            return
        self.test_haptics_on = False
        self.test_armed = False
        self.test_selected = None
        self.motors_off(force=True)
        self.issue("TEST ENTER", ["SHAPE2D:TEST:ENTER"], ("state", "TEST MODE", None))

    def test_shape(self, shape):
        if not self.status or self.status["state"] != "TEST MODE":
            self.tell("Enter test mode first.")
            return
        self.test_haptics_on = False
        self.test_armed = False
        self.motors_off(force=True)
        if self.issue("TEST SHAPE", ["SHAPE2D:TEST:" + shape.upper()], ("shape", shape, None)):
            self.test_selected = None

    def test_on(self):
        if not self.status or self.status["state"] != "TEST MODE" or not self.test_selected:
            self.tell("Select and confirm a test shape first.")
            return
        if not self.serial_verified:
            self.tell("ESP32 connection not verified.")
            return
        if not self.motors_off(force=True):
            self.tell("Cannot enable test haptics: motor OFF acknowledgement missing.")
            return
        self.test_armed = False
        self.test_haptics_on = False
        self.issue("TEST HAPTICS ON", ["SHAPE2D:TEST:HAPTICS:ON"], ("answer", "TEST_ON", None))

    def test_off(self):
        self.test_haptics_on = False
        self.test_armed = False
        self.motors_off(force=True)
        self.issue("TEST HAPTICS OFF", ["SHAPE2D:TEST:HAPTICS:OFF"], ("answer", "TEST_OFF", None))

    def test_exit(self):
        self.test_haptics_on = False
        self.test_armed = False
        self.test_selected = None
        self.motors_off(force=True)
        self.issue("TEST EXIT", ["SHAPE2D:TEST:EXIT"], ("state", "IDLE", None))

    # ---------- emergency ----------
    def emergency_stop(self):
        self.participant_armed = False
        self.test_armed = False
        self.test_haptics_on = False
        self.emergency_latched = True
        self.online = False  # Stop verified PING heartbeats immediately.
        self.status = None
        self.pending = None
        self.worker.cancel_queued()
        self.motors_off(force=True)
        if self.local_logger is not None:
            try:
                self.local_logger.interrupt_active("Emergency stop")
            except Exception as error:
                self.logging_fault = True
                self.logging_text.set("DATA SAVE ERROR: " + str(error))
        self.tell("EMERGENCY STOP: motors OFF requested. Stop and check hardware; restart both applications for a new session.")
        # Send on an independent socket so an earlier command batch cannot delay it.
        threading.Thread(target=self.send_emergency_best_effort, daemon=True).start()
        self.refresh_buttons()

    @staticmethod
    def send_emergency_best_effort():
        try:
            tcp_exchange("SHAPE2D:EMERGENCY")
        except OSError:
            pass  # Hardware OFF was requested locally regardless.

    def on_status(self, packet, received_at, latency_ms=None):
        if self.emergency_latched:
            return
        # Status can be old by the time it reaches Tk; ignore stale snapshots.
        if time.monotonic() - received_at >= WATCHDOG_SECONDS:
            return
        self.online = True
        self.last_status_at = received_at
        self.last_status_error = None
        self.status = packet
        detail = (" — {} ms TCP response".format(latency_ms)
                  if latency_ms is not None else "")
        self.connection_text.set("HoloLens: online (SHAPE2D:STATUS verified)" + detail)
        self.trial_text.set("{} / 12".format(packet["trial"]))
        self.condition_text.set(packet["condition"])
        self.stimulus_text.set(packet["stimulus"])
        self.state_text.set(packet["state"])
        self.response_text.set(packet["answer"])
        self.ready_text.set("AT START" if packet["ready"] else "NOT AT START (start allowed)")
        if packet["state"] != "ACTIVE":
            self.participant_armed = False
        if packet["state"] != "TEST MODE":
            self.test_armed = False
            self.test_haptics_on = False
            self.test_selected = None
        elif packet["answer"] != "TEST_ON":
            # Test-shape selection MUST survive TEST_OFF status updates.
            self.test_armed = False
            self.test_haptics_on = False
        if self.pending and self.pending["acked"]:
            expect = self.pending["expected"]
            if expect is not None:
                field, target, trial = expect
                confirmed = ((field == "state" and packet["state"] == target) or
                             (field == "answer" and packet["answer"] == target) or
                             (field == "shape" and packet["stimulus"] == target and packet["state"] == "TEST MODE"))
                if trial is not None and packet["trial"] != trial:
                    confirmed = False
                if confirmed:
                    completed = self.pending
                    action = completed["action"]
                    try:
                        self._log_confirmed_action(completed, packet)
                    except (OSError, ValueError, RuntimeError) as error:
                        self.pending = None
                        self.fail_logging(error)
                        return
                    self.pending = None
                    if action == "PREPARE":
                        self.active_participant_id = completed.get("participant_id")
                    if action == "START" and packet["condition"] in ("T1", "T2", "T3"):
                        self.participant_armed = True
                    if action == "RESPONSE":
                        self.response.set("")
                    if action == "TEST SHAPE":
                        self.test_selected = packet["stimulus"]
                    if action == "TEST HAPTICS ON" and packet["state"] == "TEST MODE":
                        self.test_haptics_on = True
                        self.test_armed = True
                    self.tell(action + " confirmed by Unity status.")
        if self.pending and self.pending["acked"] and self.pending["expected"] is None:
            # Acknowledged command with no observable postcondition; do not claim execution.
            action = self.pending["action"]
            self.pending = None
            self.tell(action + " queued; completion cannot be verified by current status packet.")
        self.update_motors()
        self.test_text.set("Test: {} | Shape: {} | Haptics: {}".format(
            "ACTIVE" if packet["state"] == "TEST MODE" else "OFF",
            self.test_selected or "None", "ON" if self.test_armed and packet["answer"] == "TEST_ON" else "OFF"))
        self.refresh_buttons()

    def update_motors(self):
        s = self.status
        healthy = self.online and (time.monotonic() - self.last_status_at) < WATCHDOG_SECONDS
        participant_allowed = (healthy and s and self.participant_armed and not self.emergency_latched
                               and self.local_logger is not None and not self.logging_fault
                               and s["state"] == "ACTIVE" and s["condition"] in ("T1", "T2", "T3"))
        test_allowed = (healthy and s and not self.emergency_latched and self.test_armed
                        and self.test_haptics_on and self.test_selected is not None
                        and s["state"] == "TEST MODE" and s["answer"] == "TEST_ON"
                        and s["stimulus"] == self.test_selected)
        allowed = (participant_allowed or test_allowed) and self.serial_verified
        targets = self.physical_motor_targets(s["motor"]) if allowed else (0, 0, 0)
        if not allowed or targets == (0, 0, 0):
            if self.serial_verified and (not self.off_confirmed or any(self.motor_cache.values())):
                self.motors_off(force=True)
            return
        motor = ESP32_INDEX_MOTOR_SLOT
        if not self.set_motor(motor, targets[motor - 1]):
            return
        self.motor_text.set("ESP32 M{}={}%, mapped physical output (ACK received)".format(
            motor, targets[motor - 1]))

    def refresh_buttons(self):
        s = self.status or {"state": "IDLE", "trial": 0, "answer": "NONE"}
        free = (self.online and not self.emergency_latched and self.pending is None
                and not self.preflight_in_progress and not self.logging_fault)
        state = s["state"]
        self.prepare_btn.configure(state="normal" if free and state in ("IDLE", "COMPLETE") and s["trial"] < 12 and (s["trial"] == 0 or s["answer"] == "RECORDED") else "disabled")
        motor_ready = self.serial_verified and self.off_confirmed
        self.start_btn.configure(state="normal" if free and state == "PREPARED" and motor_ready
                                 and self.local_logger is not None else "disabled")
        self.end_btn.configure(state="normal" if free and state == "ACTIVE" else "disabled")
        self.record_btn.configure(state="normal" if free and state == "COMPLETE" and s["answer"] == "PENDING" else "disabled")
        self.test_enter_btn.configure(state="normal" if free and state == "IDLE" and s["trial"] == 0 else "disabled")
        self.calibrate_btn.configure(state="normal" if free and state in ("IDLE", "TEST MODE") else "disabled")
        in_test = free and state == "TEST MODE"
        for button in self.test_shape_buttons:
            button.configure(state="normal" if in_test else "disabled")
        self.test_on_btn.configure(state="normal" if in_test and self.test_selected else "disabled")
        self.test_off_btn.configure(state="normal" if in_test else "disabled")
        self.test_exit_btn.configure(state="normal" if in_test else "disabled")

    def update_loop(self):
        try:
            for _ in range(120):
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                if event[0] == "status":
                    self.on_status(event[1], event[2],
                                   event[3] if len(event) > 3 else None)
                elif event[0] == "status_failed":
                    reason = event[1]
                    self.last_status_error = reason
                    now_failure = time.monotonic()
                    if now_failure - self.last_status_error_logged_at >= 3.0:
                        print("[Shape2D TCP] " + reason)
                        self.last_status_error_logged_at = now_failure
                    self.connection_text.set("HoloLens: status failure — " + reason[:110])
                    if self.online:
                        # One failed/malformed poll is enough to disarm physical haptics.
                        if self.pending and self.pending["action"] in ("PREPARE", "START", "END", "RESPONSE"):
                            self.logging_fault = True  # Unity may have executed the command.
                            self.logging_text.set("SESSION NEEDS REVIEW — status lost during trial command")
                        self.online = False
                        self.status = None
                        self.participant_armed = False
                        self.test_armed = False
                        self.test_haptics_on = False
                        self.test_selected = None
                        self.pending = None
                        self.motors_off(force=True)
                        if self.local_logger is not None and self.local_logger.started_trial is not None:
                            try:
                                self.local_logger.interrupt_active("Unity status lost")
                            except Exception as error:
                                self.logging_fault = True
                                self.logging_text.set("DATA SAVE ERROR: " + str(error))
                            self.logging_fault = True  # require fresh verified participant session
                        self.tell("Unity STATUS failed ({}); haptics disarmed. Review trial before continuing.".format(reason[:90]))
                elif event[0] == "sequence_ok":
                    if self.preflight_in_progress and event[1] == self.preflight_request_id:
                        self._finish_preflight(event[2])
                elif event[0] == "sequence_failed":
                    if self.preflight_in_progress and event[1] == self.preflight_request_id:
                        self.preflight_in_progress = False
                        self.fail_logging("Cannot read Unity trial sequence: " + event[2])
                elif event[0] == "command_ok":
                    if self.pending and event[1] == self.pending["id"]:
                        self.pending["acked"] = True
                elif event[0] == "command_failed":
                    if self.pending and event[1] == self.pending["id"]:
                        action = self.pending["action"]
                        self.pending = None
                        self.participant_armed = False
                        self.motors_off(force=True)
                        if action in ("PREPARE", "START", "END", "RESPONSE"):
                            self.logging_fault = True
                            self.logging_text.set("SESSION NEEDS REVIEW — Unity command failed")
                        self.tell(action + " not queued: " + event[2])
            now = time.monotonic()
            if self.last_status_at == 0.0 or now - self.last_status_at >= WATCHDOG_SECONDS:
                if self.online:
                    if self.pending and self.pending["action"] in ("PREPARE", "START", "END", "RESPONSE"):
                        self.logging_fault = True
                        self.logging_text.set("SESSION NEEDS REVIEW — status timeout during trial command")
                    self.online = False
                    self.status = None
                    self.participant_armed = False
                    self.test_armed = False
                    self.test_haptics_on = False
                    self.test_selected = None
                    self.motors_off(force=True)
                    self.tell("HoloLens status lost: motors OFF. End the interrupted trial and review the log before continuing.")
                if self.last_status_error:
                    self.connection_text.set("HoloLens: offline — " +
                                             self.last_status_error[:115])
                else:
                    self.connection_text.set("HoloLens: offline / awaiting status")
            if self.pending and now - self.pending["issued_at"] > COMMAND_CONFIRM_SECONDS:
                action = self.pending["action"]
                self.pending = None
                self.participant_armed = False
                self.motors_off(force=True)
                if action in ("PREPARE", "START", "END", "RESPONSE"):
                    self.logging_fault = True
                    self.logging_text.set("SESSION NEEDS REVIEW — Unity action not confirmed")
                self.tell(action + " not verified within 3s. Check Unity Console and trial status.")
            if self.online and self.serial_verified and (now - self.last_heartbeat) > ESP32_HEARTBEAT_SECONDS:
                if self.serial_exchange("PING", "PONG", timeout=ESP32_REPLY_SECONDS):
                    self.last_heartbeat = time.monotonic()
                else:
                    self.serial_verified = False
                    self.participant_armed = False
                    self.test_armed = False
                    self.test_haptics_on = False
                    self.esp_text.set("PONG LOST — haptics disarmed")
                    self.motors_off(force=True)
            self.refresh_buttons()
        finally:
            self.root.after(80, self.update_loop)

    def on_close(self):
        self.participant_armed = False
        if self.local_logger is not None:
            try:
                self.local_logger.interrupt_active("GUI closed")
            except Exception as error:
                print("[Shape2D DATA] Could not record interrupted trial:", error)
        self.test_armed = False
        self.motors_off(force=True)
        # Best effort Unity stop with a bounded network timeout.
        self.send_emergency_best_effort()
        self.worker.cancel_queued()
        self.worker.shutdown.set()
        self.serial_generation += 1  # invalidate scheduled reconnect callback
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    Shape2DApp(root)
    root.mainloop()

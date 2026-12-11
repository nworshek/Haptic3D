"""RE:GAIN Shape2D troubleshooting console.

Supports manual calibration, shape/haptic testing, and the 12-trial simulation.
No participant IDs, participant responses, or research CSVs are collected.
Technical hardware diagnostics are logged locally for debugging.
Requires the paired Shape2D ExperimenterTCPServer on HoloLens.
"""

import queue
import socket
import threading
import time
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

SHAPES = ("Square", "Circle", "Triangle", "Diamond", "Pentagon", "Hexagon", "Trapezoid", "Star")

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
# Unity requires a completion acknowledgment after END; this is not an answer.
TEST_COMPLETION_MARKER = "TEST_DONE"
# Protocol-only token required by the existing Unity in-memory trial coordinator.
# Not a participant ID and not stored in any research CSV.
DEBUG_PROTOCOL_TOKEN = "TEST_DIAGNOSTIC"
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
                    for command in commands:
                        if self.cancel_requested.is_set():
                            raise RuntimeError("Commands canceled following emergency stop")
                        reply = tcp_exchange(command)
                        if reply != "OK":
                            raise RuntimeError("Unexpected TCP acknowledgement: " + repr(reply))
                    self.output.put(("command_ok", batch_id))
                except (OSError, ValueError, RuntimeError) as error:
                    self.output.put(("command_failed", batch_id, str(error)))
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
        self.root.title("RE:GAIN Shape2D — TEST / TROUBLESHOOTING (NO PARTICIPANTS)")
        self.root.geometry("710x665")
        self.root.minsize(610, 540)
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
        self.trial_haptics_armed = False
        self.test_armed = False
        self.test_selected = None
        self.test_haptics_on = False
        self.emergency_latched = False
        self.serial_generation = 0
        # A failed/ambiguous trial command requires a fresh Unity test session.
        # This protects state synchronization; it is unrelated to CSV logging.
        self.trial_sync_fault = False
        self._last_haptic_gate_signature = None
        self._last_haptic_gate_log_at = 0.0

        self.connection_text = tk.StringVar(value="HoloLens: offline")
        self.trial_text = tk.StringVar(value="0 / 12")
        self.condition_text = tk.StringVar(value="None")
        self.stimulus_text = tk.StringVar(value="None")
        self.state_text = tk.StringVar(value="IDLE")
        self.ready_text = tk.StringVar(value="Unknown")
        self.esp_text = tk.StringVar(value="Disconnected")
        self.motor_text = tk.StringVar(value="OFF (not verified)")
        self.feedback_text = tk.StringVar(value="Connect HoloLens and ESP32.")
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

        tk.Label(main, text="Shape2D — TEST / TROUBLESHOOTING", fg="#7f2b00",
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 7))
        ttk.Label(main, textvariable=self.connection_text).pack(anchor="w")
        ttk.Label(main, textvariable=self.feedback_text, wraplength=630).pack(anchor="w", pady=(3, 8))

        status_box = ttk.LabelFrame(main, text="Unity status", padding=8)
        status_box.pack(fill="x", pady=4)
        for i, (label, variable) in enumerate((
            ("Trial", self.trial_text), ("Condition", self.condition_text),
            ("Shape", self.stimulus_text), ("State", self.state_text),
            ("Start marker", self.ready_text))):
            ttk.Label(status_box, text=label + ":").grid(row=i, column=0, sticky="w", pady=2)
            ttk.Label(status_box, textvariable=variable, font=("Segoe UI", 10, "bold")).grid(row=i, column=1, sticky="w", padx=12)

        trials = ttk.LabelFrame(main, text="Trial simulation — T0 → T1 → T2 → T3", padding=8)
        trials.pack(fill="x", pady=4)
        self.prepare_btn = ttk.Button(trials, text="1. PREPARE", command=self.prepare)
        self.prepare_btn.grid(row=0, column=0, columnspan=3, sticky="ew", padx=3, pady=4)
        self.start_btn = ttk.Button(trials, text="2. START", command=self.start_trial)
        self.start_btn.grid(row=1, column=0, sticky="ew", padx=3, pady=4)
        self.end_btn = ttk.Button(trials, text="3. END (motors OFF)", command=self.end_trial)
        self.end_btn.grid(row=1, column=1, columnspan=2, sticky="ew", padx=3, pady=4)
        for c in range(3):
            trials.columnconfigure(c, weight=1)

        hw = ttk.LabelFrame(main, text="ESP32 / motor", padding=8)
        hw.pack(fill="x", pady=4)
        ttk.Label(hw, text="ESP32:").grid(row=0, column=0, sticky="w")
        ttk.Label(hw, textvariable=self.esp_text).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(hw, text="Motors:").grid(row=1, column=0, sticky="w")
        ttk.Label(hw, textvariable=self.motor_text).grid(row=1, column=1, sticky="w", padx=8)
        ttk.Button(hw, text="Reconnect ESP32", command=self.connect_serial).grid(row=2, column=0, sticky="w", pady=5)
        ttk.Button(hw, text="ALL MOTORS OFF", command=lambda: self.motors_off(force=True)).grid(row=2, column=1, sticky="w", padx=8)

        test = ttk.LabelFrame(main, text="Manual shape / haptics", padding=8)
        test.pack(fill="x", pady=4)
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
        danger.pack(fill="x", pady=(12, 5), ipady=10)
        ttk.Label(main, text="Software OFF is not a physical shutdown. Disconnect motor power if output persists.",
                  wraplength=620).pack(anchor="w", pady=3)
        self.refresh_buttons()

    def tell(self, message):
        self.feedback_text.set(message)
        print(message)

    # ---------- serial / motors (always Tk thread) ----------
    def connect_serial(self):
        """Open COM port without freezing Tk while the ESP32 resets."""
        self.serial_generation += 1
        generation = self.serial_generation
        self.trial_haptics_armed = False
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
            self.trial_haptics_armed = False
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
        self.trial_haptics_armed = False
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

    # ---------- commands / verification ----------
    def issue(self, action, commands, expected=None):
        if not self.online or self.emergency_latched or self.pending or self.trial_sync_fault:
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
            self.tell("Finish the current trial before preparing the next.")
            return
        if self.trial_sync_fault:
            self.tell("Trial state uncertain. Restart Unity and this troubleshooting app.")
            return
        if not self.motors_off(force=True):
            self.tell("ESP32 OFF acknowledgement required before preparing.")
            return
        # The paired Unity coordinator still enforces an ARM handshake for the
        # full 12-trial protocol. Use a fixed non-personal test token. Nothing
        # is saved to Shape2DResults.csv or Shape2DSequence.csv.
        commands = ["SHAPE2D:PARTICIPANT:" + DEBUG_PROTOCOL_TOKEN,
                    "SHAPE2D:LOGGER:ARM:" + DEBUG_PROTOCOL_TOKEN,
                    "HAND:" + STUDY_HAND,
                    "SHAPE2D:TRIAL:PREPARE"]
        self.issue("PREPARE", commands, ("state", "PREPARED", s["trial"] + 1))

    def start_trial(self):
        s = self.status
        if not s or s["state"] != "PREPARED":
            self.tell("Prepare a test trial first.")
            return
        if not self.serial_verified or not self.off_confirmed:
            messagebox.showwarning("ESP32", "Verified ESP32 PONG and motor OFF acknowledgement required.")
            return
        if not self.motors_off(force=True):
            self.tell("Cannot start: ESP32 did not acknowledge OFF.")
            return
        if self.issue("START", ["SHAPE2D:TRIAL:START"], ("state", "ACTIVE", s["trial"])):
            self.trial_haptics_armed = False  # Arm only after Unity confirms ACTIVE.

    def end_trial(self):
        s = self.status
        self.trial_haptics_armed = False
        self.motors_off(force=True)
        if s and s["state"] == "ACTIVE":
            self.issue("END", ["SHAPE2D:TRIAL:END"], ("state", "COMPLETE", s["trial"]))
        else:
            self.tell("No active test trial; OFF requested.")

    def _acknowledge_trial_completion(self, trial_number):
        """Advance Unity after a confirmed END; no participant response is captured."""
        if not self.issue("ADVANCE", ["SHAPE2D:RESPONSE:" + TEST_COMPLETION_MARKER],
                          ("answer", "RECORDED", trial_number)):
            self.trial_sync_fault = True
            self.tell("Trial advance failed. Restart the test session.")

    # ---------- experimenter test ----------
    def calibrate(self):
        self.test_haptics_on = False
        self.test_armed = False
        self.motors_off(force=True)
        self.issue("CALIBRATE", ["SHAPE2D:CALIBRATE"])

    def test_enter(self):
        if not self.status or self.status["trial"] != 0 or self.status["state"] != "IDLE":
            self.tell("Manual test mode is available only before simulated trial 1.")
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
        self.trial_haptics_armed = False
        self.test_armed = False
        self.test_haptics_on = False
        self.emergency_latched = True
        self.online = False  # Stop verified PING heartbeats immediately.
        self.status = None
        self.pending = None
        self.worker.cancel_queued()
        self.motors_off(force=True)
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
        self.ready_text.set("At start" if packet["ready"] else "Away")
        if packet["state"] != "ACTIVE":
            self.trial_haptics_armed = False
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
                    self.pending = None
                    if action == "START" and packet["condition"] in ("T1", "T2", "T3"):
                        self.trial_haptics_armed = True
                    elif action == "END":
                        # Wait for the verified COMPLETE/PENDING state before advancing.
                        if packet["answer"] == "PENDING":
                            self._acknowledge_trial_completion(packet["trial"])
                        else:
                            self.trial_sync_fault = True
                            self.tell("Unity did not request trial completion. Restart this test session.")
                    elif action == "ADVANCE":
                        self.tell("Trial {} complete.".format(packet["trial"]))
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

    def _trace_haptic_gate(self, s, healthy, trial_allowed, test_allowed, allowed, targets):
        """Read-only diagnostics. Never changes motor enable decisions or study data.

        Logs only T1-T3 ACTIVE trials or TEST MODE; no participant IDs,
        responses, or research CSV. A nonzero Unity M1 request is required for M2.
        """
        is_active_haptic = (s is not None and s["state"] == "ACTIVE" and
                            s["condition"] in ("T1", "T2", "T3"))
        is_test = (s is not None and s["state"] == "TEST MODE")
        if not (is_active_haptic or is_test):
            self._last_haptic_gate_signature = None
            return

        blockers = []
        if not healthy:
            blockers.append("UNITY_STATUS_STALE")
        if not self.serial_verified:
            blockers.append("ESP32_NOT_VERIFIED")
        if self.emergency_latched:
            blockers.append("EMERGENCY_LATCHED")
        if is_active_haptic:
            if not self.trial_haptics_armed:
                blockers.append("START_NOT_ARMED")
            if self.trial_sync_fault:
                blockers.append("TRIAL_STATE_UNCERTAIN")
        if is_test:
            if not self.test_armed or not self.test_haptics_on:
                blockers.append("TEST_HAPTICS_NOT_ARMED")
            if self.test_selected is None or s["answer"] != "TEST_ON":
                blockers.append("TEST_MODE_NOT_ON")
        unity_m1 = s["motor"][0]
        if unity_m1 == 0:
            blockers.append("UNITY_M1_ZERO")
        if not blockers:
            blockers.append("PASS")
        line = ("HAPTIC_GATE trial={} condition={} state={} unity_motor_M1={} "
                "mapped_motor_M2={} trial_haptics_armed={} test_armed={} "
                "serial_verified={} unity_status_fresh={} eligible={} "
                "off_confirmed={} reason={}").format(
                    s["trial"], s["condition"], s["state"], unity_m1,
                    targets[ESP32_INDEX_MOTOR_SLOT - 1],
                    int(bool(self.trial_haptics_armed)), int(bool(self.test_armed)),
                    int(bool(self.serial_verified)), int(bool(healthy)), int(bool(allowed)),
                    int(bool(self.off_confirmed)), "+".join(blockers))
        now = time.monotonic()
        if (line != self._last_haptic_gate_signature or
                now - self._last_haptic_gate_log_at >= 3.0):
            hardware_log(line)
            self._last_haptic_gate_signature = line
            self._last_haptic_gate_log_at = now

    def update_motors(self):
        s = self.status
        healthy = self.online and (time.monotonic() - self.last_status_at) < WATCHDOG_SECONDS
        trial_allowed = (healthy and s and self.trial_haptics_armed and not self.emergency_latched
                               and not self.trial_sync_fault
                               and s["state"] == "ACTIVE" and s["condition"] in ("T1", "T2", "T3"))
        test_allowed = (healthy and s and not self.emergency_latched and self.test_armed
                        and self.test_haptics_on and self.test_selected is not None
                        and s["state"] == "TEST MODE" and s["answer"] == "TEST_ON"
                        and s["stimulus"] == self.test_selected)
        allowed = (trial_allowed or test_allowed) and self.serial_verified
        targets = self.physical_motor_targets(s["motor"]) if allowed else (0, 0, 0)
        self._trace_haptic_gate(s, healthy, trial_allowed, test_allowed, allowed, targets)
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
                and not self.trial_sync_fault)
        state = s["state"]
        self.prepare_btn.configure(state="normal" if free and state in ("IDLE", "COMPLETE") and s["trial"] < 12 and (s["trial"] == 0 or s["answer"] == "RECORDED") else "disabled")
        motor_ready = self.serial_verified and self.off_confirmed
        self.start_btn.configure(state="normal" if free and state == "PREPARED" and motor_ready else "disabled")
        self.end_btn.configure(state="normal" if free and state == "ACTIVE" else "disabled")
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
                        if self.pending and self.pending["action"] in ("PREPARE", "START", "END", "ADVANCE"):
                            self.trial_sync_fault = True  # Unity may have executed the command.
                        self.online = False
                        self.status = None
                        self.trial_haptics_armed = False
                        self.test_armed = False
                        self.test_haptics_on = False
                        self.test_selected = None
                        self.pending = None
                        self.motors_off(force=True)
                        self.tell("Unity STATUS failed ({}); haptics disarmed. Restart the test session if the trial state is uncertain.".format(reason[:90]))
                elif event[0] == "command_ok":
                    if self.pending and event[1] == self.pending["id"]:
                        self.pending["acked"] = True
                elif event[0] == "command_failed":
                    if self.pending and event[1] == self.pending["id"]:
                        action = self.pending["action"]
                        self.pending = None
                        self.trial_haptics_armed = False
                        self.motors_off(force=True)
                        if action in ("PREPARE", "START", "END", "ADVANCE"):
                            self.trial_sync_fault = True
                        self.tell(action + " not queued: " + event[2])
            now = time.monotonic()
            if self.last_status_at == 0.0 or now - self.last_status_at >= WATCHDOG_SECONDS:
                if self.online:
                    if self.pending and self.pending["action"] in ("PREPARE", "START", "END", "ADVANCE"):
                        self.trial_sync_fault = True
                    self.online = False
                    self.status = None
                    self.trial_haptics_armed = False
                    self.test_armed = False
                    self.test_haptics_on = False
                    self.test_selected = None
                    self.motors_off(force=True)
                    self.tell("HoloLens status lost: OFF requested. Restart Unity and the test app if trial state is uncertain.")
                if self.last_status_error:
                    self.connection_text.set("HoloLens: offline — " +
                                             self.last_status_error[:115])
                else:
                    self.connection_text.set("HoloLens: offline / awaiting status")
            if self.pending and now - self.pending["issued_at"] > COMMAND_CONFIRM_SECONDS:
                action = self.pending["action"]
                self.pending = None
                self.trial_haptics_armed = False
                self.motors_off(force=True)
                if action in ("PREPARE", "START", "END", "ADVANCE"):
                    self.trial_sync_fault = True
                self.tell(action + " not verified within 3s. Check Unity Console and trial status.")
            if self.online and self.serial_verified and (now - self.last_heartbeat) > ESP32_HEARTBEAT_SECONDS:
                if self.serial_exchange("PING", "PONG", timeout=ESP32_REPLY_SECONDS):
                    self.last_heartbeat = time.monotonic()
                else:
                    self.serial_verified = False
                    self.trial_haptics_armed = False
                    self.test_armed = False
                    self.test_haptics_on = False
                    self.esp_text.set("PONG LOST — haptics disarmed")
                    self.motors_off(force=True)
            self.refresh_buttons()
        finally:
            self.root.after(80, self.update_loop)

    def on_close(self):
        self.trial_haptics_armed = False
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

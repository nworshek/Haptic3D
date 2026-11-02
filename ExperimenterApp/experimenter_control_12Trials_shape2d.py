"""Shape2D 12-trial experimenter panel (Python 3 + tkinter + pyserial).

Only speaks namespaced SHAPE2D commands except the existing shared HAND command.
Compatible with the Step 5 ExperimenterTCPServer.cs 13-field SHAPE2D:STATUS packet,
which uses TEST_ON/TEST_OFF in field 12 during test mode.
The separate Haptic3D GUI and Unity commands are not modified.

NOT a substitute for an independent hardware/firmware haptic fail-safe.
"""

import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

try:
    import serial
except ImportError:
    serial = None

# Adjust these for the lab's current network and PC.
HOLOLENS_IP = "192.168.1.48"
HOLOLENS_PORT = 5055
ESP32_PORT = "COM3"
ESP32_BAUD = 115200

POLL_SECONDS = 0.10
WATCHDOG_SECONDS = 1.0
COMMAND_CONFIRM_SECONDS = 3.0
ESP32_HEARTBEAT_SECONDS = 0.25
SHAPES = ("Square", "Circle", "Triangle", "Diamond", "Pentagon",
          "Hexagon", "Trapezoid", "Star", "CylinderSilhouette")
RESPONSES = SHAPES + ("Unsure", "No Response")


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
                    packet = parse_shape_status(tcp_exchange("SHAPE2D:STATUS"))
                    self.output.put(("status", packet, time.monotonic()))
                except (OSError, ValueError) as error:
                    self.output.put(("status_failed", str(error)))
                next_poll = time.monotonic() + POLL_SECONDS
            time.sleep(0.01)

    def send(self, action_id, commands):
        self.requests.put((action_id, commands))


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
        self.pending = None
        self.next_action_id = 1
        self.participant_armed = False
        self.test_armed = False
        self.test_selected = None
        self.test_haptics_on = False
        self.emergency_latched = False
        self.active_participant_id = None

        self.participant_id = tk.StringVar()
        self.hand = tk.StringVar(value="RIGHT")
        self.response = tk.StringVar(value="")
        self.connection_text = tk.StringVar(value="HoloLens: offline")
        self.trial_text = tk.StringVar(value="0 / 12")
        self.condition_text = tk.StringVar(value="None")
        self.stimulus_text = tk.StringVar(value="None")
        self.state_text = tk.StringVar(value="IDLE")
        self.response_text = tk.StringVar(value="NONE")
        self.ready_text = tk.StringVar(value="Not ready")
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
        ttk.Label(person, text="Study hand").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Combobox(person, values=("RIGHT", "LEFT"), textvariable=self.hand, state="readonly", width=12).grid(row=1, column=1, sticky="w", padx=10)
        person.columnconfigure(1, weight=1)

        status_box = ttk.LabelFrame(main, text="Verified Unity trial state", padding=10)
        status_box.pack(fill="x", pady=6)
        for i, (label, variable) in enumerate((
            ("Trial", self.trial_text), ("Condition", self.condition_text),
            ("Stimulus (experimenter only)", self.stimulus_text),
            ("State", self.state_text), ("Response", self.response_text),
            ("Fingertip at start/in workspace", self.ready_text))):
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
        ttk.Label(trials, text="Next trial unlocks only after Unity confirms the response was saved.", wraplength=570).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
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
        # Reconnecting a glove must never resume previously active motor output.
        self.participant_armed = False
        self.test_armed = False
        self.test_haptics_on = False
        self.motors_off(force=True)
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
        self.serial_verified = False
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        if serial is None:
            self.esp_text.set("pyserial missing: pip install pyserial")
            return
        try:
            self.ser = serial.Serial(ESP32_PORT, ESP32_BAUD, timeout=0.35, write_timeout=0.35)
            time.sleep(1.8)  # ESP32 may reset when COM port opens.
            self.send_serial("OFF")
            self.ser.reset_input_buffer()
            self.send_serial("PING")
            answer = self.ser.readline().decode(errors="replace").strip()
            if answer != "PONG":
                self.esp_text.set("NO PONG — physically check glove")
                self.motors_off(force=True)
                return
            self.serial_verified = True
            self.last_heartbeat = 0.0
            self.off_confirmed = True
            self.esp_text.set("CONNECTED (PONG verified)")
            self.motor_text.set("OFF command sent")
        except Exception as exc:
            self.esp_text.set("Disconnected: " + str(exc))
            self.serial_verified = False
            self.ser = None
            self.motor_text.set("OFF NOT CONFIRMED — CHECK HARDWARE")

    def send_serial(self, text):
        if self.ser is None or not self.ser.is_open:
            return False
        try:
            self.ser.write((text + "\n").encode("utf-8"))
            self.ser.flush()
            return True
        except (OSError, Exception) as exc:
            self.serial_verified = False
            self.esp_text.set("Serial error: " + str(exc))
            self.motor_text.set("OFF NOT CONFIRMED — CHECK HARDWARE")
            return False

    def motors_off(self, force=False):
        # Always resend OFF when explicitly requested or when output was active.
        sent = self.send_serial("OFF") if (force or not self.off_confirmed) else True
        self.off_confirmed = bool(sent)
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.motor_text.set("OFF command sent" if sent else "OFF NOT CONFIRMED — CHECK HARDWARE")
        return sent

    def set_motor(self, motor, value):
        value = max(0, min(100, int(value)))
        if self.motor_cache[motor] == value and (value != 0 or self.off_confirmed):
            return
        if self.send_serial("M{}:{}".format(motor, value)):
            self.motor_cache[motor] = value
            if value > 0:
                self.off_confirmed = False
        else:
            self.motors_off(force=True)

    # ---------- commands / verification ----------
    def issue(self, action, commands, expected=None):
        if not self.online or self.emergency_latched or self.pending:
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
        if not pid or len(pid) > 64 or any(ch in pid for ch in "|\r\n"):
            messagebox.showwarning("Participant ID", "Enter a coded ID (1–64 characters, no | or line breaks).")
            return
        if self.active_participant_id is not None and pid != self.active_participant_id:
            messagebox.showwarning("Participant ID", "Do not change participant ID during a 12-trial session.")
            return
        self.motors_off(force=True)
        if self.issue("PREPARE", ["SHAPE2D:PARTICIPANT:" + pid, "HAND:" + self.hand.get(), "SHAPE2D:TRIAL:PREPARE"],
                      ("state", "PREPARED", s["trial"] + 1)):
            self.active_participant_id = pid

    def start_trial(self):
        s = self.status
        if not s or s["state"] != "PREPARED":
            self.tell("Prepare a trial first.")
            return
        if s["condition"] != "T0" and not self.serial_verified:
            messagebox.showwarning("ESP32", "ESP32 handshake is required for haptic conditions.")
            return
        if not s["ready"]:
            self.tell("Unity says the fingertip is not yet inside the workspace and at the start marker.")
            return
        self.motors_off(force=True)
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
        self.motors_off(force=True)
        if self.issue("RESPONSE", ["SHAPE2D:RESPONSE:" + answer], ("answer", "RECORDED", s["trial"])):
            self.response.set("")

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
        self.motors_off(force=True)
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
        self.pending = None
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

    def on_status(self, packet, received_at):
        # Status can be old by the time it reaches Tk; ignore stale snapshots.
        if time.monotonic() - received_at >= WATCHDOG_SECONDS:
            return
        self.online = True
        self.last_status_at = received_at
        self.status = packet
        self.connection_text.set("HoloLens: online (SHAPE2D:STATUS verified)")
        self.trial_text.set("{} / 12".format(packet["trial"]))
        self.condition_text.set(packet["condition"])
        self.stimulus_text.set(packet["stimulus"])
        self.state_text.set(packet["state"])
        self.response_text.set(packet["answer"])
        self.ready_text.set("READY" if packet["ready"] else "NOT READY")
        if packet["state"] != "ACTIVE":
            self.participant_armed = False
        if packet["state"] != "TEST MODE" or packet["answer"] != "TEST_ON":
            self.test_armed = False
            self.test_haptics_on = False
            self.test_selected = None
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
                    action = self.pending["action"]
                    self.pending = None
                    if action == "START" and packet["condition"] in ("T1", "T2", "T3"):
                        self.participant_armed = True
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
                               and s["state"] == "ACTIVE" and s["condition"] in ("T1", "T2", "T3"))
        test_allowed = (healthy and s and not self.emergency_latched and self.test_armed
                        and self.test_haptics_on and self.test_selected is not None
                        and s["state"] == "TEST MODE" and s["answer"] == "TEST_ON"
                        and s["stimulus"] == self.test_selected)
        allowed = (participant_allowed or test_allowed) and self.serial_verified
        targets = s["motor"] if allowed else (0, 0, 0)
        if not allowed or targets == (0, 0, 0):
            if not self.off_confirmed or any(self.motor_cache.values()):
                self.motors_off(force=True)
            return
        for i, value in enumerate(targets, start=1):
            self.set_motor(i, value)
        self.motor_text.set("M1={}%, M2={}%, M3={}% (sent)".format(*targets))

    def refresh_buttons(self):
        s = self.status or {"state": "IDLE", "trial": 0, "answer": "NONE"}
        free = self.online and not self.emergency_latched and self.pending is None
        state = s["state"]
        self.prepare_btn.configure(state="normal" if free and state in ("IDLE", "COMPLETE") and s["trial"] < 12 and (s["trial"] == 0 or s["answer"] == "RECORDED") else "disabled")
        self.start_btn.configure(state="normal" if free and state == "PREPARED" else "disabled")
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
                    self.on_status(event[1], event[2])
                elif event[0] == "status_failed":
                    self.connection_text.set("HoloLens status unavailable: " + event[1][:60])
                elif event[0] == "command_ok":
                    if self.pending and event[1] == self.pending["id"]:
                        self.pending["acked"] = True
                elif event[0] == "command_failed":
                    if self.pending and event[1] == self.pending["id"]:
                        action = self.pending["action"]
                        self.pending = None
                        self.participant_armed = False
                        self.motors_off(force=True)
                        self.tell(action + " not queued: " + event[2])
            now = time.monotonic()
            if self.last_status_at == 0.0 or now - self.last_status_at >= WATCHDOG_SECONDS:
                if self.online:
                    self.online = False
                    self.status = None
                    self.participant_armed = False
                    self.test_armed = False
                    self.test_haptics_on = False
                    self.test_selected = None
                    self.motors_off(force=True)
                    self.tell("HoloLens status lost: motors OFF. End the interrupted trial and review the log before continuing.")
                self.connection_text.set("HoloLens: offline / invalid status")
            if self.pending and now - self.pending["issued_at"] > COMMAND_CONFIRM_SECONDS:
                action = self.pending["action"]
                self.pending = None
                self.participant_armed = False
                self.motors_off(force=True)
                self.tell(action + " not verified within 3s. Check Unity Console and trial status.")
            if self.online and self.serial_verified and (now - self.last_heartbeat) > ESP32_HEARTBEAT_SECONDS:
                if self.send_serial("PING"):
                    self.last_heartbeat = now
                    try:
                        self.ser.reset_input_buffer()
                    except Exception:
                        pass
                else:
                    self.participant_armed = False
                    self.motors_off(force=True)
            self.refresh_buttons()
        finally:
            self.root.after(80, self.update_loop)

    def on_close(self):
        self.participant_armed = False
        self.test_armed = False
        self.motors_off(force=True)
        # Best effort Unity stop with a bounded network timeout.
        self.send_emergency_best_effort()
        self.worker.shutdown.set()
        if self.ser is not None:
            try:
                self.ser.write(b"OFF\n")
                self.ser.flush()
                self.ser.close()
            except Exception:
                pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    Shape2DApp(root)
    root.mainloop()

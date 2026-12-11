"""RE:GAIN Shape2D participant control (manual paper recording; no local files).

Requires the paired Unity ExperimenterTCPServer.cs and in-memory Shape2DLogger.cs
from REGAIN_Shape2D_Laptop_Logging.zip. The Unity protocol still expects a
nonempty session token and an acknowledgment after END. We send the fixed token
PAPER_SESSION and the protocol-only marker MANUAL_PAPER; neither is a participant
identifier or a participant answer. Nothing in this Python program writes to disk.

Haptic hardware requires independent electrical shutdown; software OFF is
best-effort and is NOT a physical failsafe.
"""

import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

try:
    import serial
except ImportError:
    serial = None

HOLOLENS_IP = "192.168.1.48"
HOLOLENS_PORT = 5055
ESP32_PORT = "COM3"
ESP32_BAUD = 115200

# Unity logical M1 -> ESP32 M2 -> PCA9685 LED2 (index finger).
UNITY_INDEX_MOTOR_SLOT = 1
ESP32_INDEX_MOTOR_SLOT = 2
STUDY_HAND = "RIGHT"
PROTOCOL_SESSION = "PAPER_SESSION"  # Required by Unity; NOT a participant ID.
PROTOCOL_PAPER_MARKER = "MANUAL_PAPER"  # NOT a recorded participant response.
SHAPES = ("Square", "Circle", "Triangle", "Diamond", "Pentagon", "Hexagon", "Trapezoid", "Star")

ACTIVE_POLL_S = 0.10
IDLE_POLL_S = 0.30
STATUS_TIMEOUT_S = 1.0
COMMAND_TIMEOUT_S = 3.0
HEARTBEAT_S = 0.25
SERIAL_REPLY_S = 0.55
SERIAL_CONNECT_REPLY_S = 1.5
SERIAL_SETTLE_MS = 2000


def parse_shape_status(raw):
    """Reject stale/legacy/inconsistent Unity status instead of trusting motor values."""
    fields = (raw or "").strip().split("|")
    if len(fields) != 13 or fields[0] != "STATUS":
        raise ValueError("Unity did not provide 13-field Shape2D status")
    trial, total = int(fields[1]), int(fields[2])
    if total != 12 or not 0 <= trial <= 12:
        raise ValueError("Invalid trial count")
    condition = fields[3].upper()
    expected = "NONE" if trial == 0 else "T" + str((trial - 1) // 3)
    if condition != expected:
        raise ValueError("Trial and condition disagree")
    state = fields[5].upper()
    if state not in ("IDLE", "PREPARED", "ACTIVE", "COMPLETE", "EXPERIMENT COMPLETE", "TEST MODE"):
        raise ValueError("Unexpected Unity state")
    stimulus = fields[4]
    if trial > 0 and stimulus not in SHAPES:
        raise ValueError("Unrecognized shape")
    motors = tuple(int(fields[k]) for k in (8, 9, 10))
    if any(not 0 <= x <= 100 for x in motors):
        raise ValueError("Invalid motor output")
    answer = fields[11].upper()
    valid = ("TEST_ON", "TEST_OFF") if state == "TEST MODE" else ("NONE", "PENDING", "RECORDED")
    if answer not in valid or fields[12] not in ("0", "1"):
        raise ValueError("Invalid Unity response/ready state")
    return {"trial": trial, "condition": condition, "stimulus": stimulus,
            "state": state, "answer": answer, "motor": motors,
            "at_start": fields[12] == "1"}


def tcp_exchange(command):
    with socket.create_connection((HOLOLENS_IP, HOLOLENS_PORT), timeout=0.6) as sock:
        sock.settimeout(0.6)
        sock.sendall((command + "\n").encode("utf-8"))
        data = bytearray()
        while b"\n" not in data and len(data) < 4096:
            chunk = sock.recv(4096 - len(data))
            if not chunk:
                break
            data.extend(chunk)
        return data.decode("utf-8", errors="replace").strip()


class UnityWorker(threading.Thread):
    """TCP I/O runs off the Tk thread. Ordered batches protect Unity command order."""
    def __init__(self, messages):
        super().__init__(daemon=True)
        self.messages = messages
        self.jobs = queue.Queue()
        self.stop_event = threading.Event()
        self.cancel_event = threading.Event()
        self.last_state = "IDLE"

    def send(self, serial_number, commands):
        self.jobs.put((serial_number, commands))

    def cancel(self):
        self.cancel_event.set()
        while True:
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                break

    def run(self):
        next_poll = 0.0
        while not self.stop_event.is_set():
            try:
                action_id, commands = self.jobs.get_nowait()
            except queue.Empty:
                action_id = None
            if action_id is not None:
                try:
                    for command in commands:
                        if self.cancel_event.is_set():
                            raise RuntimeError("Canceled by emergency stop")
                        if tcp_exchange(command) != "OK":
                            raise RuntimeError("Unity did not accept " + command.split(":")[0])
                    self.messages.put(("command_ok", action_id))
                except (OSError, ValueError, RuntimeError) as exc:
                    self.messages.put(("command_failed", action_id, str(exc)))
                next_poll = 0.0
            if time.monotonic() >= next_poll:
                try:
                    status = parse_shape_status(tcp_exchange("SHAPE2D:STATUS"))
                    self.last_state = status["state"]
                    self.messages.put(("status", status, time.monotonic()))
                except (OSError, ValueError) as exc:
                    self.messages.put(("status_failed", str(exc)))
                interval = ACTIVE_POLL_S if self.last_state == "ACTIVE" else IDLE_POLL_S
                next_poll = time.monotonic() + interval
            time.sleep(0.01)


class Shape2DParticipantApp:
    def __init__(self, root):
        self.root = root
        self.root.title("RE:GAIN Shape2D — Participant Control")
        self.root.geometry("760x520")
        self.root.minsize(560, 430)
        self.messages = queue.Queue()
        self.worker = UnityWorker(self.messages)
        self.ser = None
        self.serial_generation = 0
        self.serial_verified = False
        self.off_confirmed = False
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.last_heartbeat = 0.0
        self.last_status_at = 0.0
        self.online = False
        self.status = None
        self.pending = None
        self.next_id = 1
        self.haptics_armed = False
        self.emergency_latched = False
        self.sync_fault = False

        self.connection = tk.StringVar(value="HoloLens: connecting...")
        self.esp_status = tk.StringVar(value="ESP32: connecting...")
        self.motor_status = tk.StringVar(value="Motor OFF (unverified)")
        self.trial_label = tk.StringVar(value="0 / 12")
        self.condition_label = tk.StringVar(value="None")
        self.shape_label = tk.StringVar(value="None")
        self.state_label = tk.StringVar(value="IDLE")
        self.message = tk.StringVar(value="Connect HoloLens and ESP32 to begin.")

        self.build_ui()
        self.connect_serial()
        self.worker.start()
        root.after(80, self.update_loop)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def build_ui(self):
        container = ttk.Frame(self.root, padding=18)
        container.pack(fill="both", expand=True)
        ttk.Label(container, text="Shape2D — Participant Control",
                  font=("Segoe UI", 17, "bold")).pack(anchor="w", pady=(0, 12))

        info = ttk.Frame(container)
        info.pack(fill="x", pady=(0, 12))
        ttk.Label(info, textvariable=self.connection).pack(anchor="w")
        ttk.Label(info, textvariable=self.esp_status).pack(anchor="w", pady=2)
        ttk.Label(info, textvariable=self.motor_status).pack(anchor="w")

        current = ttk.LabelFrame(container, text="Current trial", padding=12)
        current.pack(fill="x", pady=(0, 12))
        for row, (name, var) in enumerate((
            ("Trial", self.trial_label), ("Condition", self.condition_label),
            ("Stimulus", self.shape_label), ("State", self.state_label))):
            ttk.Label(current, text=name).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Label(current, textvariable=var, font=("Segoe UI", 11, "bold")).grid(
                row=row, column=1, sticky="w", padx=18, pady=3)

        actions = ttk.LabelFrame(container, text="Trial controls", padding=12)
        actions.pack(fill="x", pady=(0, 10))
        self.prepare_button = ttk.Button(actions, text="1. PREPARE", command=self.prepare)
        self.start_button = ttk.Button(actions, text="2. START", command=self.start)
        self.end_button = ttk.Button(actions, text="3. END — MOTORS OFF", command=self.end)
        for col, button in enumerate((self.prepare_button, self.start_button, self.end_button)):
            button.grid(row=0, column=col, sticky="ew", padx=4, pady=4)
            actions.columnconfigure(col, weight=1)

        buttons = ttk.Frame(container)
        buttons.pack(fill="x", pady=(0, 8))
        ttk.Button(buttons, text="Reconnect ESP32", command=self.connect_serial).pack(side="left")
        ttk.Button(buttons, text="Motors OFF", command=lambda: self.motors_off(force=True)).pack(
            side="left", padx=8)

        tk.Button(container, text="EMERGENCY STOP", bg="#8c1d1d", fg="white",
                  activebackground="#a92121", font=("Segoe UI", 12, "bold"),
                  command=self.emergency_stop).pack(fill="x", pady=(10, 10), ipady=10)
        ttk.Label(container, textvariable=self.message, wraplength=680).pack(anchor="w")
        self.refresh_buttons()

    def tell(self, value):
        self.message.set(value)
        print(value)

    def connect_serial(self):
        self.serial_generation += 1
        generation = self.serial_generation
        self.haptics_armed = False
        if self.ser is not None:
            self.motors_off(force=True)
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.serial_verified = False
        self.off_confirmed = False
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.motor_status.set("Motor OFF (unverified)")
        if serial is None:
            self.esp_status.set("ESP32: install pyserial (python -m pip install pyserial)")
            return
        try:
            self.ser = serial.Serial(ESP32_PORT, ESP32_BAUD, timeout=0.06, write_timeout=0.35)
        except Exception as exc:
            self.esp_status.set("ESP32: disconnected — " + str(exc))
            return
        self.esp_status.set("ESP32: checking firmware...")
        self.root.after(SERIAL_SETTLE_MS, lambda: self.finish_serial_connection(generation))

    def finish_serial_connection(self, generation):
        if generation != self.serial_generation or self.ser is None:
            return
        try:
            # Consume boot banners without interpreting them as responses to OFF/PING.
            for _ in range(40):
                if self.ser.in_waiting <= 0:
                    break
                self.ser.readline()
        except Exception as exc:
            self.esp_status.set("ESP32: read error — " + str(exc))
            return
        off_ok = self.serial_exchange("OFF", "OK:OFF", SERIAL_CONNECT_REPLY_S)
        pong_ok = self.serial_exchange("PING", "PONG", SERIAL_CONNECT_REPLY_S)
        self.serial_verified = off_ok and pong_ok
        self.off_confirmed = off_ok
        self.esp_status.set("ESP32: connected and verified" if self.serial_verified
                            else "ESP32: not verified — check hardware")
        self.motor_status.set("Motor OFF confirmed" if off_ok else "MOTOR OFF NOT CONFIRMED")
        if self.serial_verified:
            self.last_heartbeat = time.monotonic()
        self.refresh_buttons()

    def serial_exchange(self, command, expected, timeout=SERIAL_REPLY_S):
        if not self.ser or not self.ser.is_open:
            return False
        try:
            self.ser.write((command + "\n").encode("utf-8"))
            self.ser.flush()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                value = self.ser.readline().decode(errors="replace").strip()
                if not value:
                    continue
                if value == expected:
                    return True
                if value.startswith(("ERROR:", "FAULT:")):
                    self.esp_status.set("ESP32 fault: " + value)
                    return False
            return False
        except Exception as exc:
            self.esp_status.set("ESP32 serial error: " + str(exc))
            self.serial_verified = False
            return False

    def motors_off(self, force=False):
        if not force and self.off_confirmed and not any(self.motor_cache.values()):
            return True
        ok = self.serial_exchange("OFF", "OK:OFF")
        self.motor_cache = {1: 0, 2: 0, 3: 0}
        self.off_confirmed = ok
        self.motor_status.set("Motor OFF confirmed" if ok else "MOTOR OFF NOT CONFIRMED")
        if not ok:
            self.serial_verified = False
            self.haptics_armed = False
            self.esp_status.set("ESP32: OFF not acknowledged — check hardware")
        return ok

    def set_motor(self, motor, intensity):
        if not self.serial_verified:
            return False
        intensity = max(0, min(100, int(intensity)))
        if self.motor_cache[motor] == intensity:
            return True
        cmd = "M{}:{}".format(motor, intensity)
        if not self.serial_exchange(cmd, "OK:" + cmd):
            self.serial_verified = False
            self.haptics_armed = False
            self.esp_status.set("ESP32: motor command failed — reconnect")
            self.motors_off(force=True)
            return False
        self.motor_cache[motor] = intensity
        if intensity:
            self.off_confirmed = False
        return True

    def command(self, name, commands, expect):
        if not self.online or self.emergency_latched or self.pending or self.sync_fault:
            self.tell("Cannot {}: offline, stopped, or awaiting another command.".format(name))
            return False
        action_id = self.next_id
        self.next_id += 1
        self.pending = {"id": action_id, "name": name, "expect": expect,
                        "acked": False, "created": time.monotonic()}
        self.worker.send(action_id, commands)
        self.refresh_buttons()
        return True

    def prepare(self):
        s = self.status
        if not s or s["state"] not in ("IDLE", "COMPLETE") or s["trial"] >= 12:
            return
        if s["trial"] > 0 and s["answer"] != "RECORDED":
            self.tell("Wait for trial completion to be confirmed.")
            return
        if s["state"] == "TEST MODE":
            self.tell("Exit troubleshooting test mode before collecting participant trials.")
            return
        if not self.motors_off(force=True):
            self.tell("Cannot prepare: ESP32 did not acknowledge OFF.")
            return
        # Fixed, non-personal token satisfies Unity's existing trial-state handshake.
        commands = ["SHAPE2D:PARTICIPANT:" + PROTOCOL_SESSION,
                    "SHAPE2D:LOGGER:ARM:" + PROTOCOL_SESSION,
                    "HAND:" + STUDY_HAND, "SHAPE2D:TRIAL:PREPARE"]
        self.command("PREPARE", commands, ("state", "PREPARED", s["trial"] + 1))

    def start(self):
        s = self.status
        if not s or s["state"] != "PREPARED":
            return
        if not self.serial_verified or not self.motors_off(force=True):
            self.tell("START blocked: ESP32 motor-OFF acknowledgment required.")
            return
        if self.command("START", ["SHAPE2D:TRIAL:START"],
                        ("state", "ACTIVE", s["trial"])):
            self.haptics_armed = False  # Arm only after Unity confirms ACTIVE.

    def end(self):
        self.haptics_armed = False
        self.motors_off(force=True)
        s = self.status
        if s and s["state"] == "ACTIVE":
            self.command("END", ["SHAPE2D:TRIAL:END"],
                         ("state", "COMPLETE", s["trial"]))

    def emergency_stop(self):
        self.haptics_armed = False
        self.emergency_latched = True
        self.online = False
        self.status = None
        self.pending = None
        self.worker.cancel()
        self.motors_off(force=True)
        self.tell("EMERGENCY STOP: motors OFF requested; check hardware and restart session.")
        threading.Thread(target=self.send_unity_emergency, daemon=True).start()
        self.refresh_buttons()

    @staticmethod
    def send_unity_emergency():
        try:
            tcp_exchange("SHAPE2D:EMERGENCY")
        except OSError:
            pass

    def on_status(self, status, received):
        if self.emergency_latched or time.monotonic() - received >= STATUS_TIMEOUT_S:
            return
        self.status = status
        self.online = True
        self.last_status_at = received
        self.connection.set("HoloLens: connected")
        self.trial_label.set("{} / 12".format(status["trial"]))
        self.condition_label.set(status["condition"])
        self.shape_label.set(status["stimulus"])
        self.state_label.set(status["state"])

        if status["state"] != "ACTIVE" or status["state"] == "TEST MODE":
            self.haptics_armed = False
        if self.pending and self.pending["acked"]:
            field, value, trial = self.pending["expect"]
            confirmed = status[field] == value and status["trial"] == trial
            if confirmed:
                completed = self.pending["name"]
                self.pending = None
                if completed == "START" and status["condition"] in ("T1", "T2", "T3"):
                    self.haptics_armed = True
                elif completed == "END":
                    # Unity requires an internal response acknowledgment to advance.
                    # This marker is NOT the participant's answer; answers go on paper.
                    if status["answer"] == "PENDING":
                        self.command("PAPER", ["SHAPE2D:RESPONSE:" + PROTOCOL_PAPER_MARKER],
                                     ("answer", "RECORDED", status["trial"]))
                    else:
                        self.sync_fault = True
                        self.tell("Unity did not request trial completion acknowledgment.")
                elif completed == "PAPER":
                    self.tell("Trial {} complete. Record the answer on paper before preparing the next trial.".format(status["trial"]))
                elif completed == "PREPARE":
                    self.tell("Trial {} ready.".format(status["trial"]))
        self.update_motor_from_unity()
        self.refresh_buttons()

    def update_motor_from_unity(self):
        s = self.status
        allowed = (self.online and s and not self.sync_fault and not self.emergency_latched
                   and self.serial_verified and self.haptics_armed
                   and s["state"] == "ACTIVE" and s["condition"] in ("T1", "T2", "T3")
                   and time.monotonic() - self.last_status_at < STATUS_TIMEOUT_S)
        intensity = int(s["motor"][UNITY_INDEX_MOTOR_SLOT - 1]) if allowed else 0
        if intensity == 0:
            if self.serial_verified and (not self.off_confirmed or any(self.motor_cache.values())):
                self.motors_off(force=True)
            return
        if self.set_motor(ESP32_INDEX_MOTOR_SLOT, intensity):
            self.motor_status.set("Motor M{}: {}%".format(ESP32_INDEX_MOTOR_SLOT, intensity))

    def refresh_buttons(self):
        s = self.status or {"state": "IDLE", "trial": 0, "answer": "NONE"}
        available = self.online and not self.emergency_latched and not self.pending and not self.sync_fault
        complete = s["state"] == "COMPLETE" and s["answer"] == "RECORDED"
        self.prepare_button.configure(state="normal" if available and self.serial_verified and
                                      self.off_confirmed and s["trial"] < 12 and
                                      (s["state"] == "IDLE" or complete) else "disabled")
        self.start_button.configure(state="normal" if available and self.serial_verified and
                                    self.off_confirmed and s["state"] == "PREPARED" else "disabled")
        self.end_button.configure(state="normal" if available and s["state"] == "ACTIVE" else "disabled")

    def update_loop(self):
        try:
            for _ in range(120):
                try:
                    event = self.messages.get_nowait()
                except queue.Empty:
                    break
                kind = event[0]
                if kind == "status":
                    self.on_status(event[1], event[2])
                elif kind == "status_failed":
                    if self.online:
                        self.online = False
                        self.haptics_armed = False
                        self.status = None
                        self.connection.set("HoloLens: connection lost")
                        self.motors_off(force=True)
                        # A command may have executed despite lost confirmation.
                        if self.pending:
                            self.sync_fault = True
                            self.tell("Trial state uncertain. Restart both applications.")
                        self.pending = None
                elif kind == "command_ok":
                    if self.pending and self.pending["id"] == event[1]:
                        self.pending["acked"] = True
                elif kind == "command_failed":
                    if self.pending and self.pending["id"] == event[1]:
                        self.pending = None
                        self.haptics_armed = False
                        self.sync_fault = True
                        self.motors_off(force=True)
                        self.tell("Unity command failed: " + event[2])
            now = time.monotonic()
            if self.online and now - self.last_status_at >= STATUS_TIMEOUT_S:
                self.online = False
                self.haptics_armed = False
                self.status = None
                self.motors_off(force=True)
                self.connection.set("HoloLens: status timeout")
                if self.pending:
                    self.sync_fault = True
                self.pending = None
            if self.pending and now - self.pending["created"] > COMMAND_TIMEOUT_S:
                self.pending = None
                self.haptics_armed = False
                self.sync_fault = True
                self.motors_off(force=True)
                self.tell("Trial action not confirmed. Restart both applications.")
            if self.online and self.serial_verified and now - self.last_heartbeat >= HEARTBEAT_S:
                if self.serial_exchange("PING", "PONG"):
                    self.last_heartbeat = time.monotonic()
                else:
                    self.serial_verified = False
                    self.haptics_armed = False
                    self.esp_status.set("ESP32: heartbeat lost — motors disarmed")
                    self.motors_off(force=True)
            self.refresh_buttons()
        finally:
            self.root.after(80, self.update_loop)

    def close(self):
        self.haptics_armed = False
        self.motors_off(force=True)
        threading.Thread(target=self.send_unity_emergency, daemon=True).start()
        self.worker.cancel()
        self.worker.stop_event.set()
        self.serial_generation += 1
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.root.destroy()


if __name__ == "__main__":
    main = tk.Tk()
    Shape2DParticipantApp(main)
    main.mainloop()

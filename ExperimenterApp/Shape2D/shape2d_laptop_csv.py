"""Laptop-only CSV persistence for the RE:GAIN Shape2D 12-trial protocol.

The deployed HoloLens publishes the randomized sequence/status, but never writes
Shape2D CSV files. Files are created on the experimenter's Windows laptop.
"""
import csv
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

TOTAL_TRIALS = 12
SHAPES = ("Square", "Circle", "Triangle", "Diamond", "Pentagon", "Hexagon", "Trapezoid", "Star")
DEFAULT_OUTPUT_DIR = Path.home() / "REGAIN_Shape2D_Data"
EVENT_FIELDS = [
    "Session ID", "Participant ID", "Trial Number", "Condition", "Shape",
    "Visual During Active", "Haptics During Active", "Event", "Response", "Correct",
    "Elapsed Time (s)", "Timestamp (UTC)",
]
SEQUENCE_FIELDS = [
    "Session ID", "Participant ID", "Trial Number", "Condition", "Shape",
    "Visual During Active", "Haptics During Active",
]


def parse_sequence(raw):
    """Validate full *Unity-generated* sequence returned by SHAPE2D:SEQUENCE."""
    fields = (raw or "").strip().split("|")
    if len(fields) != 14 or fields[:2] != ["SEQUENCE", "12"]:
        raise ValueError("Expected SEQUENCE|12| followed by 12 Unity shapes")
    shapes = tuple(fields[2:])
    if any(s not in SHAPES for s in shapes):
        raise ValueError("Unity sequence contains an unsupported shape")
    if shapes[:3] != ("Square", "Circle", "Triangle"):
        raise ValueError("T0 must be Square, Circle, Triangle in fixed order")
    if set(shapes[3:6]) != {"Square", "Circle", "Triangle"}:
        raise ValueError("T1 must contain the three familiar shapes")
    if len(set(shapes[6:9])) != 3 or len(set(shapes[9:12])) != 3:
        raise ValueError("T2/T3 must each contain three distinct shapes")
    return shapes


def _require_pid(pid):
    if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid):
        raise ValueError("Use a coded ID of 1-64 letters, digits, - or _")


def _condition(trial):
    return "T{}".format((trial - 1) // 3)


def _flags(trial):
    return (1, 0) if trial <= 3 else (0, 1)


def _durable_csv(path, rows, mode="w"):
    """Flush file contents to laptop disk before reporting success to the GUI."""
    with path.open(mode, newline="", encoding="utf-8-sig" if mode == "w" else "utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerows(rows)
        handle.flush()
        os.fsync(handle.fileno())


class LaptopSessionLogger:
    def __init__(self, participant_id, sequence, output_dir=DEFAULT_OUTPUT_DIR):
        _require_pid(participant_id)
        if len(sequence) != TOTAL_TRIALS or any(s not in SHAPES for s in sequence):
            raise ValueError("Invalid 12-trial Shape2D sequence")
        self.pid = participant_id
        self.sequence = tuple(sequence)
        self.session_id = "Shape2D_{}_{}".format(
            datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")[:-3],
            uuid.uuid4().hex[:8],
        )
        self.directory = Path(output_dir).expanduser().resolve() / self.session_id
        self.results_path = self.directory / "Shape2DResults.csv"
        self.sequence_path = self.directory / "Shape2DSequence.csv"
        self.started_trial = None
        self.started_at = None
        self.elapsed = {}
        self.responded = set()
        self.prepared = set()
        self.ended = set()
        self.directory.mkdir(parents=True, exist_ok=False)

        rows = [SEQUENCE_FIELDS]
        for trial, shape in enumerate(self.sequence, start=1):
            visual, haptic = _flags(trial)
            rows.append([self.session_id, self.pid, trial, _condition(trial), shape,
                         visual, haptic])
        _durable_csv(self.sequence_path, rows)
        _durable_csv(self.results_path, [EVENT_FIELDS])

    def _assert_trial(self, packet):
        trial = int(packet["trial"])
        if not 1 <= trial <= TOTAL_TRIALS:
            raise ValueError("Invalid trial number in Unity status")
        if packet["stimulus"] != self.sequence[trial - 1]:
            raise ValueError("Unity shape does not match laptop-saved sequence")
        if packet["condition"] != _condition(trial):
            raise ValueError("Unity condition differs from laptop sequence")
        return trial

    def _append(self, trial, event, response="", correct="", elapsed=0.0):
        visual, haptic = _flags(trial)
        timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        row = [self.session_id, self.pid, trial, _condition(trial),
               self.sequence[trial - 1], visual, haptic, event, response, correct,
               "{:.3f}".format(max(0.0, elapsed)), timestamp]
        _durable_csv(self.results_path, [row], mode="a")

    def prepared_event(self, packet):
        trial = self._assert_trial(packet)
        if trial in self.prepared or trial != max(self.prepared, default=0) + 1:
            raise ValueError("Duplicate or out-of-order PREPARE")
        self._append(trial, "Prepared")
        self.prepared.add(trial)

    def started_event(self, packet):
        trial = self._assert_trial(packet)
        if self.started_trial is not None or trial not in self.prepared or trial in self.ended:
            raise ValueError("Invalid START order")
        self._append(trial, "Started")
        self.started_trial = trial
        self.started_at = monotonic()

    def ended_event(self, packet):
        trial = self._assert_trial(packet)
        if self.started_trial != trial or self.started_at is None:
            raise ValueError("END without a matching recorded START")
        elapsed = monotonic() - self.started_at
        self._append(trial, "Ended", elapsed=elapsed)
        self.elapsed[trial] = elapsed
        self.started_trial = None
        self.started_at = None
        self.ended.add(trial)

    def response_event(self, packet, answer):
        trial = self._assert_trial(packet)
        if trial not in self.ended or trial in self.responded or answer not in SHAPES + ("Unsure", "No Response"):
            raise ValueError("Invalid or duplicate response")
        correct = "1" if answer == self.sequence[trial - 1] else "0"
        self._append(trial, "Response", answer, correct, self.elapsed[trial])
        self.responded.add(trial)

    def interrupt_active(self, reason):
        if self.started_trial is None or self.started_at is None:
            return
        trial = self.started_trial
        elapsed = monotonic() - self.started_at
        self._append(trial, "Interrupted: " + reason[:80], elapsed=elapsed)
        self.started_trial = None
        self.started_at = None

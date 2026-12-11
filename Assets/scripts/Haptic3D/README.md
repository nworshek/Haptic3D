# Haptic3D (retired)

Scripts specific to the **Haptic3D** experiment, which is **retired**.

Archived in place — do **not** delete. The shared `SampleScene.unity` still references these
scripts by GUID, and the project may need to be opened or built again. If Haptic3D is formally
revived later, revisit the folder layout then.

Contents:

- `ExperimentController` — top-level experiment flow and stimulus sequencing.
- `ExperimentWorkspaceCalibration` — per-session workspace calibration.
- `TrialManager` / `TrialLogger` — trial state machine and CSV logging.
- `TestBoundaryManager` — workspace boundary handling for the tracked user.
- `ExperimenterUI` — on-screen experimenter controls.

# Assets/scripts

C# for the RE:GAIN project (Unity 2019.4.41f2, HoloLens). Scripts are grouped by role.
Each subfolder has its own README.

| Folder | Purpose | Status |
|---|---|---|
| `Shape2D/` | The Shape2D 2D-shape task, plus the two scripts coupled to it (`ExperimenterTCPServer`, `SimulatedFingertipController`). | **Active** |
| `Hardware/` | Physical haptic hardware drivers and models (ESP32 serial, actuators, surfaces). | Shared |
| `Tracking/` | HoloLens hand / fingertip tracking. | Shared |
| `Haptic3D/` | The Haptic3D experiment (controller, trials, calibration, UI). | **Retired** |
| `DevTools/` | Editor-only test helpers and HMD mocks. Not in a participant build path. | Dev-only |

## Handover notes

- **Haptic3D is retired** but archived in place. Do not delete it.
- `SampleScene.unity` is shared and references scripts across every folder **by GUID**.
  The `.cs.meta` files carry those GUIDs, so moving a script between folders does not break
  the scene. Deleting a script, or losing its `.meta`, would.
- Participant data and logs are git-ignored (see `.gitignore`): CSVs, `*.log`, and the
  `*_Data` / `Test Data` folders are never committed.

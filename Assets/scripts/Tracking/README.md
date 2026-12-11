# Tracking

Hand- and fingertip-tracking scripts. Shared by both experiments.

- `HoloLensHandTracker` — HoloLens (UWP/WSA) hand-joint tracking. Guarded by `UNITY_WSA`.
- `HoloLensFingertipProxy` — exposes a tracked fingertip transform for downstream consumers,
  with participant-hand selection.

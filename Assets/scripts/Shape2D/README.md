# Shape2D

Scripts for the **Shape2D** experiment (RE:GAIN / Shape2D), the active line of work.

This folder holds the Shape2D stack plus two scripts that are tightly coupled to it:

- `ExperimenterTCPServer` — networked experimenter control; references Shape2D types throughout.
- `SimulatedFingertipController` — fingertip simulation driven against Shape2D shapes.

The remaining `Shape2D*` scripts and `TriangleRender` are the detector, haptics, logging,
cursor, markers, trial management, and workspace calibration for the 2D shape task.

> Note: `SampleScene.unity` (shared with the retired Haptic3D experiment) references these
> scripts by GUID. The `.cs.meta` files carry those GUIDs, so moving files between folders
> does not break scene references.

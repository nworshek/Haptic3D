using UnityEngine;

// Shape2D-only visual and detection cursor.
// Runs after normal hand tracking but before Shape2DDetector (order 200).
[DefaultExecutionOrder(150)]
public class Shape2DPlanarCursor : MonoBehaviour
{
    [Header("References")]
    [Tooltip("Existing tracked fingertip/FingertipManager position (unmodified).")]
    public Transform trackedSource;

    [Tooltip("Sphere that represents the Shape2D fingertip, separate from the tracked source.")]
    public Transform projectedSphere;

    [Tooltip("ShapeInteractionPlane that the participant faces.")]
    public Transform interactionPlane;

    [Header("Placement")]
    [Tooltip("Front surface offset in plane-local meters. Negative Z generally faces the participant in this workspace.")]
    public float frontFaceOffset = -0.008f;

    [Header("Optional HoloLens Tracking")]
    [Tooltip("Optional: assign the HoloLensHandTracker so the projected sphere hides on tracking loss. Leave empty for editor simulation.")]
    public HoloLensHandTracker handTracker;

    void LateUpdate()
    {
        if (trackedSource == null || projectedSphere == null || interactionPlane == null)
            return;

        if (handTracker != null && !handTracker.handDetected)
        {
            if (projectedSphere.gameObject.activeSelf)
                projectedSphere.gameObject.SetActive(false);
            return;
        }

        if (!projectedSphere.gameObject.activeSelf)
            projectedSphere.gameObject.SetActive(true);

        // Convert the real tracked fingertip to the plane's local coordinate frame.
        // This respects workspace calibration and rotation.
        Vector3 localPosition = interactionPlane.InverseTransformPoint(trackedSource.position);

        // X/Y follow the participant, while Z remains fixed on the front face.
        localPosition.z = frontFaceOffset;

        projectedSphere.position = interactionPlane.TransformPoint(localPosition);
    }
}

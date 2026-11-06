using UnityEngine;
using System.Collections.Generic;

public class Shape2DTrialManager : MonoBehaviour
{
    // =========================================================
    // REFERENCES
    // =========================================================

    [Header("References")]
    public Shape2DDetector shapeDetector;
    public Shape2DHapticController hapticController;
    public Shape2DWorkspaceBoundary workspaceBoundary;
    public Shape2DStartMarker startMarker;


    // =========================================================
    // DEVELOPMENT VISUALIZATION
    // =========================================================

    [Header("Development Shape Visualization")]
    // Assign the matching Shape_* roots from CurrentHapticShapes.
    // Only renderers are toggled; the detection geometry remains active.
    public GameObject squareRender;
    public GameObject circleRender;
    public GameObject triangleRender;
    public GameObject diamondRender;
    public GameObject pentagonRender;
    public GameObject hexagonRender;
    public GameObject trapezoidRender;
    public GameObject starRender;

    [Tooltip("Development only. Turn OFF for participant trials.")]
    public bool showDevelopmentShape = true;


    [Header("Workspace Visuals (renderers only)")]
    [Tooltip("Assign renderers for the white backdrop, green region, boundary guides and start marker. Do not assign tracking or detector components.")]
    public Renderer[] workspaceVisualRenderers;

    // =========================================================
    // TRIAL STATE
    // =========================================================

    public enum TrialState
    {
        Idle,
        Prepared,
        Active,
        Complete
    }

    [Header("Trial State")]
    public TrialState currentState = TrialState.Idle;

    public const int TotalTrials = 12;
    private readonly Shape2DDetector.ShapeType[] trialSequence = new Shape2DDetector.ShapeType[TotalTrials];
    private bool sequenceGenerated = false;
    public int CurrentConditionIndex => currentTrialNumber < 1 ? -1 : (currentTrialNumber - 1) / 3;
    public string CurrentCondition => CurrentConditionIndex < 0 ? "None" : "T" + CurrentConditionIndex;
    public bool CurrentTrialUsesHaptics => CurrentConditionIndex > 0;

    private void GenerateSequence()
    {
        Shape2DDetector.ShapeType[] familiar = {
            Shape2DDetector.ShapeType.Square,
            Shape2DDetector.ShapeType.Circle,
            Shape2DDetector.ShapeType.Triangle
        };
        Shape2DDetector.ShapeType[] sharedRandomPool = {
            Shape2DDetector.ShapeType.Square,
            Shape2DDetector.ShapeType.Circle,
            Shape2DDetector.ShapeType.Triangle,
            Shape2DDetector.ShapeType.Diamond,
            Shape2DDetector.ShapeType.Pentagon,
            Shape2DDetector.ShapeType.Hexagon,
            Shape2DDetector.ShapeType.Trapezoid,
            Shape2DDetector.ShapeType.Star,
        };
        trialSequence[0] = familiar[0];
        trialSequence[1] = familiar[1];
        trialSequence[2] = familiar[2];
        for (int block = 1; block <= 3; block++)
        {
            // T1 uses only familiar stimuli. T2 and T3 each draw three distinct
            // shapes independently from the SAME pool. Between-block repeats allowed.
            var pool = new List<Shape2DDetector.ShapeType>(
                block == 1 ? familiar : sharedRandomPool);
            for (int i = 0; i < 3; i++)
            {
                int choice = Random.Range(0, pool.Count);
                trialSequence[block * 3 + i] = pool[choice];
                pool.RemoveAt(choice);
            }
        }
        sequenceGenerated = true;
    }

    public Shape2DDetector.ShapeType GetShapeForTrial(int number)
    {
        if (!sequenceGenerated) GenerateSequence();
        if (number < 1 || number > TotalTrials) throw new System.ArgumentOutOfRangeException(nameof(number));
        return trialSequence[number - 1];
    }
    public int currentTrialNumber = 0;
    public string participantResponse = "";
    public bool responseRecorded = false;
    public bool trialActive = false;


    // =========================================================
    // CURRENT SHAPE
    // =========================================================

    [Header("Current Shape")]
    public Shape2DDetector.ShapeType currentShape =
        Shape2DDetector.ShapeType.Square;


    // =========================================================
    // WORKSPACE STATUS
    // =========================================================

    [Header("Workspace Status")]
    public bool fingertipInsideWorkspace = false;
    public bool fingertipAtStart = false;
    public bool participantReady = false;


    // =========================================================
    // EXPERIMENTER TEST MODE
    // =========================================================

    [Header("Experimenter Test Mode")]
    public bool experimenterTestMode = false;


    // =========================================================
    // START
    // =========================================================

    void Start()
    {
        GenerateSequence();
        currentState = TrialState.Idle;
        currentTrialNumber = 0;
        participantResponse = "";
        responseRecorded = false;
        trialActive = false;
        experimenterTestMode = false;

        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        if (shapeDetector != null)
        {
            shapeDetector.SetActiveShape(currentShape);
        }

        UpdateShapeVisualization();
    }


    // =========================================================
    // UPDATE
    // =========================================================

    void Update()
    {
        UpdateWorkspaceStatus();
    }


    // =========================================================
    // WORKSPACE STATUS
    // =========================================================

    private void UpdateWorkspaceStatus()
    {
        if (workspaceBoundary != null)
        {
            fingertipInsideWorkspace =
                workspaceBoundary.IsFingertipInsideWorkspace();
        }
        else
        {
            fingertipInsideWorkspace = false;
        }


        if (startMarker != null)
        {
            fingertipAtStart =
                startMarker.IsFingertipAtStart();
        }
        else
        {
            fingertipAtStart = false;
        }


        participantReady =
            fingertipInsideWorkspace &&
            fingertipAtStart;
    }


    // =========================================================
    // PREPARE PARTICIPANT TRIAL
    // =========================================================

    public void PrepareTrial(
        int trialNumber,
        Shape2DDetector.ShapeType shape
    )
    {
        if (experimenterTestMode)
        {
            Debug.LogWarning(
                "Cannot prepare participant trial while " +
                "Shape2D Test Mode is active."
            );

            return;
        }

        if (trialActive)
        {
            Debug.LogWarning(
                "Cannot prepare a new Shape2D trial " +
                "while another trial is active."
            );

            return;
        }

        if (trialNumber < 1 || trialNumber > TotalTrials ||
            shape != GetShapeForTrial(trialNumber) ||
            (currentTrialNumber != 0 && (currentState != TrialState.Complete || trialNumber != currentTrialNumber + 1)) ||
            (currentTrialNumber == 0 && trialNumber != 1))
        {
            Debug.LogWarning("Invalid Shape2D trial progression.");
            return;
        }

        currentTrialNumber = trialNumber;
        participantResponse = "";
        responseRecorded = false;
        currentShape = shape;
        currentState = TrialState.Prepared;
        SetDevelopmentVisualization(false);

        if (shapeDetector != null)
        {
            shapeDetector.SetActiveShape(shape);
        }

        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        UpdateShapeVisualization();

        Debug.Log(
            "Shape2D trial prepared: Trial " +
            currentTrialNumber +
            " | Shape: " +
            currentShape
        );
    }


    // =========================================================
    // START PARTICIPANT TRIAL
    // =========================================================

    public void StartTrial()
    {
        if (experimenterTestMode)
        {
            Debug.LogWarning(
                "Cannot start participant trial while " +
                "Shape2D Test Mode is active."
            );

            return;
        }

        if (currentState != TrialState.Prepared)
        {
            Debug.LogWarning(
                "Shape2D trial must be prepared before starting."
            );

            return;
        }

        currentState = TrialState.Active;
        trialActive = true;
        UpdateShapeVisualization();

        if (hapticController != null)
        {
            if (CurrentTrialUsesHaptics) hapticController.EnableHaptics();
            else hapticController.DisableHaptics();
        }

        Debug.Log(
            "Shape2D trial started: Trial " +
            currentTrialNumber +
            " | Shape: " +
            currentShape
        );
    }


    // =========================================================
    // END PARTICIPANT TRIAL
    // =========================================================

    public void EndTrial()
    {
        if (!trialActive)
        {
            Debug.LogWarning(
                "No active Shape2D trial to end."
            );

            return;
        }

        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        trialActive = false;
        currentState = TrialState.Complete;
        UpdateShapeVisualization();
        // Await the experimenter's oral-response entry before advancing.
        responseRecorded = false;

        Debug.Log(
            "Shape2D trial ended: Trial " +
            currentTrialNumber
        );
    }


    // =========================================================
    // TWELVE-TRIAL PARTICIPANT SEQUENCE
    // =========================================================
    public bool PrepareNextTrial()
    {
        if (experimenterTestMode || trialActive || currentTrialNumber >= TotalTrials)
            return false;
        if (currentTrialNumber > 0 && (currentState != TrialState.Complete || !responseRecorded))
            return false;
        int next = currentTrialNumber + 1;
        PrepareTrial(next, GetShapeForTrial(next));
        return currentState == TrialState.Prepared && currentTrialNumber == next;
    }

    public bool RecordResponse(string response)
    {
        if (currentState != TrialState.Complete || responseRecorded)
            return false;
        if (string.IsNullOrWhiteSpace(response)) return false;
        participantResponse = response;
        responseRecorded = true;
        return true;
    }

    public bool ExperimentComplete()
    {
        return currentTrialNumber == TotalTrials &&
               currentState == TrialState.Complete && responseRecorded;
    }

    // =========================================================
    // ENTER EXPERIMENTER TEST MODE
    // =========================================================

    public void EnterTestMode()
    {
        if (trialActive)
        {
            Debug.LogWarning(
                "Cannot enter Shape2D Test Mode " +
                "during an active participant trial."
            );

            return;
        }

        experimenterTestMode = true;
        currentState = TrialState.Idle;
        SetDevelopmentVisualization(true);

        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        UpdateShapeVisualization();

        Debug.Log(
            "Shape2D Experimenter Test Mode entered."
        );
    }


    // =========================================================
    // EXIT EXPERIMENTER TEST MODE
    // =========================================================

    public void ExitTestMode()
    {
        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        experimenterTestMode = false;
        currentState = TrialState.Idle;
        trialActive = false;
        SetDevelopmentVisualization(false);

        UpdateShapeVisualization();

        Debug.Log(
            "Shape2D Experimenter Test Mode exited."
        );
    }


    // =========================================================
    // TEST SHAPES
    // =========================================================

    public void TestSquare()
    {
        SelectTestShape(
            Shape2DDetector.ShapeType.Square
        );
    }

    public void TestCircle()
    {
        SelectTestShape(
            Shape2DDetector.ShapeType.Circle
        );
    }

    public void TestTriangle()
    {
        SelectTestShape(
            Shape2DDetector.ShapeType.Triangle
        );
    }


    // =========================================================
    // SELECT TEST SHAPE
    // =========================================================

    private void SelectTestShape(
        Shape2DDetector.ShapeType shape
    )
    {
        if (!experimenterTestMode)
        {
            Debug.LogWarning(
                "Enter Shape2D Test Mode before " +
                "selecting a test shape."
            );

            return;
        }

        currentShape = shape;

        if (shapeDetector != null)
        {
            shapeDetector.SetActiveShape(shape);
        }

        // Always disable haptics when switching shapes.
        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        UpdateShapeVisualization();

        Debug.Log(
            "Shape2D test shape selected: " +
            currentShape
        );
    }


    // =========================================================
    // ENABLE TEST HAPTICS
    // =========================================================

    public void EnableTestHaptics()
    {
        if (!experimenterTestMode)
        {
            Debug.LogWarning(
                "Cannot enable Shape2D test haptics " +
                "outside Experimenter Test Mode."
            );

            return;
        }

        if (hapticController != null)
        {
            hapticController.EnableHaptics();
        }

        Debug.Log(
            "Shape2D Test Mode haptics enabled."
        );
    }


    // =========================================================
    // DISABLE TEST HAPTICS
    // =========================================================

    public void DisableTestHaptics()
    {
        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        Debug.Log(
            "Shape2D Test Mode haptics disabled."
        );
    }


    // =========================================================
    // DEVELOPMENT SHAPE VISUALIZATION
    // =========================================================

    private void UpdateShapeVisualization()
    {
        // Participant trials: show the current shape in T0 only.
        // T1, T2 and T3 are haptic conditions: hide ALL shape visuals.
        // Experimenter test mode may show the selected shape for setup.
        // Keep GameObjects active so their nonvisual components still run.
        bool showShapes = (experimenterTestMode && showDevelopmentShape) ||
                          (currentState == TrialState.Active && CurrentConditionIndex == 0);
        SetShapeRenderers(squareRender, showShapes && currentShape == Shape2DDetector.ShapeType.Square);
        SetShapeRenderers(circleRender, showShapes && currentShape == Shape2DDetector.ShapeType.Circle);
        SetShapeRenderers(triangleRender, showShapes && currentShape == Shape2DDetector.ShapeType.Triangle);
        SetShapeRenderers(diamondRender, showShapes && currentShape == Shape2DDetector.ShapeType.Diamond);
        SetShapeRenderers(pentagonRender, showShapes && currentShape == Shape2DDetector.ShapeType.Pentagon);
        SetShapeRenderers(hexagonRender, showShapes && currentShape == Shape2DDetector.ShapeType.Hexagon);
        SetShapeRenderers(trapezoidRender, showShapes && currentShape == Shape2DDetector.ShapeType.Trapezoid);
        SetShapeRenderers(starRender, showShapes && currentShape == Shape2DDetector.ShapeType.Star);

        // Workspace is visible for setup and test mode, hidden once trials are prepared.
        bool showWorkspace = currentTrialNumber == 0 || experimenterTestMode;
        if (workspaceVisualRenderers != null)
        {
            foreach (Renderer visual in workspaceVisualRenderers)
            {
                if (visual != null) visual.enabled = showWorkspace;
            }
        }

        // Unity Gizmos are editor-only debug drawings, separate from rendered shapes.
        if (shapeDetector != null) shapeDetector.showDebugShape = showShapes;
    }

    private static void SetShapeRenderers(GameObject root, bool visible)
    {
        if (root == null) return;
        foreach (Renderer renderer in root.GetComponentsInChildren<Renderer>(true))
        {
            renderer.enabled = visible;
        }
    }


    // =========================================================
    // SET DEVELOPMENT VISUALIZATION
    // =========================================================

    public void SetDevelopmentVisualization(bool visible)
    {
        showDevelopmentShape = visible;
        UpdateShapeVisualization();
    }


    // =========================================================
    // EMERGENCY STOP
    // =========================================================

    public void EmergencyStop()
    {
        if (hapticController != null)
        {
            hapticController.EmergencyStop();
        }

        trialActive = false;
        experimenterTestMode = false;
        currentState = TrialState.Idle;
        SetDevelopmentVisualization(false);

        Debug.Log(
            "Shape2D EMERGENCY STOP."
        );
    }


    // =========================================================
    // STATUS HELPERS
    // =========================================================

    public Shape2DDetector.ShapeType GetCurrentShape()
    {
        return currentShape;
    }

    public TrialState GetTrialState()
    {
        return currentState;
    }

    public bool IsTrialActive()
    {
        return trialActive;
    }

    public bool IsTestModeActive()
    {
        return experimenterTestMode;
    }

    public bool IsParticipantReady()
    {
        return participantReady;
    }


    // =========================================================
    // DISABLE
    // =========================================================

    void OnDisable()
    {
        if (hapticController != null)
        {
            hapticController.DisableHaptics();
        }

        trialActive = false;
    }
}
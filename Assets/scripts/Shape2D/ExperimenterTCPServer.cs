using UnityEngine;
using System;
using System.Collections.Generic;

#if WINDOWS_UWP && !UNITY_EDITOR
using Windows.Networking.Sockets;
using Windows.Storage.Streams;
#else
using System.Net;
using System.Net.Sockets;
using System.IO;
using System.Threading;
#endif


[DefaultExecutionOrder(400)]
public class ExperimenterTCPServer : MonoBehaviour
{
    [Header("Experiment")]
    public ExperimentController experimentController;

    [Header("Hardware")]
    public ESP32Serial esp32Serial;

    [Header("HoloLens Hand Tracking")]
    public HoloLensFingertipProxy holoLensFingertipProxy;

    [Header("Haptic3D Workspace Calibration")]
    public ExperimentWorkspaceCalibration workspaceCalibration;

    [Header("Temporary Simulated Hand Control")]
    public SimulatedFingertipController simulatedFingertipController;


    // =========================================================
    // SHAPE2D REFERENCES
    // =========================================================

    [Header("Shape2D Experiment")]
    public Shape2DTrialManager shape2DTrialManager;
    public Shape2DLogger shape2DLogger;
    public Shape2DWorkspaceCalibration shape2DWorkspaceCalibration;


    [Header("TCP Settings")]
    public int port = 5055;


    // =========================================================
    // SHARED COMMAND QUEUE
    // =========================================================

    private readonly Queue<string> commandQueue =
        new Queue<string>();

    private readonly object commandLock =
        new object();


    // =========================================================
    // SHARED STATUS SNAPSHOT
    // =========================================================

    // Existing 11-field STATUS packet retained for older clients.
    private string statusSnapshot =
        "STATUS|0|0|None|None|WAITING|DISCONNECTED|0|0|0|0";

    // Shape2D-only extended status, requested with SHAPE2D:STATUS.
    // Fields 0..10 are compatible with the old STATUS layout; the
    // final fields are response state and participant-ready flag.
    private string shape2DStatusSnapshot =
        "STATUS|0|12|None|None|IDLE|DISCONNECTED|0|0|0|0|NONE|0";

    private string shape2DSequenceSnapshot = "SEQUENCE|UNAVAILABLE";

    private readonly object statusLock =
        new object();


    // =========================================================
    // PLATFORM-SPECIFIC SERVER OBJECTS
    // =========================================================

#if WINDOWS_UWP && !UNITY_EDITOR

    private StreamSocketListener uwpListener;

#else

    private TcpListener listener;
    private Thread serverThread;
    private bool serverRunning = false;

#endif


    // =========================================================
    // START
    // =========================================================

    void Start()
    {
        if (experimentController == null)
        {
            experimentController =
                FindObjectOfType<ExperimentController>();
        }

        if (esp32Serial == null)
        {
            esp32Serial =
                FindObjectOfType<ESP32Serial>();
        }

        if (holoLensFingertipProxy == null)
        {
            holoLensFingertipProxy =
                FindObjectOfType<HoloLensFingertipProxy>();
        }

        if (workspaceCalibration == null)
        {
            workspaceCalibration =
                FindObjectOfType<ExperimentWorkspaceCalibration>();
        }

        if (simulatedFingertipController == null)
        {
            simulatedFingertipController =
                FindObjectOfType<SimulatedFingertipController>();
        }

        if (shape2DTrialManager == null)
        {
            shape2DTrialManager =
                FindObjectOfType<Shape2DTrialManager>();
        }

        if (shape2DLogger == null)
            shape2DLogger = FindObjectOfType<Shape2DLogger>();

        if (shape2DWorkspaceCalibration == null)
        {
            shape2DWorkspaceCalibration =
                FindObjectOfType<Shape2DWorkspaceCalibration>();
        }


        if (experimentController == null && shape2DTrialManager == null)
        {
            Debug.LogError("No experiment controller available.");
            enabled = false;
            return;
        }

        if (esp32Serial == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: ESP32Serial not found."
            );
        }

        if (holoLensFingertipProxy == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: HoloLensFingertipProxy not found."
            );
        }

        if (workspaceCalibration == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: Haptic3D calibration not found."
            );
        }

        if (simulatedFingertipController == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: SimulatedFingertipController not found."
            );
        }

        if (shape2DTrialManager == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: Shape2DTrialManager not found."
            );
        }

        if (shape2DWorkspaceCalibration == null)
        {
            Debug.LogWarning(
                "ExperimenterTCPServer: Shape2DWorkspaceCalibration not found."
            );
        }


        UpdateStatusSnapshot();

        StartServer();
    }


    // =========================================================
    // UPDATE
    // =========================================================

    void Update()
    {
        while (true)
        {
            string commandToProcess = null;

            lock (commandLock)
            {
                if (commandQueue.Count > 0)
                {
                    commandToProcess =
                        commandQueue.Dequeue();
                }
            }

            if (string.IsNullOrEmpty(commandToProcess))
            {
                break;
            }

            ProcessCommand(commandToProcess);
        }


    }

    void LateUpdate()
    {
        UpdateStatusSnapshot();
    }


    // =========================================================
    // STATUS
    // =========================================================

    private void UpdateStatusSnapshot()
    {
        if (experimentController == null && shape2DTrialManager == null)
        {
            return;
        }


        int trialNumber = 0;
        int totalTrials = 3;
        string condition = "Haptic Only";
        string stimulus = "None";
        string trialStatus = "WAITING";
        if (shape2DTrialManager != null)
        {
            trialNumber = shape2DTrialManager.currentTrialNumber;
            totalTrials = Shape2DTrialManager.TotalTrials;
            condition = shape2DTrialManager.CurrentCondition;
            stimulus = trialNumber > 0 ? shape2DTrialManager.GetCurrentShape().ToString() : "None";
            trialStatus = shape2DTrialManager.ExperimentComplete() ? "EXPERIMENT COMPLETE" :
                shape2DTrialManager.IsTestModeActive() ? "TEST MODE" :
                shape2DTrialManager.GetTrialState().ToString().ToUpperInvariant();
        }
        else if (experimentController != null)
        {
            trialNumber = experimentController.GetCurrentTrialNumber();
            totalTrials = experimentController.GetTotalTrials();
            condition = GetReadableCondition(experimentController.GetCurrentCondition());
            stimulus = experimentController.GetCurrentStimulus();
            trialStatus = experimentController.GetTrialStatus();
        }

        string espStatus = "DISCONNECTED";

        int motorIntensity = 0;
        int motor1Intensity = 0;
        int motor2Intensity = 0;
        int motor3Intensity = 0;


        if (esp32Serial != null)
        {
            if (esp32Serial.IsConnected)
            {
                espStatus = "CONNECTED";
            }

            motorIntensity =
                esp32Serial.GetCurrentIntensity();

            motor1Intensity =
                esp32Serial.GetMotorIntensity(1);

            motor2Intensity =
                esp32Serial.GetMotorIntensity(2);

            motor3Intensity =
                esp32Serial.GetMotorIntensity(3);
        }


        // IMPORTANT:
        // Keep this as the existing 11-field STATUS packet.

        string snapshot =
            "STATUS|" +
            trialNumber + "|" +
            totalTrials + "|" +
            condition + "|" +
            stimulus + "|" +
            trialStatus + "|" +
            espStatus + "|" +
            motorIntensity + "|" +
            motor1Intensity + "|" +
            motor2Intensity + "|" +
            motor3Intensity;


        // Separate Shape2D snapshot so the new GUI can poll Shape2D
        // explicitly, independent of Haptic3D's command vocabulary.
        string shapeSnapshot =
            "STATUS|0|12|None|None|IDLE|" + espStatus + "|" +
            motorIntensity + "|" + motor1Intensity + "|" +
            motor2Intensity + "|" + motor3Intensity + "|NONE|0";

        if (shape2DTrialManager != null)
        {
            Shape2DTrialManager manager = shape2DTrialManager;
            string shapeState = manager.ExperimentComplete() ? "EXPERIMENT COMPLETE" :
                manager.IsTestModeActive() ? "TEST MODE" :
                manager.GetTrialState().ToString().ToUpperInvariant();
            // Step 5: the 13-field Shape2D packet also exposes an explicit
            // test-mode haptics flag in the existing response-state slot.
            // This avoids changing the field count or the Haptic3D STATUS packet.
            string answerState = manager.IsTestModeActive() ?
                (manager.hapticController != null && manager.hapticController.hapticsEnabled ? "TEST_ON" : "TEST_OFF") :
                manager.responseRecorded ? "RECORDED" :
                manager.GetTrialState() == Shape2DTrialManager.TrialState.Complete ? "PENDING" : "NONE";

            shapeSnapshot =
                "STATUS|" + manager.currentTrialNumber + "|" + Shape2DTrialManager.TotalTrials + "|" +
                manager.CurrentCondition + "|" +
                (manager.currentTrialNumber > 0 || manager.IsTestModeActive() ? manager.GetCurrentShape().ToString() : "None") + "|" +
                shapeState + "|" + espStatus + "|" +
                motorIntensity + "|" + motor1Intensity + "|" +
                motor2Intensity + "|" + motor3Intensity + "|" +
                answerState + "|" + (manager.IsParticipantReady() ? "1" : "0");
        }

        // Export the *actual Unity-randomized* 12-trial sequence to the laptop.
        // Built on Unity's main thread; TCP handler only reads an immutable snapshot.
        string sequenceSnapshot = "SEQUENCE|UNAVAILABLE";
        if (shape2DTrialManager != null)
        {
            string[] shapes = new string[Shape2DTrialManager.TotalTrials];
            for (int i = 1; i <= Shape2DTrialManager.TotalTrials; ++i)
                shapes[i - 1] = shape2DTrialManager.GetShapeForTrial(i).ToString();
            sequenceSnapshot = "SEQUENCE|" + Shape2DTrialManager.TotalTrials + "|" +
                               string.Join("|", shapes);
        }

        lock (statusLock)
        {
            statusSnapshot = snapshot;
            shape2DStatusSnapshot = shapeSnapshot;
            shape2DSequenceSnapshot = sequenceSnapshot;
        }
    }

    // Called by TCP receiver threads: do not touch Unity objects here.
    // Snapshots are produced on Unity's main thread in LateUpdate.
    private bool TryGetStatusResponse(string command, out string response)
    {
        response = null;
        bool isSharedStatus = command.Equals("STATUS", StringComparison.OrdinalIgnoreCase);
        bool isShapeStatus = command.Equals("SHAPE2D:STATUS", StringComparison.OrdinalIgnoreCase);
        bool isShapeSequence = command.Equals("SHAPE2D:SEQUENCE", StringComparison.OrdinalIgnoreCase);
        if (!isSharedStatus && !isShapeStatus && !isShapeSequence) return false;

        lock (statusLock)
        {
            response = isShapeSequence ? shape2DSequenceSnapshot :
                       isShapeStatus ? shape2DStatusSnapshot : statusSnapshot;
        }
        return true;
    }


    // =========================================================
    // CONDITION NAME
    // =========================================================

    private string GetReadableCondition(string condition)
    {
        switch (condition)
        {
            case "VisualExploration":
                return "Visual Exploration";

            case "HapticOnly":
                return "Haptic Only";

            case "Neutral":
                return "Neutral";

            default:
                return condition;
        }
    }


    // =========================================================
    // START SERVER
    // =========================================================

    private void StartServer()
    {
#if WINDOWS_UWP && !UNITY_EDITOR

        StartUWPServer();

#else

        StartDesktopServer();

#endif
    }


    // =========================================================
    // UWP / HOLOLENS SERVER
    // =========================================================

#if WINDOWS_UWP && !UNITY_EDITOR

    private async void StartUWPServer()
    {
        try
        {
            uwpListener =
                new StreamSocketListener();

            uwpListener.ConnectionReceived +=
                OnUWPConnectionReceived;

            await uwpListener.BindServiceNameAsync(
                port.ToString()
            );

            Debug.Log(
                "Experimenter UWP TCP Server started on port " +
                port
            );
        }
        catch (Exception e)
        {
            Debug.LogError(
                "UWP TCP Server failed to start: " +
                e.Message
            );
        }
    }


    private async void OnUWPConnectionReceived(
        StreamSocketListener sender,
        StreamSocketListenerConnectionReceivedEventArgs args
    )
    {
        try
        {
            using (StreamSocket socket = args.Socket)
            using (
                DataReader reader =
                    new DataReader(socket.InputStream)
            )
            using (
                DataWriter writer =
                    new DataWriter(socket.OutputStream)
            )
            {
                reader.InputStreamOptions =
                    InputStreamOptions.Partial;

                uint bytesLoaded =
                    await reader.LoadAsync(1024);

                if (bytesLoaded == 0)
                {
                    return;
                }

                string received =
                    reader.ReadString(bytesLoaded);

                if (string.IsNullOrEmpty(received))
                {
                    return;
                }

                string command =
                    received.Trim();


                string response;
                if (TryGetStatusResponse(command, out response))
                {

                    writer.WriteString(
                        response + "\n"
                    );

                    await writer.StoreAsync();
                    await writer.FlushAsync();

                    return;
                }


                lock (commandLock)
                {
                    commandQueue.Enqueue(command);
                }

                writer.WriteString("OK\n");

                await writer.StoreAsync();
                await writer.FlushAsync();
            }
        }
        catch (Exception e)
        {
            Debug.LogWarning(
                "UWP TCP connection error: " +
                e.Message
            );
        }
    }

#endif


    // =========================================================
    // DESKTOP TCP SERVER
    // =========================================================

#if !WINDOWS_UWP || UNITY_EDITOR

    private void StartDesktopServer()
    {
        try
        {
            listener =
                new TcpListener(
                    IPAddress.Any,
                    port
                );

            listener.Start();

            serverRunning = true;

            serverThread =
                new Thread(DesktopServerLoop);

            serverThread.IsBackground = true;

            serverThread.Start();

            Debug.Log(
                "Experimenter Desktop TCP Server started on port " +
                port
            );
        }
        catch (Exception e)
        {
            Debug.LogError(
                "Desktop TCP Server failed to start: " +
                e.Message
            );
        }
    }


    private void DesktopServerLoop()
    {
        while (serverRunning)
        {
            try
            {
                using (
                    TcpClient client =
                        listener.AcceptTcpClient()
                )
                using (
                    NetworkStream stream =
                        client.GetStream()
                )
                using (
                    StreamReader reader =
                        new StreamReader(stream)
                )
                using (
                    StreamWriter writer =
                        new StreamWriter(stream)
                )
                {
                    writer.AutoFlush = true;

                    string received =
                        reader.ReadLine();

                    if (string.IsNullOrEmpty(received))
                    {
                        continue;
                    }

                    string command =
                        received.Trim();


                    string response;
                    if (TryGetStatusResponse(command, out response))
                    {

                        writer.WriteLine(response);

                        continue;
                    }


                    lock (commandLock)
                    {
                        commandQueue.Enqueue(command);
                    }

                    writer.WriteLine("OK");
                }
            }
            catch (SocketException)
            {
                if (!serverRunning)
                {
                    return;
                }
            }
            catch (Exception e)
            {
                if (serverRunning)
                {
                    Debug.LogWarning(
                        "Desktop TCP Server error: " +
                        e.Message
                    );
                }
            }
        }
    }

#endif


    // =========================================================
    // PROCESS COMMAND
    // =========================================================

    private void ProcessCommand(string command)
    {
        Debug.Log(
            "Experimenter command received: " +
            command
        );


        // =====================================================
        // SHAPE2D-ONLY PARTICIPANT ID (does not modify Haptic3D)
        // =====================================================
        if (command.StartsWith("SHAPE2D:PARTICIPANT:", StringComparison.OrdinalIgnoreCase))
        {
            if (shape2DLogger != null)
                shape2DLogger.SetParticipantID(command.Substring("SHAPE2D:PARTICIPANT:".Length).Trim());
            else
                Debug.LogWarning("Shape2DLogger not assigned; participant ID not recorded.");
            return;
        }

        // =====================================================
        // LAPTOP CSV HANDSHAKE - Python fsyncs CSVs BEFORE this command.
        // =====================================================
        const string laptopArmPrefix = "SHAPE2D:LOGGER:ARM:";
        if (command.StartsWith(laptopArmPrefix, StringComparison.OrdinalIgnoreCase))
        {
            string id = command.Substring(laptopArmPrefix.Length).Trim();
            if (shape2DLogger == null || !shape2DLogger.ArmLaptopLogging(id))
                Debug.LogError("Shape2D: laptop logger arm failed.");
            return;
        }

        // =====================================================
        // PARTICIPANT ID (original shared command, unchanged)
        // =====================================================

        if (
            command.StartsWith(
                "PARTICIPANT:",
                StringComparison.OrdinalIgnoreCase
            )
        )
        {
            string participantID =
                command.Substring(
                    "PARTICIPANT:".Length
                ).Trim();


            if (TrialLogger.Instance != null)
            {
                TrialLogger.Instance
                    .SetParticipantID(participantID);
            }

            if (shape2DLogger != null)
                shape2DLogger.SetParticipantID(participantID);

            return;
        }


        // =====================================================
        // PARTICIPANT HAND
        // =====================================================

        if (
            command.StartsWith(
                "HAND:",
                StringComparison.OrdinalIgnoreCase
            )
        )
        {
            string selectedHand =
                command.Substring(
                    "HAND:".Length
                ).Trim();


            if (holoLensFingertipProxy == null)
            {
                Debug.LogWarning(
                    "HoloLensFingertipProxy unavailable."
                );

                return;
            }


            if (
                selectedHand.Equals(
                    "RIGHT",
                    StringComparison.OrdinalIgnoreCase
                )
            )
            {
                holoLensFingertipProxy
                    .SetParticipantHandRight();
            }
            else if (
                selectedHand.Equals(
                    "LEFT",
                    StringComparison.OrdinalIgnoreCase
                )
            )
            {
                holoLensFingertipProxy
                    .SetParticipantHandLeft();
            }

            return;
        }


        string upperCommand =
            command.ToUpper();


        // =====================================================
        // SIMULATED HAND
        // =====================================================

        if (simulatedFingertipController != null)
        {
            switch (upperCommand)
            {
                case "MOVE:LEFT":

                    simulatedFingertipController
                        .SetRemoteMovement(-1f, 0f, 0f);

                    return;


                case "MOVE:RIGHT":

                    simulatedFingertipController
                        .SetRemoteMovement(1f, 0f, 0f);

                    return;


                case "MOVE:UP":

                    simulatedFingertipController
                        .SetRemoteMovement(0f, 1f, 0f);

                    return;


                case "MOVE:DOWN":

                    simulatedFingertipController
                        .SetRemoteMovement(0f, -1f, 0f);

                    return;


                case "MOVE:FORWARD":

                    simulatedFingertipController
                        .SetRemoteMovement(0f, 0f, 1f);

                    return;


                case "MOVE:BACK":

                    simulatedFingertipController
                        .SetRemoteMovement(0f, 0f, -1f);

                    return;


                case "MOVE:STOP":

                    simulatedFingertipController
                        .StopRemoteMovement();

                    return;


                case "RESET_HAND":

                    simulatedFingertipController
                        .ResetFingertip();

                    return;
            }
        }


        // =====================================================
        // SHAPE2D ORAL RESPONSE (free-text, only after END)
        // =====================================================
        const string responsePrefix = "SHAPE2D:RESPONSE:";
        if (command.StartsWith(responsePrefix, StringComparison.OrdinalIgnoreCase))
        {
            if (shape2DTrialManager == null) return;

            string responseText = command.Substring(responsePrefix.Length).Trim();
            if (responseText.Length == 0 || responseText.Length > 100 ||
                responseText.IndexOf('|') >= 0 || responseText.IndexOf('\n') >= 0 ||
                responseText.IndexOf('\r') >= 0)
            {
                Debug.LogWarning("Shape2D response rejected: blank/invalid/over 100 characters.");
                return;
            }

            // Normalize standard responses. Shape names are taken from the
            // current Shape2DDetector.ShapeType enum (eight active shapes).
            if (responseText.Equals("NO_RESPONSE", StringComparison.OrdinalIgnoreCase) ||
                     responseText.Equals("No response", StringComparison.OrdinalIgnoreCase))
                responseText = "No Response";
            else if (responseText.Equals("Unsure", StringComparison.OrdinalIgnoreCase))
                responseText = "Unsure";
            else
            {
                // Canonicalize known shapes for case-insensitive scoring.
                foreach (Shape2DDetector.ShapeType shape in Enum.GetValues(typeof(Shape2DDetector.ShapeType)))
                {
                    if (responseText.Equals(shape.ToString(), StringComparison.OrdinalIgnoreCase))
                    {
                        responseText = shape.ToString();
                        break;
                    }
                }
            }

            // Only commit the response state after its CSV row is actually saved.
            if (shape2DTrialManager.GetTrialState() != Shape2DTrialManager.TrialState.Complete ||
                shape2DTrialManager.responseRecorded)
            {
                Debug.LogWarning("Shape2D response rejected: END trial first, or response already entered.");
                return;
            }
            if (shape2DLogger == null ||
                !shape2DLogger.RecordShape2DResponse(shape2DTrialManager.currentTrialNumber,
                    shape2DTrialManager.GetCurrentShape().ToString(), responseText))
            {
                Debug.LogError("Shape2D response not saved; remain on this trial and retry.");
                return;
            }
            if (!shape2DTrialManager.RecordResponse(responseText))
                Debug.LogError("Shape2D response saved but trial manager rejected it; review log before proceeding.");
            return;
        }

        // =====================================================
        // SHAPE2D TRIAL / TEST MODE COMMANDS
        // =====================================================

        switch (upperCommand)
        {
            case "SHAPE2D:TRIAL:PREPARE":
            case "SHAPE2D:TRIAL:NEXT":  // Alias: only works after END + recorded response.
                // Refuse to prepare a research trial without writable study logs.
                if (shape2DLogger == null || !shape2DLogger.TryInitializeSession())
                {
                    Debug.LogWarning("Shape2D PREPARE blocked: set participant ID and verify writable logs.");
                    return;
                }
                if (shape2DTrialManager != null && shape2DTrialManager.PrepareNextTrial())
                {
                    if (esp32Serial != null) esp32Serial.MotorOff();
                    if (!shape2DLogger.LogShape2DEvent(shape2DTrialManager.currentTrialNumber,
                        shape2DTrialManager.currentShape.ToString(), "Prepared"))
                        Debug.LogError("Shape2D PREPARE event failed to save; inspect CSV before proceeding.");
                }
                return;

            case "SHAPE2D:TRIAL:START":
                if (shape2DTrialManager != null &&
                    shape2DTrialManager.GetTrialState() == Shape2DTrialManager.TrialState.Prepared)
                {
                    // Never run research trials without a coded ID / logger.
                    if (shape2DLogger == null || !shape2DLogger.enableLogging ||
                        string.IsNullOrWhiteSpace(shape2DLogger.participantID))
                    {
                        Debug.LogWarning("Shape2D START blocked: assign enabled Shape2DLogger and participant ID.");
                        return;
                    }

                    // Write START to disk BEFORE enabling participant trial haptics.
                    if (!shape2DLogger.StartShape2DTrial(shape2DTrialManager.currentTrialNumber,
                        shape2DTrialManager.currentShape.ToString()))
                    {
                        Debug.LogError("Shape2D START blocked: CSV write failed.");
                        return;
                    }
                    shape2DTrialManager.StartTrial();
                }
                return;

            case "SHAPE2D:TRIAL:END":
                if (shape2DTrialManager != null && shape2DTrialManager.IsTrialActive())
                {
                    shape2DTrialManager.EndTrial();
                    if (esp32Serial != null) esp32Serial.MotorOff();
                    if (shape2DLogger != null)
                        shape2DLogger.EndShape2DTrial(shape2DTrialManager.currentTrialNumber,
                            shape2DTrialManager.currentShape.ToString());
                }
                return;

            // -------------------------------------------------
            // CALIBRATE
            // -------------------------------------------------

            case "SHAPE2D:CALIBRATE":

                if (shape2DWorkspaceCalibration == null)
                {
                    Debug.LogWarning(
                        "Shape2D workspace calibration unavailable."
                    );

                    return;
                }


                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }


                shape2DWorkspaceCalibration
                    .Calibrate();


                Debug.Log(
                    "Shape2D workspace calibrated."
                );

                return;


            // -------------------------------------------------
            // ENTER TEST MODE
            // -------------------------------------------------

            case "SHAPE2D:TEST:ENTER":

                if (shape2DTrialManager == null)
                {
                    Debug.LogWarning(
                        "Shape2DTrialManager unavailable."
                    );

                    return;
                }


                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }


                shape2DTrialManager
                    .EnterTestMode();


                Debug.Log(
                    "Shape2D Test Mode entered."
                );

                return;


            // -------------------------------------------------
            // SQUARE
            // -------------------------------------------------

            case "SHAPE2D:TEST:SQUARE":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .TestSquare();


                Debug.Log(
                    "Shape2D test shape: Square"
                );

                return;


            // -------------------------------------------------
            // CIRCLE
            // -------------------------------------------------

            case "SHAPE2D:TEST:CIRCLE":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .TestCircle();


                Debug.Log(
                    "Shape2D test shape: Circle"
                );

                return;


            // -------------------------------------------------
            // TRIANGLE
            // -------------------------------------------------

            case "SHAPE2D:TEST:TRIANGLE":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .TestTriangle();


                Debug.Log(
                    "Shape2D test shape: Triangle"
                );

                return;


            // -------------------------------------------------
            // HAPTICS ON
            // -------------------------------------------------

            case "SHAPE2D:TEST:HAPTICS:ON":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .EnableTestHaptics();


                Debug.Log(
                    "Shape2D test haptics ON."
                );

                return;


            // -------------------------------------------------
            // HAPTICS OFF
            // -------------------------------------------------

            case "SHAPE2D:TEST:HAPTICS:OFF":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .DisableTestHaptics();


                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }


                Debug.Log(
                    "Shape2D test haptics OFF."
                );

                return;


            // -------------------------------------------------
            // EXIT TEST MODE
            // -------------------------------------------------

            case "SHAPE2D:TEST:EXIT":

                if (shape2DTrialManager == null)
                {
                    return;
                }


                shape2DTrialManager
                    .ExitTestMode();


                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }


                Debug.Log(
                    "Shape2D Test Mode exited."
                );

                return;


            // -------------------------------------------------
            // EMERGENCY STOP
            // -------------------------------------------------

            case "SHAPE2D:EMERGENCY":

                if (shape2DLogger != null)
                    shape2DLogger.InterruptActiveTrial("Emergency stop");

                if (shape2DTrialManager != null)
                {
                    shape2DTrialManager
                        .EmergencyStop();
                }


                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }


                Debug.Log(
                    "Shape2D EMERGENCY STOP."
                );

                return;
        }


        // Keep unknown Shape2D commands separate from Haptic3D.
        if (upperCommand.StartsWith("SHAPE2D:"))
        {
            Debug.LogWarning("Unknown Shape2D command: " + command);
            return;
        }

        // =====================================================
        // ORIGINAL HAPTIC3D TEST MODE (unchanged)
        // =====================================================

        switch (upperCommand)
        {
            case "TEST:ENTER":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .EnterExperimenterTestMode();

                return;


            case "TEST:FLAT":

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .TestFlat();

                return;


            case "TEST:RIDGES":

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .TestRidges();

                return;


            case "TEST:BUMPS":

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .TestBumps();

                return;


            case "TEST:HAPTICS:ON":

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .EnableTestHaptics();

                return;


            case "TEST:HAPTICS:OFF":

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .DisableTestHaptics();

                return;


            case "TEST:EXIT":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                if (
                    experimentController == null ||
                    experimentController.trialManager == null
                )
                {
                    return;
                }

                experimentController
                    .trialManager
                    .ExitExperimenterTestMode();

                return;
        }


        // =====================================================
        // ORIGINAL HAPTIC3D EXPERIMENT
        // =====================================================

        switch (upperCommand)
        {
            case "CALIBRATE":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                if (workspaceCalibration == null)
                {
                    break;
                }

                workspaceCalibration
                    .CalibrateWorkspace();

                break;


            case "PREPARE":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                experimentController
                    .PrepareNextTrial();

                break;


            case "START":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                experimentController
                    .StartPreparedTrial();

                break;


            case "END":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                experimentController
                    .EndCurrentTrial();

                break;


            case "REPEAT":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                experimentController
                    .RepeatCurrentTrial();

                break;


            case "EMERGENCY":

                if (simulatedFingertipController != null)
                {
                    simulatedFingertipController
                        .StopRemoteMovement();
                }

                if (esp32Serial != null)
                {
                    esp32Serial.MotorOff();
                }

                experimentController
                    .EmergencyStop();

                break;


            default:

                Debug.LogWarning(
                    "Unknown experimenter command: " +
                    command
                );

                break;
        }
    }


    // =========================================================
    // STOP SERVER
    // =========================================================

    private void StopServer()
    {
        if (simulatedFingertipController != null)
        {
            simulatedFingertipController
                .StopRemoteMovement();
        }


        if (shape2DTrialManager != null)
        {
            shape2DTrialManager
                .EmergencyStop();
        }


        if (esp32Serial != null)
        {
            esp32Serial.MotorOff();
        }


#if WINDOWS_UWP && !UNITY_EDITOR

        if (uwpListener != null)
        {
            uwpListener.ConnectionReceived -=
                OnUWPConnectionReceived;

            uwpListener.Dispose();

            uwpListener = null;
        }

#else

        serverRunning = false;


        if (listener != null)
        {
            listener.Stop();

            listener = null;
        }


        if (
            serverThread != null &&
            serverThread.IsAlive
        )
        {
            serverThread.Join(500);
        }

#endif
    }


    // =========================================================
    // SHUTDOWN
    // =========================================================

    void OnApplicationQuit()
    {
        StopServer();
    }


    void OnDestroy()
    {
        StopServer();
    }
}
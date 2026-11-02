using UnityEngine;
using System;
using System.IO;
using System.Text;
using System.Globalization;

// Shape2D-only logging. No changes to Haptic3D's TrialLogger.
// Designed for Shape2DTrialManager (12 trials, T0-T3) and ExperimenterTCPServer.
public class Shape2DLogger : MonoBehaviour
{
    public static Shape2DLogger Instance { get; private set; }

    [Header("Shape2D Logging")]
    public bool enableLogging = true;

    [Tooltip("Use a coded study ID only. Do not enter names or other identifiers.")]
    public string participantID = "";

    [Tooltip("Assign the Shape2D trial manager to save all 12 randomized stimuli at session creation.")]
    public Shape2DTrialManager trialManager;

    private string sessionID;
    private string sessionDirectory;
    private string filePath;
    private string sequencePath;

    private float trialStartTime;
    private float trialElapsed;
    private bool timerRunning;
    private bool trialEnded;
    private int activeTrial;
    private string activeShape;
    private int lastRespondedTrial;

    private const string EventsHeader =
        "Session ID,Participant ID,Trial Number,Condition,Shape," +
        "Visual During Active,Haptics During Active,Event,Response,Correct," +
        "Elapsed Time (s),Timestamp (UTC)\n";

    private const string SequenceHeader =
        "Session ID,Participant ID,Trial Number,Condition,Shape," +
        "Visual During Active,Haptics During Active\n";

    private void Awake()
    {
        if (Instance != null && Instance != this)
        {
            Destroy(this);
            return;
        }
        Instance = this;
        if (trialManager == null)
            trialManager = FindObjectOfType<Shape2DTrialManager>();
    }

    // Keep the original void signature for compatibility with existing TCP code.
    public void SetParticipantID(string id)
    {
        if (timerRunning)
        {
            Debug.LogWarning("Shape2D logger: cannot change participant during a trial.");
            return;
        }

        string cleaned = (id ?? "").Trim();
        // Restrict study IDs to safe, filename-independent codes.
        if (cleaned.Length == 0 || cleaned.Length > 64)
        {
            Debug.LogWarning("Shape2D logger: participant ID must be 1-64 characters.");
            return;
        }
        foreach (char c in cleaned)
        {
            if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                  (c >= '0' && c <= '9') || c == '_' || c == '-'))
            {
                Debug.LogWarning("Shape2D logger: IDs may use letters, numbers, hyphens and underscores only.");
                return;
            }
        }

        if (!string.IsNullOrEmpty(filePath) && participantID != cleaned)
        {
            Debug.LogWarning("Shape2D logger: restart the Unity application for another participant.");
            return;
        }

        participantID = cleaned;
    }

    public bool TryInitializeSession()
    {
        if (!enableLogging)
        {
            Debug.LogError("Shape2D logger: logging is disabled.");
            return false;
        }
        if (!string.IsNullOrEmpty(filePath)) return true;
        if (string.IsNullOrEmpty(participantID))
        {
            Debug.LogError("Shape2D logger: set a coded participant ID first.");
            return false;
        }
        if (trialManager == null)
            trialManager = FindObjectOfType<Shape2DTrialManager>();
        if (trialManager == null)
        {
            Debug.LogError("Shape2D logger: assign Shape2DTrialManager to capture the randomized sequence.");
            return false;
        }

        try
        {
            string root = Path.Combine(Application.persistentDataPath, "Shape2D Test Data");
            Directory.CreateDirectory(root);
            string newSessionID = "Shape2D_" + DateTime.UtcNow.ToString("yyyyMMdd_HHmmss_fff") +
                                  "_" + Guid.NewGuid().ToString("N").Substring(0, 8);
            string newDirectory = Path.Combine(root, newSessionID);
            Directory.CreateDirectory(newDirectory);
            string newResultsPath = Path.Combine(newDirectory, "Shape2DResults.csv");
            string newSequencePath = Path.Combine(newDirectory, "Shape2DSequence.csv");

            // Build the complete per-participant randomized plan BEFORE logging begins.
            // Each T2/T3 block draws independently from the same shape pool.
            StringBuilder sequence = new StringBuilder(SequenceHeader);
            for (int number = 1; number <= Shape2DTrialManager.TotalTrials; number++)
            {
                string condition = ConditionFor(number);
                string shape = trialManager.GetShapeForTrial(number).ToString();
                sequence.Append(Csv(newSessionID)).Append(',')
                    .Append(Csv(participantID)).Append(',')
                    .Append(number.ToString(CultureInfo.InvariantCulture)).Append(',')
                    .Append(Csv(condition)).Append(',')
                    .Append(Csv(shape)).Append(',')
                    .Append(VisualFlag(number)).Append(',')
                    .Append(HapticFlag(number)).Append('\n');
            }

            File.WriteAllText(newResultsPath, EventsHeader, Encoding.UTF8);
            File.WriteAllText(newSequencePath, sequence.ToString(), Encoding.UTF8);

            // Commit only after both files were written successfully.
            sessionID = newSessionID;
            sessionDirectory = newDirectory;
            filePath = newResultsPath;
            sequencePath = newSequencePath;
            Debug.Log("Shape2D logger initialized: " + sessionDirectory);
            return true;
        }
        catch (Exception ex)
        {
            Debug.LogError("Shape2D logger failed to create CSV files: " + ex.Message);
            return false;
        }
    }

    private static string ConditionFor(int number)
    {
        if (number < 1 || number > Shape2DTrialManager.TotalTrials) return "None";
        return "T" + ((number - 1) / 3).ToString(CultureInfo.InvariantCulture);
    }

    // These are the condition settings DURING an active trial, not live motor measurements.
    private static string VisualFlag(int number) { return number <= 3 ? "1" : "0"; }
    private static string HapticFlag(int number) { return number <= 3 ? "0" : "1"; }

    private static string Csv(string input)
    {
        string value = input ?? "";
        // Prevent spreadsheet software from evaluating participant text as a formula.
        if (value.Length > 0 && (value[0] == '=' || value[0] == '+' ||
                                 value[0] == '-' || value[0] == '@'))
            value = "'" + value;
        return "\"" + value.Replace("\"", "\"\"") + "\"";
    }

    private bool Append(int number, string shape, string evt, string response,
                        string correct, float elapsedSeconds)
    {
        if (!TryInitializeSession()) return false;
        try
        {
            string row = Csv(sessionID) + "," + Csv(participantID) + "," +
                         number.ToString(CultureInfo.InvariantCulture) + "," +
                         Csv(ConditionFor(number)) + "," + Csv(shape) + "," +
                         VisualFlag(number) + "," + HapticFlag(number) + "," +
                         Csv(evt) + "," + Csv(response) + "," + Csv(correct) + "," +
                         Mathf.Max(0f, elapsedSeconds).ToString("F3", CultureInfo.InvariantCulture) + "," +
                         Csv(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture)) + "\n";
            File.AppendAllText(filePath, row, Encoding.UTF8);
            return true;
        }
        catch (Exception ex)
        {
            Debug.LogError("Shape2D logger CSV write failed: " + ex.Message);
            return false;
        }
    }

    public bool LogShape2DEvent(int number, string shape, string evt)
    {
        return Append(number, shape, evt, "", "", 0f);
    }

    // Return false when a trial cannot be logged, so the TCP server can avoid starting it.
    public bool StartShape2DTrial(int number, string shape)
    {
        if (number < 1 || number > Shape2DTrialManager.TotalTrials || timerRunning)
        {
            Debug.LogWarning("Shape2D logger: invalid trial START.");
            return false;
        }
        if (!Append(number, shape, "Started", "", "", 0f)) return false;

        activeTrial = number;
        activeShape = shape;
        trialElapsed = 0f;
        trialEnded = false;
        timerRunning = true;
        trialStartTime = Time.realtimeSinceStartup;
        return true;
    }

    public bool EndShape2DTrial(int number, string shape)
    {
        if (!timerRunning || number != activeTrial)
        {
            Debug.LogWarning("Shape2D logger: END received without a matching START.");
            return false;
        }
        trialElapsed = Mathf.Max(0f, Time.realtimeSinceStartup - trialStartTime);
        timerRunning = false;
        trialEnded = true;
        return Append(number, shape, "Ended", "", "", trialElapsed);
    }

    // Persist the response before the trial manager marks it as recorded.
    public bool RecordShape2DResponse(int number, string shape, string response)
    {
        if (timerRunning || !trialEnded || number != activeTrial || lastRespondedTrial == number)
        {
            Debug.LogWarning("Shape2D logger: response must follow a completed, unanswered trial.");
            return false;
        }
        string answer = (response ?? "").Trim();
        if (answer.Length == 0 || answer.Length > 100) return false;
        if (answer.IndexOf('\n') >= 0 || answer.IndexOf('\r') >= 0 || answer.IndexOf('|') >= 0)
            return false;

        // TCP server normalizes 'Cylinder' to 'CylinderSilhouette'.
        string correct = string.Equals(shape, answer, StringComparison.OrdinalIgnoreCase) ? "1" : "0";
        if (!Append(number, shape, "Response", answer, correct, trialElapsed)) return false;

        lastRespondedTrial = number;
        trialEnded = false;
        return true;
    }

    public bool InterruptActiveTrial(string reason)
    {
        if (!timerRunning) return true;
        trialElapsed = Mathf.Max(0f, Time.realtimeSinceStartup - trialStartTime);
        timerRunning = false;
        trialEnded = false;
        return Append(activeTrial, activeShape, "Interrupted: " + reason, "", "", trialElapsed);
    }

    public string GetLogFilePath() { return filePath; }
    public string GetSequenceFilePath() { return sequencePath; }
    public string GetSessionDirectory() { return sessionDirectory; }

    private void OnDisable()
    {
        InterruptActiveTrial("Logger disabled");
    }

    private void OnDestroy()
    {
        if (Instance == this) Instance = null;
    }
}

using UnityEngine;
using System;

// Shape2D laptop-logging coordinator (NO file I/O on HoloLens).
// The Python experimenter GUI owns Shape2DResults.csv and Shape2DSequence.csv.
// Keep the public API used by ExperimenterTCPServer.cs.
public class Shape2DLogger : MonoBehaviour
{
    public static Shape2DLogger Instance { get; private set; }

    [Header("Shape2D Laptop Logging")]
    [Tooltip("Keep enabled. Saving is performed by the connected Python GUI on the laptop.")]
    public bool enableLogging = true;

    [Tooltip("Coded participant ID only; set by the Python GUI.")]
    public string participantID = "";

    public Shape2DTrialManager trialManager;

    private bool laptopArmed;
    private bool timerRunning;
    private bool trialEnded;
    private int activeTrial;
    private int lastRespondedTrial;
    private float trialStartTime;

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

    private static bool ValidParticipantId(string id)
    {
        if (string.IsNullOrEmpty(id) || id.Length > 64) return false;
        foreach (char c in id)
        {
            if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                  (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
        }
        return true;
    }

    // Existing void method signature is intentionally unchanged.
    public void SetParticipantID(string id)
    {
        string cleaned = (id ?? "").Trim();
        if (!ValidParticipantId(cleaned))
        {
            Debug.LogWarning("Shape2D: invalid coded participant ID.");
            return;
        }
        if (timerRunning || (laptopArmed && participantID != cleaned))
        {
            Debug.LogWarning("Shape2D: participant cannot change within a session.");
            return;
        }
        participantID = cleaned;
    }

    // Called only AFTER the Python GUI has created and fsynced both laptop CSVs.
    // The full trial sequence has already been downloaded and validated by Python.
    public bool ArmLaptopLogging(string id)
    {
        if (!enableLogging || trialManager == null ||
            !ValidParticipantId(id) || participantID != id || timerRunning)
        {
            Debug.LogError("Shape2D laptop logging arm rejected.");
            return false;
        }
        // Repeated ARM with the same coded participant is idempotent across trials.
        if (laptopArmed) return true;
        if (trialManager.currentTrialNumber != 0)
        {
            Debug.LogError("Cannot arm laptop logging midway through a study session.");
            return false;
        }
        laptopArmed = true;
        Debug.Log("Shape2D laptop logging armed. Unity will not create local Shape2D CSV files.");
        return true;
    }

    public bool TryInitializeSession()
    {
        bool ok = enableLogging && laptopArmed &&
                  ValidParticipantId(participantID) && trialManager != null;
        if (!ok)
            Debug.LogError("Shape2D: laptop logging not armed; PREPARE/START blocked.");
        return ok;
    }

    public bool LogShape2DEvent(int number, string shape, string evt)
    {
        return TryInitializeSession() && number >= 1 &&
               number <= Shape2DTrialManager.TotalTrials;
    }

    public bool StartShape2DTrial(int number, string shape)
    {
        if (!TryInitializeSession() || timerRunning || trialEnded ||
            number < 1 || number > Shape2DTrialManager.TotalTrials)
            return false;

        activeTrial = number;
        trialStartTime = Time.realtimeSinceStartup;
        timerRunning = true;
        return true;
    }

    public bool EndShape2DTrial(int number, string shape)
    {
        if (!TryInitializeSession() || !timerRunning || number != activeTrial)
            return false;
        timerRunning = false;
        trialEnded = true;
        return true;
    }

    public bool RecordShape2DResponse(int number, string shape, string response)
    {
        if (!TryInitializeSession() || timerRunning || !trialEnded ||
            number != activeTrial || lastRespondedTrial == number ||
            string.IsNullOrWhiteSpace(response) || response.Length > 100 ||
            response.IndexOf('|') >= 0 || response.IndexOf('\r') >= 0 ||
            response.IndexOf('\n') >= 0)
            return false;

        lastRespondedTrial = number;
        trialEnded = false;
        return true;
    }

    public bool InterruptActiveTrial(string reason)
    {
        timerRunning = false;
        trialEnded = false;
        return true;
    }

    // No Shape2D files exist on the HoloLens with this version.
    public string GetLogFilePath() { return "Laptop Python GUI only"; }
    public string GetSequenceFilePath() { return "Laptop Python GUI only"; }
    public string GetSessionDirectory() { return "Laptop Python GUI only"; }

    private void OnDisable() { InterruptActiveTrial("Logger disabled"); }
    private void OnDestroy()
    {
        if (Instance == this) Instance = null;
    }
}

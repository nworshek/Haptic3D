// Place this file inside Assets/Editor/Shape2DCurrentHapticShapesBuilder.cs
// Unity Editor utility. Does not run in HoloLens builds.
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;
using System.Collections.Generic;

public static class Shape2DCurrentHapticShapesBuilder
{
    private const string AssetFolder = "Assets/Shape2DGenerated";

    [MenuItem("Tools/Shape2D/Build CurrentHapticShapes")]
    public static void Build()
    {
        Transform container = Selection.activeTransform;
        if (container == null || container.name != "CurrentHapticShapes")
        {
            EditorUtility.DisplayDialog("Shape2D setup", "Select the CurrentHapticShapes GameObject in the Hierarchy before running this command.", "OK");
            return;
        }

        Shape2DTrialManager manager = Object.FindObjectOfType<Shape2DTrialManager>();
        if (manager == null || manager.shapeDetector == null)
        {
            EditorUtility.DisplayDialog("Shape2D setup", "A Shape2DTrialManager with its Shape Detector reference assigned must be present and active in the scene.", "OK");
            return;
        }

        if (container.childCount > 0 && !EditorUtility.DisplayDialog(
                "Build Shape2D visuals", "Existing children will be preserved. Children named Shape_* may have their generated mesh and renderer updated. Continue?", "Continue", "Cancel"))
            return;

        Shape2DDetector detector = manager.shapeDetector;
        if (!AssetDatabase.IsValidFolder(AssetFolder))
            AssetDatabase.CreateFolder("Assets", "Shape2DGenerated");

        Material material = LoadOrCreateMaterial();

        Undo.RecordObject(container, "Align CurrentHapticShapes");
        container.position = detector.transform.position;
        container.rotation = detector.transform.rotation;
        // The generated mesh coordinates are in meters. Keep this parent at unit scale.
        container.localScale = Vector3.one;

        Shape2DDetector.ShapeType[] types = {
            Shape2DDetector.ShapeType.Square,
            Shape2DDetector.ShapeType.Circle,
            Shape2DDetector.ShapeType.Triangle,
            Shape2DDetector.ShapeType.Diamond,
            Shape2DDetector.ShapeType.Pentagon,
            Shape2DDetector.ShapeType.Hexagon,
            Shape2DDetector.ShapeType.Trapezoid,
            Shape2DDetector.ShapeType.Star,
            Shape2DDetector.ShapeType.CylinderSilhouette
        };

        Dictionary<Shape2DDetector.ShapeType, GameObject> objects = new Dictionary<Shape2DDetector.ShapeType, GameObject>();
        foreach (Shape2DDetector.ShapeType type in types)
        {
            string goName = "Shape_" + type;
            Transform existing = container.Find(goName);
            GameObject go;
            if (existing != null) go = existing.gameObject;
            else
            {
                go = new GameObject(goName);
                Undo.RegisterCreatedObjectUndo(go, "Create Shape2D visual");
                go.transform.SetParent(container, false);
            }

            Undo.RecordObject(go.transform, "Align Shape2D visual");
            go.transform.localPosition = Vector3.zero;
            go.transform.localRotation = Quaternion.identity;
            go.transform.localScale = Vector3.one;

            MeshFilter filter = go.GetComponent<MeshFilter>();
            if (filter == null) filter = Undo.AddComponent<MeshFilter>(go);
            MeshRenderer renderer = go.GetComponent<MeshRenderer>();
            if (renderer == null) renderer = Undo.AddComponent<MeshRenderer>(go);
            Mesh mesh = BuildMesh(detector, type);
            string meshPath = AssetFolder + "/" + goName + ".asset";
            Mesh oldMesh = AssetDatabase.LoadAssetAtPath<Mesh>(meshPath);
            if (oldMesh == null)
            {
                AssetDatabase.CreateAsset(mesh, meshPath);
                oldMesh = mesh;
            }
            else
            {
                EditorUtility.CopySerialized(mesh, oldMesh);
                Object.DestroyImmediate(mesh);
                EditorUtility.SetDirty(oldMesh);
            }
            Undo.RecordObject(filter, "Set Shape2D mesh");
            filter.sharedMesh = oldMesh;
            Undo.RecordObject(renderer, "Set Shape2D material");
            renderer.sharedMaterial = material;
            renderer.enabled = false; // The manager enables familiar shapes only for T0 or test mode.
            objects[type] = go;
            EditorUtility.SetDirty(filter);
            EditorUtility.SetDirty(renderer);
        }

        Undo.RecordObject(manager, "Assign Shape2D visuals");
        manager.squareRender = objects[Shape2DDetector.ShapeType.Square];
        manager.circleRender = objects[Shape2DDetector.ShapeType.Circle];
        manager.triangleRender = objects[Shape2DDetector.ShapeType.Triangle];
        EditorUtility.SetDirty(manager);
        AssetDatabase.SaveAssets();
        EditorSceneManager.MarkSceneDirty(container.gameObject.scene);
        Selection.activeGameObject = container.gameObject;
        Debug.Log("Shape2D: Created/updated nine visual meshes under CurrentHapticShapes and assigned square/circle/triangle to the trial manager. Save the scene (Ctrl+S). The other six meshes remain hidden; their detection is mathematical.");
        EditorUtility.DisplayDialog("Shape2D setup complete", "Nine Shape_* visual objects are present under CurrentHapticShapes. Square/Circle/Triangle are assigned to the trial manager. All renderers are initially disabled; the trial manager will show only the correct visible T0 shape. Save the scene.", "OK");
    }

    private static Material LoadOrCreateMaterial()
    {
        string path = AssetFolder + "/Shape2D_Visible.mat";
        Material old = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (old != null) return old;
        Shader shader = Shader.Find("Unlit/Color");
        if (shader == null) shader = Shader.Find("Universal Render Pipeline/Unlit");
        if (shader == null) shader = Shader.Find("Standard");
        if (shader == null) throw new System.InvalidOperationException("No supported shader found. Create an unlit material manually.");
        Material mat = new Material(shader);
        mat.color = new Color(0.05f, 0.72f, 0.84f, 1f);
        AssetDatabase.CreateAsset(mat, path);
        return mat;
    }

    private static Mesh BuildMesh(Shape2DDetector d, Shape2DDetector.ShapeType type)
    {
        List<Vector2> v = Boundary(d, type);
        if (v.Count < 3) throw new System.InvalidOperationException("Shape requires >=3 vertices.");

        // Ensure CCW triangle winding (the visible front faces the detector's local +Z).
        float twiceArea = 0f;
        for (int i = 0; i < v.Count; ++i)
        {
            Vector2 a = v[i];
            Vector2 b = v[(i + 1) % v.Count];
            twiceArea += a.x * b.y - b.x * a.y;
        }
        if (twiceArea < 0f) v.Reverse();

        Vector3[] vertices = new Vector3[v.Count + 1];
        Vector2[] uv = new Vector2[vertices.Length];
        vertices[0] = new Vector3(0f, 0f, 0f);
        uv[0] = new Vector2(.5f, .5f);
        for (int i = 0; i < v.Count; i++)
        {
            vertices[i + 1] = new Vector3(v[i].x, v[i].y, 0f);
            uv[i + 1] = new Vector2(v[i].x + 0.5f, v[i].y + 0.5f);
        }
        int[] triangles = new int[v.Count * 3];
        for (int i = 0; i < v.Count; i++)
        {
            triangles[i * 3] = 0;
            triangles[i * 3 + 1] = i + 1;
            triangles[i * 3 + 2] = (i + 1) % v.Count + 1;
        }
        Mesh mesh = new Mesh();
        mesh.name = "Shape2D_" + type;
        mesh.vertices = vertices;
        mesh.uv = uv;
        mesh.triangles = triangles;
        mesh.RecalculateNormals();
        mesh.RecalculateBounds();
        return mesh;
    }

    private static List<Vector2> Boundary(Shape2DDetector d, Shape2DDetector.ShapeType shape)
    {
        List<Vector2> v = new List<Vector2>();
        float x = Mathf.Max(.001f, d.additionalShapeWidth) * .5f;
        float y = Mathf.Max(.001f, d.additionalShapeHeight) * .5f;
        if (shape == Shape2DDetector.ShapeType.Square)
        {
            x = Mathf.Max(.001f, d.squareWidth) * .5f;
            y = Mathf.Max(.001f, d.squareHeight) * .5f;
            v.Add(new Vector2(-x, -y)); v.Add(new Vector2(x, -y));
            v.Add(new Vector2(x, y)); v.Add(new Vector2(-x, y));
        }
        else if (shape == Shape2DDetector.ShapeType.Circle)
        {
            for (int i = 0; i < 64; ++i)
            {
                float a = 2f * Mathf.PI * i / 64f;
                v.Add(new Vector2(Mathf.Cos(a) * d.circleRadius, Mathf.Sin(a) * d.circleRadius));
            }
        }
        else if (shape == Shape2DDetector.ShapeType.Triangle)
        {
            x = Mathf.Max(.001f, d.triangleWidth) * .5f;
            y = Mathf.Max(.001f, d.triangleHeight) * .5f;
            v.Add(new Vector2(0f, y)); v.Add(new Vector2(-x, -y)); v.Add(new Vector2(x, -y));
        }
        else if (shape == Shape2DDetector.ShapeType.Diamond)
        {
            v.Add(new Vector2(0f, y)); v.Add(new Vector2(x, 0f));
            v.Add(new Vector2(0f, -y)); v.Add(new Vector2(-x, 0f));
        }
        else if (shape == Shape2DDetector.ShapeType.Pentagon || shape == Shape2DDetector.ShapeType.Hexagon)
        {
            int n = shape == Shape2DDetector.ShapeType.Pentagon ? 5 : 6;
            for (int i = 0; i < n; ++i)
            {
                float a = Mathf.PI * .5f + 2f * Mathf.PI * i / n;
                v.Add(new Vector2(Mathf.Cos(a) * x, Mathf.Sin(a) * y));
            }
        }
        else if (shape == Shape2DDetector.ShapeType.Trapezoid)
        {
            float topX = x * Mathf.Clamp(d.trapezoidTopWidthFraction, .2f, .9f);
            v.Add(new Vector2(-topX, y)); v.Add(new Vector2(topX, y));
            v.Add(new Vector2(x, -y)); v.Add(new Vector2(-x, -y));
        }
        else if (shape == Shape2DDetector.ShapeType.Star)
        {
            float inner = Mathf.Clamp(d.starInnerRadiusFraction, .2f, .85f);
            for (int i = 0; i < 10; ++i)
            {
                float a = Mathf.PI * .5f + Mathf.PI * i / 5f;
                float radius = i % 2 == 0 ? 1f : inner;
                v.Add(new Vector2(Mathf.Cos(a) * x * radius, Mathf.Sin(a) * y * radius));
            }
        }
        else if (shape == Shape2DDetector.ShapeType.CylinderSilhouette)
        {
            float cap = Mathf.Min(y, Mathf.Max(.001f, d.additionalShapeHeight * d.cylinderCapHeightFraction));
            float cy = y - cap;
            for (int i = 0; i <= 24; i++)
            {
                float a = Mathf.PI * i / 24f;
                v.Add(new Vector2(Mathf.Cos(a) * x, cy + Mathf.Sin(a) * cap));
            }
            for (int i = 0; i <= 24; i++)
            {
                float a = Mathf.PI + Mathf.PI * i / 24f;
                v.Add(new Vector2(Mathf.Cos(a) * x, -cy + Mathf.Sin(a) * cap));
            }
        }
        return v;
    }
}

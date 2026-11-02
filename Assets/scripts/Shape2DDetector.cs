using UnityEngine;

// Detects whether a tracked fingertip is inside the FILLED area of a 2D shape.
// This is Shape2D-only. No Haptic3D scripts or objects are modified.
[DefaultExecutionOrder(200)]
public class Shape2DDetector : MonoBehaviour
{
    // Existing enum values must keep their positions for Unity-serialized scenes.
    public enum ShapeType
    {
        Square = 0,
        Circle = 1,
        Triangle = 2,
        Diamond = 3,
        Pentagon = 4,
        Hexagon = 5,
        Trapezoid = 6,
        Star = 7,
        CylinderSilhouette = 8
    }

    [Header("References")]
    [Tooltip("Tracked fingertip proxy from the HoloLens hand-tracking system.")]
    public Transform fingertip;

    [Header("Active Shape")]
    public ShapeType activeShape = ShapeType.Square;

    [Header("Familiar Shapes (meters)")]
    public float squareWidth = 0.15f;
    public float squareHeight = 0.15f;
    public float circleRadius = 0.075f;
    public float triangleWidth = 0.15f;
    public float triangleHeight = 0.15f;

    [Header("Additional 2D Shapes (meters)")]
    [Tooltip("Overall width of additional shapes.")]
    public float additionalShapeWidth = 0.15f;
    [Tooltip("Overall height of additional shapes.")]
    public float additionalShapeHeight = 0.15f;
    [Range(0.2f, 0.9f)]
    [Tooltip("Top edge width of trapezoid as a fraction of its bottom edge width.")]
    public float trapezoidTopWidthFraction = 0.55f;
    [Range(0.2f, 0.85f)]
    [Tooltip("Star inner point radius relative to outer point radius.")]
    public float starInnerRadiusFraction = 0.45f;
    [Range(0.05f, 0.49f)]
    [Tooltip("Height of each rounded cylinder end as a fraction of overall height. This is a flat 2D silhouette.")]
    public float cylinderCapHeightFraction = 0.22f;

    [Header("Detection")]
    [Tooltip("Maximum fingertip distance from interaction plane when entering.")]
    public float planeDepthTolerance = 0.02f;
    [Tooltip("Maximum fingertip distance from interaction plane while already touching.")]
    public float planeExitTolerance = 0.03f;
    [Tooltip("Outward edge margin (meters) only while already touching.")]
    public float shapeExitMargin = 0.005f;

    [Header("Debug / Runtime Status")]
    public bool showDebugShape = true;
    public bool touchingBoundary = false;
    public float fingertipDepthFromPlane = 0f;

    private ShapeType lastEvaluatedShape = ShapeType.Square;

    private void OnEnable()
    {
        touchingBoundary = false;
        lastEvaluatedShape = activeShape;
    }

    // Use this from the trial manager to avoid carrying a stale contact
    // state across shape switches.
    public void SetActiveShape(ShapeType shape)
    {
        activeShape = shape;
        touchingBoundary = false;
        lastEvaluatedShape = shape;
    }

    private void LateUpdate()
    {
        if (lastEvaluatedShape != activeShape)
        {
            touchingBoundary = false;
            lastEvaluatedShape = activeShape;
        }

        if (fingertip == null)
        {
            touchingBoundary = false;
            fingertipDepthFromPlane = 0f;
            return;
        }

        Vector3 localPoint = transform.InverseTransformPoint(fingertip.position);
        fingertipDepthFromPlane = Mathf.Abs(localPoint.z);

        float depthLimit = touchingBoundary
            ? Mathf.Max(Mathf.Max(0f, planeDepthTolerance), planeExitTolerance)
            : Mathf.Max(0f, planeDepthTolerance);

        if (fingertipDepthFromPlane > depthLimit)
        {
            touchingBoundary = false;
            return;
        }

        float margin = touchingBoundary ? Mathf.Max(0f, shapeExitMargin) : 0f;
        touchingBoundary = Contains(new Vector2(localPoint.x, localPoint.y), activeShape, margin);
    }

    private bool Contains(Vector2 point, ShapeType shape, float margin)
    {
        switch (shape)
        {
            case ShapeType.Square:
                return Mathf.Abs(point.x) <= Mathf.Max(0f, squareWidth) * 0.5f + margin &&
                       Mathf.Abs(point.y) <= Mathf.Max(0f, squareHeight) * 0.5f + margin;

            case ShapeType.Circle:
                return point.magnitude <= Mathf.Max(0f, circleRadius) + margin;

            case ShapeType.CylinderSilhouette:
                return InsideCylinderSilhouette(point, margin);

            default:
                Vector2[] polygon = GetPolygon(shape);
                if (polygon == null || polygon.Length < 3) return false;
                if (PointInPolygon(point, polygon)) return true;

                // Margin only extends the shape when the fingertip was
                // already inside on the previous frame (hysteresis).
                if (margin <= 0f) return false;
                for (int i = 0; i < polygon.Length; i++)
                {
                    if (DistanceToSegment(point, polygon[i], polygon[(i + 1) % polygon.Length]) <= margin)
                        return true;
                }
                return false;
        }
    }

    // Flat, filled vertical capsule-like silhouette used as the experimental
    // 'cylinder' stimulus. No 3D collider, depth, or 3D geometry is involved.
    private bool InsideCylinderSilhouette(Vector2 point, float margin)
    {
        float halfW = Mathf.Max(0.001f, additionalShapeWidth) * 0.5f;
        float halfH = Mathf.Max(0.001f, additionalShapeHeight) * 0.5f;
        float capY = Mathf.Max(0.001f, additionalShapeHeight * cylinderCapHeightFraction);
        capY = Mathf.Min(capY, halfH);
        float centerY = halfH - capY;

        // Central body; rounded ends above and below it.
        if (Mathf.Abs(point.y) <= centerY && Mathf.Abs(point.x) <= halfW + margin)
            return true;

        float dy = Mathf.Abs(point.y) - centerY;
        if (dy < 0f) dy = 0f;
        float rx = halfW + margin;
        float ry = capY + margin;
        return (point.x * point.x) / (rx * rx) + (dy * dy) / (ry * ry) <= 1f;
    }

    private Vector2[] GetPolygon(ShapeType shape)
    {
        float w = Mathf.Max(0.001f, additionalShapeWidth);
        float h = Mathf.Max(0.001f, additionalShapeHeight);
        float x = w * 0.5f;
        float y = h * 0.5f;

        switch (shape)
        {
            case ShapeType.Triangle:
                x = Mathf.Max(0.001f, triangleWidth) * 0.5f;
                y = Mathf.Max(0.001f, triangleHeight) * 0.5f;
                return new [] { new Vector2(0f, y), new Vector2(-x, -y), new Vector2(x, -y) };

            case ShapeType.Diamond:
                return new [] { new Vector2(0f, y), new Vector2(x, 0f),
                               new Vector2(0f, -y), new Vector2(-x, 0f) };

            case ShapeType.Pentagon:
                return RegularPolygon(5, x, y);

            case ShapeType.Hexagon:
                return RegularPolygon(6, x, y);

            case ShapeType.Trapezoid:
                float tx = x * Mathf.Clamp(trapezoidTopWidthFraction, 0.2f, 0.9f);
                return new [] { new Vector2(-tx, y), new Vector2(tx, y),
                               new Vector2(x, -y), new Vector2(-x, -y) };

            case ShapeType.Star:
                Vector2[] star = new Vector2[10];
                float inner = Mathf.Clamp(starInnerRadiusFraction, 0.2f, 0.85f);
                for (int i = 0; i < 10; i++)
                {
                    float a = Mathf.PI * 0.5f + i * Mathf.PI / 5f;
                    float radius = i % 2 == 0 ? 1f : inner;
                    star[i] = new Vector2(Mathf.Cos(a) * x * radius, Mathf.Sin(a) * y * radius);
                }
                return star;
        }
        return null;
    }

    private static Vector2[] RegularPolygon(int sides, float rx, float ry)
    {
        Vector2[] vertices = new Vector2[sides];
        for (int i = 0; i < sides; i++)
        {
            float angle = Mathf.PI * 0.5f + i * 2f * Mathf.PI / sides;
            vertices[i] = new Vector2(Mathf.Cos(angle) * rx, Mathf.Sin(angle) * ry);
        }
        return vertices;
    }

    // Ray-casting handles both convex polygons and the concave star.
    private static bool PointInPolygon(Vector2 point, Vector2[] vertices)
    {
        bool inside = false;
        for (int i = 0, j = vertices.Length - 1; i < vertices.Length; j = i++)
        {
            Vector2 a = vertices[i];
            Vector2 b = vertices[j];
            if (DistanceToSegment(point, a, b) <= 0.000001f) return true;
            bool crosses = (a.y > point.y) != (b.y > point.y);
            if (crosses && point.x < (b.x - a.x) * (point.y - a.y) / (b.y - a.y) + a.x)
                inside = !inside;
        }
        return inside;
    }

    private static float DistanceToSegment(Vector2 p, Vector2 a, Vector2 b)
    {
        Vector2 ab = b - a;
        float lengthSquared = ab.sqrMagnitude;
        if (lengthSquared <= 0.00000001f) return Vector2.Distance(p, a);
        float t = Mathf.Clamp01(Vector2.Dot(p - a, ab) / lengthSquared);
        return Vector2.Distance(p, a + t * ab);
    }

    private void OnDrawGizmos()
    {
        if (!showDebugShape) return;
        Gizmos.matrix = transform.localToWorldMatrix;
        switch (activeShape)
        {
            case ShapeType.Square:
                Gizmos.DrawWireCube(Vector3.zero, new Vector3(squareWidth, squareHeight, 0.001f));
                break;
            case ShapeType.Circle:
                DrawEllipse(Mathf.Max(0f, circleRadius), Mathf.Max(0f, circleRadius));
                break;
            case ShapeType.CylinderSilhouette:
                DrawCylinderSilhouette();
                break;
            default:
                Vector2[] vertices = GetPolygon(activeShape);
                if (vertices != null)
                    for (int i = 0; i < vertices.Length; i++)
                        Gizmos.DrawLine(vertices[i], vertices[(i + 1) % vertices.Length]);
                break;
        }
    }

    private static void DrawEllipse(float rx, float ry)
    {
        const int n = 64;
        for (int i = 0; i < n; i++)
        {
            float a = i * 2f * Mathf.PI / n;
            float b = (i + 1) * 2f * Mathf.PI / n;
            Gizmos.DrawLine(new Vector3(Mathf.Cos(a) * rx, Mathf.Sin(a) * ry, 0f),
                            new Vector3(Mathf.Cos(b) * rx, Mathf.Sin(b) * ry, 0f));
        }
    }

    private void DrawCylinderSilhouette()
    {
        const int segments = 40;
        float hw = Mathf.Max(0.001f, additionalShapeWidth) * 0.5f;
        float hh = Mathf.Max(0.001f, additionalShapeHeight) * 0.5f;
        float cap = Mathf.Min(hh, Mathf.Max(0.001f, additionalShapeHeight * cylinderCapHeightFraction));
        float cy = hh - cap;
        Gizmos.DrawLine(new Vector3(-hw, -cy, 0f), new Vector3(-hw, cy, 0f));
        Gizmos.DrawLine(new Vector3(hw, -cy, 0f), new Vector3(hw, cy, 0f));
        for (int i = 0; i < segments; i++)
        {
            float a = i * Mathf.PI / segments;
            float b = (i + 1) * Mathf.PI / segments;
            Gizmos.DrawLine(new Vector3(Mathf.Cos(a) * hw, cy + Mathf.Sin(a) * cap, 0f),
                            new Vector3(Mathf.Cos(b) * hw, cy + Mathf.Sin(b) * cap, 0f));
            Gizmos.DrawLine(new Vector3(Mathf.Cos(a) * hw, -cy - Mathf.Sin(a) * cap, 0f),
                            new Vector3(Mathf.Cos(b) * hw, -cy - Mathf.Sin(b) * cap, 0f));
        }
    }

    // Original public API: keep existing experimenter test-mode calls intact.
    public void SetSquare() { SetActiveShape(ShapeType.Square); }
    public void SetCircle() { SetActiveShape(ShapeType.Circle); }
    public void SetTriangle() { SetActiveShape(ShapeType.Triangle); }
    public string GetActiveShape() { return activeShape.ToString(); }

    // Legacy method name; returns contact anywhere INSIDE the filled shape.
    public bool IsTouchingBoundary() { return touchingBoundary; }

    private void OnDisable()
    {
        touchingBoundary = false;
    }
}

using System.Drawing;
using Rhino;
using Rhino.DocObjects;
using RhinoBeyondBridge;

internal static class Program
{
    private static int Main(string[] args)
    {
        string work = args.Length > 0 ? args[0] : Path.Combine(Path.GetTempPath(), "rhinobeyond-drawing-style-test");
        Directory.CreateDirectory(work);
        string manifestPath = Path.Combine(work, "linetypes.json");
        File.WriteAllText(manifestPath, """
            {
              "Hidden": [
                { "length": 3.0, "is_solid": true },
                { "length": 1.5, "is_solid": false }
              ]
            }
            """);

        CheckLayerConflictGuidanceIsNeutral(manifestPath);
        CheckLinetypeConflictAndOverwrite(manifestPath);
        Console.WriteLine("DrawingStyle offline checks passed.");
        return 0;
    }

    private static void CheckLayerConflictGuidanceIsNeutral(string manifestPath)
    {
        var doc = new RhinoDoc();
        int hiddenIdx = doc.Linetypes.Add(MakeHiddenLinetype(3.0, 1.5));
        int layerIdx = DocumentLayers.Ensure(doc, "D::Line::Hidden");
        doc.Layers[layerIdx].Color = Color.FromArgb(200, 40, 40);
        doc.Layers[layerIdx].PlotColor = Color.FromArgb(200, 40, 40);
        doc.Layers[layerIdx].PlotWeight = 0.35;
        doc.Layers[layerIdx].LinetypeIndex = hiddenIdx;

        var request = new DrawingStyleRequest
        {
            RecipeId = "standard_d",
            IncludeStandardD = true,
            LinetypeManifestPath = manifestPath,
            Layers =
            [
                new DrawingLayerSpecification
                {
                    Path = "D::Line::Hidden",
                    Role = "hidden_line",
                    Color = [120, 120, 120],
                    PlotColor = [120, 120, 120],
                    PlotWeightMm = 0.18,
                    Linetype = "Hidden",
                }
            ],
        };

        var manager = new DrawingStyleManager();
        var conflict = manager.Apply(doc, request);
        if (conflict.Status != "error")
            throw new InvalidOperationException($"Expected error on conflict, got {conflict.Status}.");
        if (!conflict.Message.StartsWith("Existing definitions differ:", StringComparison.Ordinal))
            throw new InvalidOperationException($"Unexpected conflict prefix: {conflict.Message}");
        if (!conflict.Message.Contains("No changes made.", StringComparison.Ordinal))
            throw new InvalidOperationException($"Expected 'No changes made.' in message: {conflict.Message}");
        if (conflict.Message.Contains("Use overwrite=true to replace them.", StringComparison.Ordinal))
            throw new InvalidOperationException($"Legacy unconditional overwrite prompt remained: {conflict.Message}");
        if (!conflict.Message.Contains("D::Line::Hidden", StringComparison.Ordinal))
            throw new InvalidOperationException($"Expected layer diff in conflict message: {conflict.Message}");
        if (!conflict.Message.Contains("overwrite=true", StringComparison.Ordinal))
            throw new InvalidOperationException($"Expected conditional overwrite=true option in conflict message: {conflict.Message}");
        if (doc.Layers[layerIdx].Color != Color.FromArgb(200, 40, 40) || Math.Abs(doc.Layers[layerIdx].PlotWeight - 0.35) > 1e-6)
            throw new InvalidOperationException("Conflict response mutated the existing layer.");
    }

    private static void CheckLinetypeConflictAndOverwrite(string manifestPath)
    {
        var doc = new RhinoDoc();
        doc.Linetypes.Add(MakeHiddenLinetype(6.0, 2.0));
        int layerIdx = DocumentLayers.Ensure(doc, "D::Line::Hidden");
        doc.Layers[layerIdx].Color = Color.FromArgb(120, 120, 120);
        doc.Layers[layerIdx].PlotColor = Color.FromArgb(120, 120, 120);
        doc.Layers[layerIdx].PlotWeight = 0.18;
        doc.Layers[layerIdx].LinetypeIndex = 0;

        var request = new DrawingStyleRequest
        {
            RecipeId = "standard_d",
            IncludeStandardD = true,
            LinetypeManifestPath = manifestPath,
            Layers =
            [
                new DrawingLayerSpecification
                {
                    Path = "D::Line::Hidden",
                    Role = "hidden_line",
                    Color = [120, 120, 120],
                    PlotColor = [120, 120, 120],
                    PlotWeightMm = 0.18,
                    Linetype = "Hidden",
                }
            ],
        };

        var manager = new DrawingStyleManager();
        var conflict = manager.Apply(doc, request);
        if (conflict.Status != "error" || !conflict.Message.Contains("linetype Hidden", StringComparison.Ordinal))
            throw new InvalidOperationException($"Expected linetype conflict message, got: {conflict.Message}");
        if (conflict.Message.Contains("Use overwrite=true to replace them.", StringComparison.Ordinal))
            throw new InvalidOperationException($"Legacy unconditional overwrite prompt remained: {conflict.Message}");

        request.Overwrite = true;
        var applied = manager.Apply(doc, request);
        if (applied.Status != "success")
            throw new InvalidOperationException($"Expected overwrite=true to succeed, got {applied.Status}: {applied.Message}");
        doc.Linetypes[0].GetSegment(0, out double length, out bool solid);
        if (!solid || Math.Abs(length - 3.0) > 1e-6)
            throw new InvalidOperationException("Expected linetype segments to update when overwrite=true.");
    }

    private static Linetype MakeHiddenLinetype(double dash, double gap)
    {
        var lt = new Linetype { Name = "Hidden" };
        lt.AppendSegment(dash, true);
        lt.AppendSegment(gap, false);
        return lt;
    }
}

using System.Globalization;
using Microsoft.Diagnostics.Tracing;

// Hosted diagnostic only. Never print event names, payloads, paths or PIDs.
internal static class WebViewTraceSummary
{
    private static readonly Guid Provider = new("E16EC3D2-BB0F-4E8F-BDB8-DE0BEA82DC3D");

    // The pinned Microsoft profile includes kernel Loader events. Classify
    // only exact image basenames; never publish arbitrary names or paths.
    internal static string ImageCategory(string? path)
    {
        var name = path is null ? "" : Path.GetFileName(path).ToLowerInvariant();
        return name switch
        {
            "webview2loader.dll" => "webview-loader",
            "msedgewebview2.exe" => "webview-process",
            "msedge.dll" => "edge-runtime",
            "omnix-desktop.exe" => "desktop",
            _ => "other"
        };
    }

    internal static string Category(string name)
    {
        foreach (var category in new[] { "Environment", "Controller", "Navigation", "Renderer", "GPU", "Browser" })
            if (name.Contains(category, StringComparison.OrdinalIgnoreCase)) return category.ToLowerInvariant();
        return "other";
    }

    internal static int Run(string[] args)
    {
        if (args.Length == 2 && args[1] == "--self-test")
            return ImageCategory(@"C:\private\msedge.dll") == "edge-runtime"
                && ImageCategory(@"C:\private\unknown.dll") == "other"
                && Category("CreateCoreWebView2Environment") == "environment"
                && Category("private-owner-path") == "other" ? 0 : 2;
        if (args.Length != 4 || !File.Exists(args[1]) || !File.Exists(args[2])
            || !long.TryParse(args[3], NumberStyles.None, CultureInfo.InvariantCulture, out var launched)) return 2;
        try
        {
            var owned = File.ReadLines(args[2]).Take(128).Select(line =>
                int.TryParse(line, NumberStyles.None, CultureInfo.InvariantCulture, out var pid) ? pid : 0)
                .Where(pid => pid > 0).ToHashSet();
            if (owned.Count == 0) return 2;
            var counts = new Dictionary<string, (int Count, long First, long Last)>(StringComparer.Ordinal);
            var images = new Dictionary<string, (int Count, long First, long Last)>(StringComparer.Ordinal);
            using var source = new ETWTraceEventSource(args[1]);
            source.Kernel.ImageLoad += data =>
            {
                if (!owned.Contains(data.ProcessID)) return;
                var category = ImageCategory(data.FileName);
                if (category == "other") return;
                var offset = new DateTimeOffset(data.TimeStamp.ToUniversalTime()).ToUnixTimeMilliseconds() - launched;
                if (offset < 0 || offset > 180_000) return;
                images[category] = images.TryGetValue(category, out var previous)
                    ? (previous.Count + 1, Math.Min(previous.First, offset), Math.Max(previous.Last, offset))
                    : (1, offset, offset);
            };
            source.Dynamic.All += data =>
            {
                if (data.ProviderGuid != Provider || !owned.Contains(data.ProcessID)) return;
                var offset = new DateTimeOffset(data.TimeStamp.ToUniversalTime()).ToUnixTimeMilliseconds() - launched;
                if (offset < 0 || offset > 180_000) return;
                var category = Category(data.EventName);
                counts[category] = counts.TryGetValue(category, out var previous)
                    ? (previous.Count + 1, Math.Min(previous.First, offset), Math.Max(previous.Last, offset))
                    : (1, offset, offset);
            };
            source.Process();
            foreach (var (category, value) in counts.OrderBy(pair => pair.Value.First))
                Console.WriteLine($"WebView ETW category={category} count={value.Count} first_ms={value.First} last_ms={value.Last}");
            foreach (var (category, value) in images.OrderBy(pair => pair.Value.First))
                Console.WriteLine($"WebView ETW image={category} count={value.Count} first_ms={value.First} last_ms={value.Last}");
            if (images.Count == 0) Console.WriteLine("WebView ETW image categories unavailable");
            if (counts.Count == 0) Console.WriteLine("WebView ETW named event categories unavailable");
            return 0;
        }
        catch (Exception)
        {
            Console.WriteLine("WebView ETW category decoding unavailable; no raw event data emitted.");
            return 1;
        }
    }
}

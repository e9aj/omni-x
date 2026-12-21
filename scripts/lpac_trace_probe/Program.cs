using System.Globalization;
using System.Text.RegularExpressions;
using Microsoft.Diagnostics.Tracing;

// CI-only analysis of the short, disposable WPR trace. The ETL and original
// paths remain on the hosted runner; public logs contain only validated DLL
// basenames, fixed non-DLL extension classes, NTSTATUS values and bounded
// counts. This does not change LPAC.
internal static class Program
{
    private sealed class Correlator(HashSet<int> workerPids)
    {
        private static readonly Regex DllName = new("^[A-Za-z0-9_.-]{1,76}\\.(dll|pyd|exe)$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(100));
        private readonly Dictionary<ulong, (string Label, bool IsDllCandidate, string Origin, string Operation, int Pid)> pending = new();
        private readonly Dictionary<string, int> failures = new(StringComparer.Ordinal);
        private readonly Dictionary<string, int> registryStatuses = new(StringComparer.Ordinal);
        private readonly Dictionary<string, int> registryActivity = new(StringComparer.Ordinal);
        public int TotalCreates { get; private set; }
        public int TotalCompletions { get; private set; }
        public int UnknownPidCreates { get; private set; }
        public int TotalRegistryEvents { get; private set; }
        public int WorkerRegistryEvents { get; private set; }
        public int UnknownPidRegistryEvents { get; private set; }
        public int WorkerImageLoads { get; private set; }
        public bool PythonImageLoaded { get; private set; }
        public int WorkerImageUnloads { get; private set; }
        private readonly Dictionary<int, List<string>> imageTransitions = new();
        private readonly HashSet<int> cappedImageTransitions = new();
        private readonly Dictionary<int, List<string>> pythonLoadContext = new();
        private readonly HashSet<int> activePythonMappings = new();

        private void LoaderContext(int pid, string item)
        {
            // Record only fixed labels during the Python mapping interval.
            // Event order is observational and does not establish causation.
            if (!activePythonMappings.Contains(pid) || !pythonLoadContext.TryGetValue(pid, out var events) || events.Count >= 32) return;
            events.Add(item);
        }

        public IReadOnlyList<string> PythonContext(int pid) =>
            pythonLoadContext.TryGetValue(pid, out var events) ? events : Array.Empty<string>();
        public int WorkerCreates { get; private set; }
        public int CandidateCreates { get; private set; }
        public int MatchedCompletions { get; private set; }
        public int MatchedCandidateCompletions { get; private set; }
        public int MatchedStatuses { get; private set; }
        public int WorkerOtherFileOperations { get; private set; }
        public int MatchedOtherFileOperations { get; private set; }
        public int RegistryActivityCount => registryActivity.Count;
        public int RegistryFailureCount => registryStatuses.Count;

        public void Create(int pid, ulong irp, string? path)
        {
            TotalCreates++;
            if (pid < 0) UnknownPidCreates++;
            if (!workerPids.Contains(pid)) return;
            WorkerCreates++;
            if (irp == 0) return;
            if (string.IsNullOrWhiteSpace(path))
            {
                if (pending.Count < 20_000) pending[irp] = ("extension=unavailable", false, "unavailable", "create", pid);
                return;
            }
            string? basename;
            string extension;
            try
            {
                basename = Path.GetFileName(path);
                extension = Path.GetExtension(path)?.ToLowerInvariant() ?? "";
            }
            catch (ArgumentException)
            {
                if (pending.Count < 20_000) pending[irp] = ("extension=invalid", false, "unavailable", "create", pid);
                return;
            }
            var isDllCandidate = !string.IsNullOrEmpty(basename) && DllName.IsMatch(basename);
            if (isDllCandidate) CandidateCreates++;
            // The remaining file requests might be manifests or runtime data.
            // Preserve only a fixed extension class, never a basename or path.
            var safeExtension = extension switch
            {
                ".manifest" or ".mui" or ".json" or ".dat" or ".zip" or ".pyc" or ".config"
                    or ".local" or "._pth" or ".pth" or ".py" or ".ini" or ".cfg" => extension,
                "" => "none",
                _ => "other",
            };
            var label = isDllCandidate ? basename!.ToLowerInvariant() : $"extension={safeExtension}";
            // Fixed origin classes help distinguish a missing packaged runtime
            // resource from unrelated OS probes. Never emit a path component.
            var origin = path.Contains(@"\_internal\", StringComparison.OrdinalIgnoreCase) ? "bundle_internal"
                : path.Contains(@"\Packages\OMNIX-Worker-", StringComparison.OrdinalIgnoreCase) ? "worker_profile"
                : path.Contains(@"\Windows\", StringComparison.OrdinalIgnoreCase) ? "windows"
                : path.Contains(@"\AppData\Local\Temp\", StringComparison.OrdinalIgnoreCase) ? "host_temp"
                : "other";
            if (pending.Count < 20_000) pending[irp] = (label, isDllCandidate, origin, "create", pid);
        }

        public void OtherFileOperation(int pid, ulong irp, string? path, string operation)
        {
            // QueryInfo, directory enumeration and read can fail after an
            // apparently successful Create. Keep only fixed categories here:
            // neither a filename nor an arbitrary query pattern is emitted.
            if (!workerPids.Contains(pid) || irp == 0 ||
                operation is not ("query_info" or "dir_enum" or "read")) return;
            WorkerOtherFileOperations++;
            var extension = "unavailable";
            if (!string.IsNullOrWhiteSpace(path))
            {
                try
                {
                    extension = Path.GetExtension(path).ToLowerInvariant() switch
                    {
                        ".dll" or ".pyd" or ".exe" => "image",
                        ".manifest" or ".config" => "manifest_or_config",
                        ".zip" or ".pyc" or ".py" => "python_data",
                        "" => "none",
                        _ => "other",
                    };
                }
                catch (ArgumentException) { extension = "invalid"; }
            }
            var origin = path is null ? "unavailable"
                : path.Contains(@"\_internal\", StringComparison.OrdinalIgnoreCase) ? "bundle_internal"
                : path.Contains(@"\Packages\OMNIX-Worker-", StringComparison.OrdinalIgnoreCase) ? "worker_profile"
                : path.Contains(@"\Windows\", StringComparison.OrdinalIgnoreCase) ? "windows"
                : "other";
            if (pending.Count < 20_000)
                pending[irp] = ($"extension_class={extension}", false, origin, operation, pid);
        }

        public void End(ulong irp, int ntStatus)
        {
            TotalCompletions++;
            if (!pending.Remove(irp, out var request)) return;
            if (request.Operation == "create")
            {
                MatchedCompletions++;
                if (request.IsDllCandidate) MatchedCandidateCompletions++;
            }
            else MatchedOtherFileOperations++;
            var status = unchecked((uint)ntStatus);
            MatchedStatuses++;
            if ((status & 0xC0000000U) != 0xC0000000U) return;
            // Never include a filename from the trace in this timeline.
            var fileClass = request.IsDllCandidate ? "image" : "other";
            LoaderContext(request.Pid, $"file:{request.Operation}:{fileClass}:{request.Origin}:0x{status:x8}");
            var key = request.Operation == "create"
                ? $"{request.Label} status=0x{status:x8} origin={request.Origin}"
                : $"operation={request.Operation} {request.Label} status=0x{status:x8} origin={request.Origin}";
            failures[key] = failures.GetValueOrDefault(key) + 1;
        }

        public void Registry(int pid, string operation, int status, string? keyName)
        {
            TotalRegistryEvents++;
            if (pid < 0) UnknownPidRegistryEvents++;
            if (!workerPids.Contains(pid)) return;
            WorkerRegistryEvents++;
            // The registry key is never printed, stored or hashed. Categories
            // are fixed OS/runtime labels; everything else stays 'other'.
            var category = keyName switch
            {
                null => "unavailable",
                string key when key.Contains(@"\KnownDlls", StringComparison.OrdinalIgnoreCase) => "KnownDlls",
                string key when key.Contains(@"\SideBySide", StringComparison.OrdinalIgnoreCase) => "SideBySide",
                string key when key.Contains(@"\Components", StringComparison.OrdinalIgnoreCase) => "Components",
                string key when key.Contains(@"\PythonCore", StringComparison.OrdinalIgnoreCase) => "PythonCore",
                string key when key.Contains(@"\Image File Execution Options", StringComparison.OrdinalIgnoreCase) => "ImageFileExecutionOptions",
                string key when key.Contains(@"\AppCompatFlags", StringComparison.OrdinalIgnoreCase) => "AppCompatFlags",
                _ => "other",
            };
            var label = $"operation={operation} category={category} status=0x{unchecked((uint)status):x8}";
            // Event order is observational. The mapping interval can distinguish
            // early process activity from activity near the Python image load.
            var phase = activePythonMappings.Contains(pid) ? "python_mapped"
                : pythonLoadContext.ContainsKey(pid) ? "after_python" : "before_python";
            var activity = $"phase={phase} {label}";
            registryActivity[activity] = registryActivity.GetValueOrDefault(activity) + 1;
            if (status == 0) return;
            registryStatuses[label] = registryStatuses.GetValueOrDefault(label) + 1;
            LoaderContext(pid, $"registry:{category}:0x{unchecked((uint)status):x8}");
        }

        public void Image(int pid, string? path, bool unloading = false)
        {
            if (!workerPids.Contains(pid)) return;
            if (unloading) WorkerImageUnloads++;
            else WorkerImageLoads++;
            string? basename;
            try { basename = path is null ? null : Path.GetFileName(path).ToLowerInvariant(); }
            catch (ArgumentException) { return; }
            if (!unloading && basename is ("python313.dll" or "python311.dll"))
            {
                PythonImageLoaded = true;
                pythonLoadContext[pid] = new List<string> { "python_image_mapped" };
                activePythonMappings.Add(pid);
            }
            if (unloading && basename is ("python313.dll" or "python311.dll"))
            {
                LoaderContext(pid, "python_image_unmapped");
                activePythonMappings.Remove(pid);
            }
            else if (!unloading && basename is ("python3.dll" or "vcruntime140.dll" or "vcruntime140_1.dll" or "ucrtbase.dll"))
                LoaderContext(pid, "runtime_image_mapped");
            // Fixed runtime names only. The trace may contain arbitrary owner
            // paths and plugin DLLs; neither those names nor timestamps leave CI.
            if (basename is not ("python313.dll" or "python311.dll" or "python3.dll"
                or "vcruntime140.dll" or "vcruntime140_1.dll" or "ucrtbase.dll")) return;
            if (!imageTransitions.TryGetValue(pid, out var events))
                imageTransitions[pid] = events = new List<string>();
            if (events.Count < 32) events.Add((unloading ? "unload:" : "load:") + basename);
            else cappedImageTransitions.Add(pid);
        }

        public void Print(int workerCount)
        {
            Console.WriteLine($"LPAC TraceEvent summary: worker_pids={workerCount} total_creates={TotalCreates} total_completions={TotalCompletions} unknown_pid_creates={UnknownPidCreates} worker_creates={WorkerCreates} dll_candidate_creates={CandidateCreates} matched_completions={MatchedCompletions} matched_dll_completions={MatchedCandidateCompletions} matched_statuses={MatchedStatuses} failing_status_kinds={failures.Count}");
            Console.WriteLine($"LPAC TraceEvent other file operations: worker={WorkerOtherFileOperations} matched={MatchedOtherFileOperations} (query_info, dir_enum and read; fixed categories only)");
            foreach (var failure in failures.OrderByDescending(item => item.Value).Take(30))
                Console.WriteLine($"LPAC TraceEvent file status: {failure.Key} count={failure.Value}");
            foreach (var context in pythonLoadContext.OrderBy(item => item.Key))
                Console.WriteLine($"LPAC TraceEvent Python mapping interval: worker_index={Array.IndexOf(workerPids.Order().ToArray(), context.Key)} events={string.Join(",", context.Value)}");
            Console.WriteLine($"LPAC TraceEvent loader context: worker_image_loads={WorkerImageLoads} worker_image_unloads={WorkerImageUnloads} python_image_loaded={PythonImageLoaded.ToString().ToLowerInvariant()} total_registry_events={TotalRegistryEvents} worker_registry_events={WorkerRegistryEvents} unknown_pid_registry_events={UnknownPidRegistryEvents} registry_status_kinds={registryStatuses.Count}");
            foreach (var (pid, events) in imageTransitions.OrderBy(item => item.Key).Take(4))
                Console.WriteLine($"LPAC TraceEvent runtime image sequence: worker_index={Array.IndexOf(workerPids.Order().ToArray(), pid)} events={string.Join(',', events)} capped={cappedImageTransitions.Contains(pid).ToString().ToLowerInvariant()}");
            foreach (var status in registryStatuses.OrderByDescending(item => item.Value).Take(20))
                Console.WriteLine($"LPAC TraceEvent registry status: {status.Key} count={status.Value}");
            foreach (var activity in registryActivity.OrderByDescending(item => item.Value).Take(30))
                Console.WriteLine($"LPAC TraceEvent registry activity: {activity.Key} count={activity.Value}");
            Console.WriteLine("Unmatched or missing events do not establish a sufficient LPAC capability or a loader cause.");
        }
    }

    private static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "--webview") return WebViewTraceSummary.Run(args);
        if (args.Length == 1 && args[0] == "--self-test")
        {
            var fixture = new Correlator([4242]);
            fixture.Create(4242, 10, @"C:\private\python313.dll");
            fixture.End(10, unchecked((int)0xC0000022U));
            fixture.Create(4, 11, @"C:\private\should-not-appear.dll");
            fixture.End(11, unchecked((int)0xC0000022U));
            fixture.Create(4242, 12, @"C:\Users\private\AppData\Local\Packages\OMNIX-Worker-test\AC\owner-secret.manifest");
            fixture.End(12, unchecked((int)0xC0000022U));
            fixture.Create(4242, 13, @"C:\Users\private\AppData\Local\Packages\OMNIX-Worker-test\AC\owner-secret.local");
            fixture.End(13, unchecked((int)0xC000003AU));
            fixture.OtherFileOperation(4242, 14, @"C:\private\owner-secret.dll", "query_info");
            fixture.End(14, unchecked((int)0xC0000022U));
            fixture.OtherFileOperation(4242, 15, @"C:\private\owner-secret.txt", "dir_enum");
            fixture.End(15, unchecked((int)0xC000003AU));
            fixture.OtherFileOperation(4, 16, @"C:\private\should-not-appear.dll", "read");
            fixture.End(16, unchecked((int)0xC0000022U));
            fixture.Registry(4242, "Open", unchecked((int)0xC0000022U), @"\REGISTRY\USER\private-owner-key");
            fixture.Registry(4242, "Query", 0, @"\REGISTRY\MACHINE\Software\Microsoft\SideBySide\private-owner-key");
            fixture.Registry(4, "Query", 0, @"\REGISTRY\MACHINE\Software\Microsoft\Components\should-not-appear");
            fixture.Image(4242, @"C:\private\python313.dll");
            fixture.Registry(4242, "Query", 0, @"\REGISTRY\MACHINE\Software\Microsoft\Components\private-owner-key");
            fixture.OtherFileOperation(4242, 17, @"C:\private\owner-secret.dll", "read");
            fixture.End(17, unchecked((int)0xC0000022U));
            fixture.Image(4242, @"C:\private\owner-secret.dll");
            fixture.Image(4242, @"C:\private\python313.dll", unloading: true);
            if (fixture.WorkerCreates != 3 || fixture.CandidateCreates != 1 || fixture.MatchedCompletions != 3
                || fixture.WorkerOtherFileOperations != 3 || fixture.MatchedOtherFileOperations != 3
                || fixture.RegistryActivityCount != 3 || fixture.RegistryFailureCount != 1
                || !fixture.PythonContext(4242).SequenceEqual(new[] {
                    "python_image_mapped", "file:read:other:other:0xc0000022", "python_image_unmapped" }))
                return 2;
            fixture.Print(1);
            return 0;
        }
        if (args.Length != 2 || !File.Exists(args[0]) || !File.Exists(args[1]))
        {
            Console.WriteLine("LPAC TraceEvent input unavailable; no loader cause is inferred.");
            return 2;
        }
        var workers = new HashSet<int>();
        foreach (var line in File.ReadLines(args[1]).Take(4))
            if (int.TryParse(line, NumberStyles.None, CultureInfo.InvariantCulture, out var pid) && pid > 0)
                workers.Add(pid);
        if (workers.Count == 0)
        {
            Console.WriteLine("LPAC TraceEvent has no recorded worker PIDs; no loader cause is inferred.");
            return 0;
        }
        var correlator = new Correlator(workers);
        try
        {
            using var source = new ETWTraceEventSource(args[0]);
            source.Kernel.FileIOCreate += data => correlator.Create(data.ProcessID, data.IrpPtr, data.FileName);
            source.Kernel.FileIOQueryInfo += data => correlator.OtherFileOperation(data.ProcessID, data.IrpPtr, data.FileName, "query_info");
            source.Kernel.FileIODirEnum += data => correlator.OtherFileOperation(data.ProcessID, data.IrpPtr, data.FileName, "dir_enum");
            source.Kernel.FileIORead += data => correlator.OtherFileOperation(data.ProcessID, data.IrpPtr, data.FileName, "read");
            // OperationEnd's event-header PID may differ from the initiating
            // worker; only a matching request pointer admits its status.
            source.Kernel.FileIOOperationEnd += data => correlator.End(data.IrpPtr, data.NtStatus);
            source.Kernel.ImageLoad += data => correlator.Image(data.ProcessID, data.FileName);
            source.Kernel.ImageUnload += data => correlator.Image(data.ProcessID, data.FileName, unloading: true);
            source.Kernel.RegistryCreate += data => correlator.Registry(data.ProcessID, "Create", data.Status, data.KeyName);
            source.Kernel.RegistryOpen += data => correlator.Registry(data.ProcessID, "Open", data.Status, data.KeyName);
            source.Kernel.RegistryQuery += data => correlator.Registry(data.ProcessID, "Query", data.Status, data.KeyName);
            source.Kernel.RegistryQueryValue += data => correlator.Registry(data.ProcessID, "QueryValue", data.Status, data.KeyName);
            source.Kernel.RegistryEnumerateKey += data => correlator.Registry(data.ProcessID, "EnumerateKey", data.Status, data.KeyName);
            source.Kernel.RegistryEnumerateValueKey += data => correlator.Registry(data.ProcessID, "EnumerateValue", data.Status, data.KeyName);
            source.Process();
            correlator.Print(workers.Count);
            return 0;
        }
        catch (Exception error)
        {
            // Exception messages may contain ETL paths. Never print them.
            Console.WriteLine($"LPAC TraceEvent decode unavailable: type={error.GetType().Name} hresult=0x{unchecked((uint)error.HResult):x8}; no loader cause is inferred.");
            return 1;
        }
    }
}

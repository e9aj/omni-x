using System.Globalization;
using System.Text.RegularExpressions;
using Microsoft.Diagnostics.Tracing;

// CI-only analysis of the short, disposable WPR trace. The ETL and original
// paths remain on the hosted runner; public logs contain only validated DLL
// basenames, NTSTATUS values and bounded counts. This does not change LPAC.
internal static class Program
{
    private sealed class Correlator(HashSet<int> workerPids)
    {
        private static readonly Regex DllName = new("^[A-Za-z0-9_.-]{1,76}\\.(dll|pyd|exe)$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(100));
        private readonly Dictionary<ulong, string> pending = new();
        private readonly Dictionary<string, int> failures = new(StringComparer.Ordinal);
        public int WorkerCreates { get; private set; }
        public int CandidateCreates { get; private set; }
        public int MatchedCompletions { get; private set; }
        public int MatchedStatuses { get; private set; }

        public void Create(int pid, ulong irp, string? path)
        {
            if (!workerPids.Contains(pid)) return;
            WorkerCreates++;
            if (irp == 0 || string.IsNullOrWhiteSpace(path)) return;
            string basename;
            try { basename = Path.GetFileName(path); }
            catch (ArgumentException) { return; }
            if (string.IsNullOrEmpty(basename) || !DllName.IsMatch(basename)) return;
            CandidateCreates++;
            if (pending.Count < 20_000) pending[irp] = basename.ToLowerInvariant();
        }

        public void End(ulong irp, int ntStatus)
        {
            if (!pending.Remove(irp, out var basename)) return;
            MatchedCompletions++;
            var status = unchecked((uint)ntStatus);
            MatchedStatuses++;
            if ((status & 0xC0000000U) != 0xC0000000U) return;
            var key = $"{basename} status=0x{status:x8}";
            failures[key] = failures.GetValueOrDefault(key) + 1;
        }

        public void Print(int workerCount)
        {
            Console.WriteLine($"LPAC TraceEvent summary: worker_pids={workerCount} worker_creates={WorkerCreates} candidate_creates={CandidateCreates} matched_completions={MatchedCompletions} matched_statuses={MatchedStatuses} candidate_failure_kinds={failures.Count}");
            foreach (var failure in failures.OrderByDescending(item => item.Value).Take(30))
                Console.WriteLine($"LPAC TraceEvent candidate: {failure.Key} count={failure.Value}");
            Console.WriteLine("Unmatched or missing events do not establish a sufficient LPAC capability or a loader cause.");
        }
    }

    private static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--self-test")
        {
            var fixture = new Correlator([4242]);
            fixture.Create(4242, 10, @"C:\private\python313.dll");
            fixture.End(10, unchecked((int)0xC0000022U));
            fixture.Create(4, 11, @"C:\private\should-not-appear.dll");
            fixture.End(11, unchecked((int)0xC0000022U));
            if (fixture.WorkerCreates != 1 || fixture.CandidateCreates != 1 || fixture.MatchedCompletions != 1)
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
            // OperationEnd's event-header PID may differ from the initiating
            // worker; only a matching request pointer admits its status.
            source.Kernel.FileIOOperationEnd += data => correlator.End(data.IrpPtr, data.NtStatus);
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

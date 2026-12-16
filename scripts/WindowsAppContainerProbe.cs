// Disposable Windows AppContainer boundary probe. This is test code, not a
// launcher for OMNI-X tools. It grants no capabilities and checks the actual
// child token and Job Object membership before the suspended child can run.
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;

public sealed class WindowsAppContainerProbe : IDisposable
{
    private const uint ExtendedStartupInfoPresent = 0x00080000;
    private const uint CreateSuspended = 0x00000004;
    private const uint CreateNoWindow = 0x08000000;
    private const uint CreateUnicodeEnvironment = 0x00000400;
    private const uint SecurityCapabilitiesAttribute = 0x00020009;
    private const uint ChildProcessPolicyAttribute = 0x0002000E;
    private const uint AllApplicationPackagesPolicyAttribute = 0x0002000F;
    private const int JobExtendedLimitInformation = 9;
    private const uint KillOnJobClose = 0x00002000;
    private const uint TokenQuery = 0x0008;
    private const uint WaitObject0 = 0;

    private readonly string name;
    private IntPtr sid;
    private bool disposed;
    public string Folder { get; private set; }

    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityCapabilities
    {
        public IntPtr AppContainerSid;
        public IntPtr Capabilities;
        public uint CapabilityCount;
        public uint Reserved;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo
    {
        public uint cb;
        public string lpReserved;
        public string lpDesktop;
        public string lpTitle;
        public uint dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars;
        public uint dwFillAttribute, dwFlags;
        public ushort wShowWindow, cbReserved2;
        public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct StartupInfoEx
    {
        public StartupInfo StartupInfo;
        public IntPtr lpAttributeList;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInformation
    {
        public IntPtr hProcess, hThread;
        public uint dwProcessId, dwThreadId;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimitInformation
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
        public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimitInformation
    {
        public BasicLimitInformation BasicLimitInformation;
        public IoCounters IoInfo;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TokenAppContainerInformation { public IntPtr TokenAppContainer; }

    [DllImport("userenv.dll", CharSet = CharSet.Unicode)]
    private static extern int CreateAppContainerProfile(string name, string displayName, string description,
        IntPtr capabilities, uint capabilityCount, out IntPtr sid);
    [DllImport("userenv.dll", CharSet = CharSet.Unicode)]
    private static extern int DeleteAppContainerProfile(string name);
    [DllImport("userenv.dll", CharSet = CharSet.Unicode)]
    private static extern int GetAppContainerFolderPath(string sid, out IntPtr path);
    [DllImport("kernel32.dll")] private static extern IntPtr LocalFree(IntPtr memory);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute,
        IntPtr capabilities, IntPtr size, IntPtr previous, IntPtr returnSize);
    [DllImport("kernel32.dll")] private static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateProcessW(string application, StringBuilder command, IntPtr processAttributes,
        IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string directory,
        ref StartupInfoEx startup, out ProcessInformation process);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern IntPtr CreateJobObjectW(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(IntPtr job, int informationClass,
        ref ExtendedLimitInformation information, uint length);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool GetExitCodeProcess(IntPtr process, out uint code);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool TerminateProcess(IntPtr process, uint code);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inherit, uint processId);
    [DllImport("advapi32.dll", SetLastError = true)] private static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool GetTokenInformation(IntPtr token, int informationClass,
        out int value, int length, out int returned);
    [DllImport("advapi32.dll", SetLastError = true)]
    private static extern bool GetTokenInformation(IntPtr token, int informationClass,
        IntPtr value, int length, out int returned);
    [DllImport("advapi32.dll")] private static extern bool EqualSid(IntPtr a, IntPtr b);

    public WindowsAppContainerProbe()
    {
        name = "OMNIX-Probe-" + Guid.NewGuid().ToString("N");
        int result = CreateAppContainerProfile(name, name, "Disposable local isolation fixture", IntPtr.Zero, 0, out sid);
        if (result < 0) throw new Win32Exception(result, "Could not create the disposable AppContainer profile");
        IntPtr path = IntPtr.Zero;
        try
        {
            string sidText = new SecurityIdentifier(sid).Value;
            result = GetAppContainerFolderPath(sidText, out path);
            if (result < 0 || path == IntPtr.Zero) throw new Win32Exception(result, "Could not resolve AppContainer profile folder");
            Folder = Marshal.PtrToStringUni(path);
            if (string.IsNullOrEmpty(Folder) || !Directory.Exists(Folder)) throw new IOException("AppContainer profile folder is unavailable");
        }
        catch { Dispose(); throw; }
        finally { if (path != IntPtr.Zero) LocalFree(path); }
    }

    public int Run(string application, string arguments, uint timeoutMilliseconds)
    {
        return RunCore(application, arguments, timeoutMilliseconds, true);
    }

    // Positive control for the synthetic ALL APPLICATION PACKAGES ACL test.
    // Never use this ordinary AppContainer path for a product worker.
    public int RunRegularForControl(string application, string arguments, uint timeoutMilliseconds)
    {
        return RunCore(application, arguments, timeoutMilliseconds, false);
    }

    private int RunCore(string application, string arguments, uint timeoutMilliseconds, bool lessPrivileged)
    {
        if (disposed) throw new ObjectDisposedException(nameof(WindowsAppContainerProbe));
        if (!Path.IsPathRooted(application) || timeoutMilliseconds == 0 || timeoutMilliseconds > 30000)
            throw new ArgumentException("Probe launch arguments are invalid");
        IntPtr list = IntPtr.Zero, environment = IntPtr.Zero, job = IntPtr.Zero, capsBuffer = IntPtr.Zero, policyBuffer = IntPtr.Zero, childBuffer = IntPtr.Zero;
        ProcessInformation process = new ProcessInformation();
        bool initialised = false, resumed = false;
        try
        {
            IntPtr size = IntPtr.Zero;
            int attributeCount = lessPrivileged ? 3 : 1;
            InitializeProcThreadAttributeList(IntPtr.Zero, attributeCount, 0, ref size);
            if (size == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
            list = Marshal.AllocHGlobal(size);
            if (!InitializeProcThreadAttributeList(list, attributeCount, 0, ref size)) throw new Win32Exception(Marshal.GetLastWin32Error());
            initialised = true;
            var capabilities = new SecurityCapabilities { AppContainerSid = sid };
            capsBuffer = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(SecurityCapabilities)));
            Marshal.StructureToPtr(capabilities, capsBuffer, false);
            if (!UpdateProcThreadAttribute(list, 0, (IntPtr)SecurityCapabilitiesAttribute,
                capsBuffer, (IntPtr)Marshal.SizeOf(typeof(SecurityCapabilities)), IntPtr.Zero, IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error());
            if (lessPrivileged)
            {
                policyBuffer = Marshal.AllocHGlobal(sizeof(int));
                Marshal.WriteInt32(policyBuffer, 1); // PROCESS_CREATION_ALL_APPLICATION_PACKAGES_OPT_OUT
                if (!UpdateProcThreadAttribute(list, 0, (IntPtr)AllApplicationPackagesPolicyAttribute,
                    policyBuffer, (IntPtr)sizeof(int), IntPtr.Zero, IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "LPAC policy was unavailable");
                childBuffer = Marshal.AllocHGlobal(sizeof(int));
                Marshal.WriteInt32(childBuffer, 1); // PROCESS_CREATION_CHILD_PROCESS_RESTRICTED
                if (!UpdateProcThreadAttribute(list, 0, (IntPtr)ChildProcessPolicyAttribute,
                    childBuffer, (IntPtr)sizeof(int), IntPtr.Zero, IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Child-process restriction was unavailable");
            }
            var startup = new StartupInfoEx { lpAttributeList = list };
            startup.StartupInfo.cb = (uint)Marshal.SizeOf(typeof(StartupInfoEx));
            string root = Environment.GetEnvironmentVariable("SystemRoot") ?? @"C:\Windows";
            string block = "LOCALAPPDATA=" + Folder + "\0PATH=" + Path.Combine(root, "System32")
                + "\0SystemRoot=" + root + "\0TEMP=" + Folder + "\0TMP=" + Folder
                + "\0WINDIR=" + root + "\0\0";
            environment = Marshal.StringToHGlobalUni(block);
            var command = new StringBuilder("\"" + application + "\" " + arguments);
            if (!CreateProcessW(null, command, IntPtr.Zero, IntPtr.Zero, false,
                ExtendedStartupInfoPresent | CreateSuspended | CreateNoWindow | CreateUnicodeEnvironment,
                environment, Folder, ref startup, out process))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "AppContainer process creation failed");
            VerifyToken(process.hProcess);
            job = CreateJobObjectW(IntPtr.Zero, null);
            if (job == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
            var limits = new ExtendedLimitInformation();
            limits.BasicLimitInformation.LimitFlags = KillOnJobClose;
            if (!SetInformationJobObject(job, JobExtendedLimitInformation, ref limits,
                (uint)Marshal.SizeOf(typeof(ExtendedLimitInformation))) ||
                !AssignProcessToJobObject(job, process.hProcess))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not contain AppContainer descendants");
            bool inJob;
            if (!IsProcessInJob(process.hProcess, job, out inJob) || !inJob)
                throw new IOException("Suspended AppContainer was not in the owned Job Object");
            if (ResumeThread(process.hThread) == uint.MaxValue) throw new Win32Exception(Marshal.GetLastWin32Error());
            resumed = true;
            if (WaitForSingleObject(process.hProcess, timeoutMilliseconds) != WaitObject0)
                throw new TimeoutException("AppContainer fixture exceeded its bounded timeout");
            uint exitCode;
            if (!GetExitCodeProcess(process.hProcess, out exitCode)) throw new Win32Exception(Marshal.GetLastWin32Error());
            return unchecked((int)exitCode);
        }
        finally
        {
            if (process.hProcess != IntPtr.Zero && !resumed) TerminateProcess(process.hProcess, 1);
            if (job != IntPtr.Zero) CloseHandle(job); // kill descendants, including on timeout
            if (process.hThread != IntPtr.Zero) CloseHandle(process.hThread);
            if (process.hProcess != IntPtr.Zero) CloseHandle(process.hProcess);
            if (environment != IntPtr.Zero) Marshal.FreeHGlobal(environment);
            if (initialised) DeleteProcThreadAttributeList(list);
            if (list != IntPtr.Zero) Marshal.FreeHGlobal(list);
            if (capsBuffer != IntPtr.Zero) Marshal.FreeHGlobal(capsBuffer);
            if (policyBuffer != IntPtr.Zero) Marshal.FreeHGlobal(policyBuffer);
            if (childBuffer != IntPtr.Zero) Marshal.FreeHGlobal(childBuffer);
        }
    }

    private void VerifyToken(IntPtr process)
    {
        IntPtr token;
        if (!OpenProcessToken(process, TokenQuery, out token)) throw new Win32Exception(Marshal.GetLastWin32Error());
        try
        {
            int isContainer, returned;
            if (!GetTokenInformation(token, 29, out isContainer, sizeof(int), out returned) || isContainer != 1)
                throw new IOException("Child token is not an AppContainer");
            GetTokenInformation(token, 31, IntPtr.Zero, 0, out returned);
            if (returned < IntPtr.Size || returned > 4096)
                throw new IOException("Child AppContainer SID length is invalid");
            IntPtr buffer = Marshal.AllocHGlobal(returned);
            try
            {
                if (!GetTokenInformation(token, 31, buffer, returned, out returned))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not read child AppContainer SID");
                var information = (TokenAppContainerInformation)Marshal.PtrToStructure(buffer, typeof(TokenAppContainerInformation));
                if (information.TokenAppContainer == IntPtr.Zero || !EqualSid(information.TokenAppContainer, sid))
                    throw new IOException("Child AppContainer SID differs from the disposable profile");
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }
        finally { CloseHandle(token); }
    }

    public static bool CanReadProcess(uint processId)
    {
        IntPtr handle = OpenProcess(0x0410, false, processId);
        if (handle == IntPtr.Zero) return false;
        CloseHandle(handle);
        return true;
    }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        if (sid != IntPtr.Zero) { LocalFree(sid); sid = IntPtr.Zero; }
        int result = DeleteAppContainerProfile(name);
        if (result < 0) throw new Win32Exception(result, "Could not remove disposable AppContainer profile");
    }
}

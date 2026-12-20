using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

// Hosted acceptance helper. No keyboard or pointer input is sent.
public static class OmnixOwnedDialogFilename
{
    private delegate bool Visit(IntPtr hwnd, IntPtr state);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr hwnd, Visit visit, IntPtr state);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr hwnd, uint command);
    [DllImport("user32.dll")] private static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] private static extern int GetDlgCtrlID(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern int GetWindowLongW(IntPtr hwnd, int index);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassNameW(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowTextW(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr SendMessageTimeoutW(IntPtr hwnd, uint message, UIntPtr wParam,
        string text, uint flags, uint timeout, out UIntPtr result);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr SendMessageTimeoutW(IntPtr hwnd, uint message, UIntPtr wParam,
        StringBuilder text, uint flags, uint timeout, out UIntPtr result);

    private static string ClassName(IntPtr hwnd)
    {
        var text = new StringBuilder(128);
        return GetClassNameW(hwnd, text, text.Capacity) > 0 ? text.ToString() : "";
    }

    private static bool DialogMatches(IntPtr owner, IntPtr dialog, string title, out uint pid)
    {
        pid = 0;
        if (owner == IntPtr.Zero || dialog == IntPtr.Zero || string.IsNullOrEmpty(title) ||
            GetWindowThreadProcessId(owner, out pid) == 0 || pid == 0 ||
            GetWindowThreadProcessId(dialog, out var dialogPid) == 0 || dialogPid != pid ||
            GetForegroundWindow() != dialog || !IsWindowVisible(dialog)) return false;
        var text = new StringBuilder(512);
        if (GetWindowTextW(dialog, text, text.Capacity) <= 0 || text.ToString() != title) return false;
        var current = GetWindow(dialog, 4); // GW_OWNER
        for (int depth = 0; current != IntPtr.Zero && depth < 16; depth++)
        {
            if (current == owner) return true;
            if (GetWindowThreadProcessId(current, out var currentPid) == 0 || currentPid != pid) return false;
            current = GetWindow(current, 4);
        }
        return false;
    }

    private static bool EditMatches(IntPtr edit, IntPtr dialog, uint pid)
    {
        int style = GetWindowLongW(edit, -16); // GWL_STYLE
        if (GetWindowThreadProcessId(edit, out var editPid) == 0 || editPid != pid ||
            GetAncestor(edit, 2) != dialog || !IsWindowVisible(edit) || !IsWindowEnabled(edit) ||
            !string.Equals(ClassName(edit), "Edit", StringComparison.OrdinalIgnoreCase) ||
            (style & 0x40000000) == 0 || (style & (0x0800 | 0x0020)) != 0) return false; // WS_CHILD, ES_READONLY, ES_PASSWORD
        // Common dialog edt1 (1152), or the Edit child of cmb13 (1148).
        if (GetDlgCtrlID(edit) == 1152) return true;
        // Explorer dialogs can nest the edit inside a ComboBox and a
        // ComboBoxEx32. Only the documented filename combo may anchor it.
        var parent = GetAncestor(edit, 1); // GA_PARENT
        for (int depth = 0; parent != IntPtr.Zero && parent != dialog && depth < 4; depth++)
        {
            if (GetWindowThreadProcessId(parent, out var parentPid) == 0 || parentPid != pid) return false;
            if (IsFilenameControl(GetDlgCtrlID(edit), GetDlgCtrlID(parent), ClassName(parent))) return true;
            parent = GetAncestor(parent, 1);
        }
        return false;
    }

    public static bool IsFilenameControl(int editId, int parentId, string parentClass)
    {
        return editId == 1152 || (parentId == 1148 &&
            (string.Equals(parentClass, "ComboBox", StringComparison.OrdinalIgnoreCase) ||
             string.Equals(parentClass, "ComboBoxEx32", StringComparison.OrdinalIgnoreCase)));
    }

    private static IntPtr FindEdit(IntPtr dialog, uint pid, out int count)
    {
        var matches = new List<IntPtr>();
        EnumChildWindows(dialog, delegate(IntPtr child, IntPtr unused) {
            if (EditMatches(child, dialog, pid)) matches.Add(child);
            return true;
        }, IntPtr.Zero);
        count = matches.Count;
        return count == 1 ? matches[0] : IntPtr.Zero;
    }

    public static string SetVerified(IntPtr owner, IntPtr dialog, string title, string path)
    {
        if (string.IsNullOrEmpty(path) || path.Length > 1024 || path.IndexOf('\0') >= 0) return "invalid_value";
        if (!DialogMatches(owner, dialog, title, out var pid)) return "dialog_identity";
        var edit = FindEdit(dialog, pid, out var count);
        if (edit == IntPtr.Zero) return count == 0 ? "edit_missing" : "edit_ambiguous";
        if (!DialogMatches(owner, dialog, title, out _) || !EditMatches(edit, dialog, pid) ||
            FindEdit(dialog, pid, out _) != edit) return "identity_before_write";
        const uint flags = 0x0002 | 0x0020; // SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
        if (SendMessageTimeoutW(edit, 0x000C, UIntPtr.Zero, path, flags, 1000, out var set) == IntPtr.Zero ||
            set == UIntPtr.Zero) return "write_failed"; // WM_SETTEXT
        if (!DialogMatches(owner, dialog, title, out _) || !EditMatches(edit, dialog, pid) ||
            FindEdit(dialog, pid, out _) != edit) return "identity_after_write";
        var result = new StringBuilder(1025);
        if (SendMessageTimeoutW(edit, 0x000D, new UIntPtr((uint)result.Capacity), result, flags, 1000, out _) == IntPtr.Zero)
            return "read_failed"; // WM_GETTEXT
        if (result.ToString() != path) return "value_mismatch";
        if (!DialogMatches(owner, dialog, title, out _) || !EditMatches(edit, dialog, pid) ||
            FindEdit(dialog, pid, out _) != edit) return "identity_after_read";
        return "verified";
    }
}

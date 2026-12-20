"""Opt-in, disposable hosted diagnostic for the actual packaged LPAC workers.

Never call this from a product route. It changes only the exact image's IFEO
loader-snap bit for the duration of two synthetic worker checks, restores the
previous value, and emits fixed categories rather than debugger text.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path


_IMAGE = "omnix-backend.exe"
_IMAGES = frozenset((_IMAGE, "omnix-isolated-worker.exe"))
_SLS = 0x2
_STATUS = re.compile(r"\b0x[0-9a-fA-F]{8}\b")
_KNOWN = ("python313.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll",
          "ucrtbase.dll", "kernel32.dll", "kernelbase.dll", "ntdll.dll")
_OPERATIONS = (
    ("ldrpcallinitroutine", "initialisation"),
    ("ldrpinitializenode", "initialisation"),
    ("ldrpinitialize", "initialisation"),
    ("ldrploadobserver", "notification"),
    ("ldrpmapdll", "mapping"),
    ("ldrpfindormapdll", "resolution"),
    ("ldrpfindknown", "known_dll"),
    ("ldrpresolvedll", "resolution"),
    ("ldrpsnap", "import_resolution"),
    ("ldrploaddll", "load"),
    ("ldrloaddll", "load"),
)


class LoaderDiagnosticUnavailable(RuntimeError):
    """A fixed, non-sensitive diagnostic failure category."""


@contextmanager
def diagnostic_stage(name: str):
    """Report only a known stage and exception category, never exception text."""
    allowed = {"selection", "imports", "image_flag", "control", "capture_finish", "evidence"}
    if name not in allowed:
        raise ValueError("unknown diagnostic stage")
    try:
        yield
    except LoaderDiagnosticUnavailable:
        raise
    except Exception as exc:
        category = ("timeout" if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) else
                    "access_denied" if isinstance(exc, PermissionError) else
                    "os_error" if isinstance(exc, OSError) else
                    "invalid_state" if isinstance(exc, (ValueError, RuntimeError)) else "unexpected")
        raise LoaderDiagnosticUnavailable(f"{name}:{category}") from None


def classify_operation(text: str) -> str:
    """Return a fixed loader stage label without retaining debugger text."""
    lowered = text[:8192].lower()
    return next((label for name, label in _OPERATIONS if name in lowered), "unclassified")


def classify_snap(text: str) -> tuple[str, str] | None:
    """Reduce one loader line to a mentioned module and failure candidate."""
    if not isinstance(text, str) or len(text) > 8192 or "ldr" not in text.lower():
        return None
    candidates = [value.lower() for value in _STATUS.findall(text)
                  if int(value, 16) & 0xC0000000 == 0xC0000000]
    # Loader snaps commonly report a failed operation as only
    # "Ldrp... - RETURN: Status: 0xC000...". Requiring an ERROR label would
    # silently discard precisely the status we need for a packaged load.
    if not candidates or not (any(word in text.lower() for word in ("fail", "error", "denied"))
                              or re.search(r"\breturn\s*:\s*status\s*:", text, re.IGNORECASE)):
        return None
    lowered = text.lower()
    module = next((name for name in _KNOWN if name in lowered),
                  "api_set" if "api-ms-win-" in lowered else "other_or_unavailable")
    return module, candidates[-1]


def debug_string_bytes(length: int, unicode: bool) -> int:
    """Windows reports the debug string length in bytes, including for UTF-16."""
    if not 0 <= length <= 0xffff:
        return 0
    count = min(length, 8192)
    return count - count % 2 if unicode else count


def classify_loader_stage(text: str) -> tuple[str, str, str] | None:
    """Keep bounded stage labels even when a loader message has no status code."""
    if not isinstance(text, str) or len(text) > 8192 or "ldr" not in text.lower():
        return None
    lowered = text.lower()
    module = next((name for name in _KNOWN if name in lowered),
                  "api_set" if "api-ms-win-" in lowered else "other_or_unavailable")
    failure = ("error" in lowered or "failed" in lowered or "denied" in lowered
               or "returned false" in lowered or "return: status: 0xc" in lowered)
    return classify_operation(text), module, "failure_candidate" if failure else "observed"


@contextmanager
def temporary_image_loader_snaps(image: str = _IMAGE):
    """Set and restore only the per-image SLS bit on a disposable hosted VM."""
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("OMNIX_LPAC_LOADER_DIAGNOSTIC") != "1"
            or os.environ.get("OMNIX_LPAC_DIAGNOSTIC_APPROVED") != "1"
            or not os.environ.get("RUNNER_TEMP")):
        raise RuntimeError("hosted loader diagnostic requires explicit approval and opt-in")
    import winreg
    with _temporary_image_loader_flag(winreg, image):
        yield


@contextmanager
def _temporary_image_loader_flag(winreg, image: str = _IMAGE):
    """Injectable registry boundary for synthetic restoration tests."""
    if image not in _IMAGES:
        raise ValueError("unsupported diagnostic image")
    path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options" + "\\" + image
    access = winreg.KEY_READ | winreg.KEY_WRITE | winreg.KEY_WOW64_64KEY
    created = False
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, access)
    except FileNotFoundError:
        key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, path, 0, access)
        created = True
    original = None
    try:
        try:
            original = winreg.QueryValueEx(key, "GlobalFlag")
        except FileNotFoundError:
            pass
        flag = 0
        if original is not None:
            if original[1] == winreg.REG_DWORD and type(original[0]) is int:
                flag = original[0]
            elif original[1] == winreg.REG_SZ and isinstance(original[0], str):
                try:
                    flag = int(original[0], 0)
                except ValueError:
                    raise RuntimeError("existing image debug flag is invalid") from None
            else:
                raise RuntimeError("existing image debug flag has an unexpected type")
            if not 0 <= flag <= 0xffffffff:
                raise RuntimeError("existing image debug flag is invalid")
        if flag & _SLS:
            raise RuntimeError("loader snaps were already enabled for this image")
        # Never replace an existing image debugger or alter any other IFEO value.
        try:
            winreg.QueryValueEx(key, "Debugger")
        except FileNotFoundError:
            pass
        else:
            raise RuntimeError("existing image debugger prevents bounded diagnostic")
        # GFlags documents the image flag as REG_SZ. Restore the original
        # representation exactly after the disposable hosted diagnostic.
        winreg.SetValueEx(key, "GlobalFlag", 0, winreg.REG_SZ, f"0x{flag | _SLS:08x}")
        try:
            yield
        finally:
            if original is None:
                winreg.DeleteValue(key, "GlobalFlag")
            else:
                winreg.SetValueEx(key, "GlobalFlag", 0, original[1], original[0])
    finally:
        try:
            # Deleting a registry key also deletes its values. Preserve any
            # unrelated values or subkeys added while the diagnostic ran.
            empty = created and winreg.QueryInfoKey(key)[:2] == (0, 0)
        finally:
            winreg.CloseKey(key)
        if empty:
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, path, winreg.KEY_WOW64_64KEY)


class _OutputDebugString(ctypes.Structure):
    _fields_ = [("address", ctypes.c_void_p), ("unicode", wintypes.WORD),
                ("length", wintypes.WORD)]


class _DebugPayload(ctypes.Union):
    _fields_ = [("output", _OutputDebugString), ("raw", ctypes.c_byte * 160)]


class _DebugEvent(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("tid", wintypes.DWORD), ("payload", _DebugPayload)]


class LoaderCapture:
    """Attach from one thread and drain only bounded debug events."""

    def __init__(self):
        self._threads: list[threading.Thread] = []
        self._results: Counter[tuple[str, str, str]] = Counter()
        self._errors: list[str] = []
        self._events: Counter[str] = Counter()
        self._stages: deque[tuple[str, str, str]] = deque(maxlen=20)

    def attach(self, pid: int, process_handle: int) -> None:
        ready = threading.Event()
        state: list[str] = []
        worker = threading.Thread(target=self._drain, args=(pid, process_handle, ready, state), daemon=True)
        worker.start()
        if not ready.wait(5) or state:
            raise RuntimeError("bounded LPAC debugger could not attach")
        self._threads.append(worker)

    def _drain(self, pid: int, process_handle: int, ready: threading.Event, state: list[str]) -> None:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.DebugActiveProcess.argtypes = [wintypes.DWORD]
        kernel.DebugActiveProcess.restype = wintypes.BOOL
        kernel.DebugActiveProcessStop.argtypes = [wintypes.DWORD]
        kernel.DebugActiveProcessStop.restype = wintypes.BOOL
        kernel.DebugSetProcessKillOnExit.argtypes = [wintypes.BOOL]
        kernel.DebugSetProcessKillOnExit.restype = wintypes.BOOL
        kernel.WaitForDebugEventEx.argtypes = [ctypes.POINTER(_DebugEvent), wintypes.DWORD]
        kernel.WaitForDebugEventEx.restype = wintypes.BOOL
        kernel.ContinueDebugEvent.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
        kernel.ContinueDebugEvent.restype = wintypes.BOOL
        kernel.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        kernel.ReadProcessMemory.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle.restype = wintypes.BOOL
        attached = False
        try:
            if not kernel.DebugActiveProcess(pid):
                state.append("attach_unavailable")
                return
            attached = True
            if not kernel.DebugSetProcessKillOnExit(False):
                state.append("detach_policy_unavailable")
                return
            ready.set()
            deadline = time.monotonic() + 35
            for _ in range(20_000):
                if time.monotonic() >= deadline:
                    self._errors.append("deadline")
                    break
                event = _DebugEvent()
                if not kernel.WaitForDebugEventEx(ctypes.byref(event), 500):
                    continue
                disposition = 0x00010002  # DBG_CONTINUE
                try:
                    if event.pid != pid:
                        self._errors.append("unexpected_process")
                        break
                    if event.kind == 8:  # OUTPUT_DEBUG_STRING_EVENT
                        self._events["debug_strings"] += 1
                        info = event.payload.output
                        count = debug_string_bytes(int(info.length), bool(info.unicode))
                        if info.address and 0 < count <= 8192:
                            data = ctypes.create_string_buffer(count)
                            read = ctypes.c_size_t()
                            if kernel.ReadProcessMemory(process_handle, info.address, data, count, ctypes.byref(read)):
                                raw = data.raw[:read.value]
                                line = raw.decode("utf-16-le" if info.unicode else "ascii", errors="replace")
                                self._events["strings_read"] += 1
                                if "ldr" in line.lower():
                                    self._events["loader_strings"] += 1
                                stage = classify_loader_stage(line)
                                if stage is not None:
                                    self._stages.append(stage)
                                result = classify_snap(line)
                                if result is not None:
                                    self._results[(*result, classify_operation(line))] += 1
                            else:
                                self._events["string_read_failed"] += 1
                        else:
                            self._events["invalid_string_length"] += 1
                    elif event.kind in (3, 6):  # CREATE_PROCESS / LOAD_DLL image handle
                        handle = ctypes.c_void_p.from_buffer(event.payload.raw).value
                        if handle:
                            kernel.CloseHandle(handle)
                    elif event.kind == 1:  # EXCEPTION_DEBUG_EVENT
                        code = wintypes.DWORD.from_buffer(event.payload.raw).value
                        if code != 0x80000003:  # initial debugger breakpoint
                            disposition = 0x80010001  # DBG_EXCEPTION_NOT_HANDLED
                    elif event.kind == 5:  # EXIT_PROCESS_DEBUG_EVENT
                        break
                finally:
                    kernel.ContinueDebugEvent(event.pid, event.tid, disposition)
            else:
                self._errors.append("event_limit")
        except Exception:
            self._errors.append("capture_unavailable")
            if not ready.is_set():
                state.append("capture_unavailable")
        finally:
            ready.set()
            if attached:
                kernel.DebugActiveProcessStop(pid)

    def finish(self) -> dict:
        for worker in self._threads:
            worker.join(timeout=36)
        return {"worker_count": len(self._threads),
                "capture_complete": all(not worker.is_alive() for worker in self._threads) and not self._errors,
                "events": dict(sorted(self._events.items())),
                "recent_stages": [{"operation_class": operation, "module_class": module,
                                   "signal": signal} for operation, module, signal in self._stages],
                "errors": sorted(set(self._errors)),
                "statuses": [{"mentioned_module_class": module, "failure_status_candidate": status,
                              "operation_class": operation, "count": count}
                             for (module, status, operation), count in sorted(self._results.items())[:20]]}


def verify_capture_control() -> dict[str, object]:
    """Exercise the debugger with synthetic output before interpreting a loader trace."""
    capture = LoaderCapture()
    # The child waits for the debugger before producing a fixed, non-secret line.
    code = ("import ctypes,sys; sys.stdin.buffer.read(1); "
            "ctypes.windll.kernel32.OutputDebugStringW('LdrpMapDll - RETURN: Status: 0xc0000022')")
    # Windows virtual environments may expose a redirector executable. Attach
    # to the base interpreter so the emitting process is the debuggee.
    executable = getattr(sys, "_base_executable", None) or sys.executable
    child = subprocess.Popen([executable, "-c", code], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        capture.attach(child.pid, int(child._handle))
        child.communicate(input=b"x", timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
    summary = capture.finish()
    return {"passed": child.returncode == 0 and summary["capture_complete"]
            and any(item["failure_status_candidate"] == "0xc0000022" for item in summary["statuses"]),
            "events": summary["events"], "errors": summary["errors"]}


def run_hosted_diagnostic(bundle: Path) -> None:
    # These are the existing actual packaged checks, with only a pre-resume
    # debugger attach injected. They retain their exact response assertions.
    with diagnostic_stage("imports"):
        import check_packaged_lpac_worker as provider
        import check_packaged_lpac_guardian as guardian
        from omnix.windows_lpac_worker import LpacWorker

    capture = LoaderCapture()

    def worker_factory(*args, **kwargs):
        kwargs["diagnostic_attach"] = capture.attach
        return LpacWorker(*args, **kwargs)

    provider.LpacWorker = worker_factory
    guardian.LpacWorker = worker_factory
    failures = 0
    with diagnostic_stage("image_flag"), temporary_image_loader_snaps():
        # The hosted-only gate must succeed before the control is started.
        with diagnostic_stage("control"):
            control = verify_capture_control()
        for name, check in (("provider", provider.check_packaged_worker),
                            ("guardian", guardian.check_guardian_worker)):
            try:
                check(bundle)
            except Exception:
                failures += 1
                print(f"LPAC loader diagnostic {name}: exact packaged response failed")
            else:
                print(f"LPAC loader diagnostic {name}: exact packaged response passed")
    import json
    with diagnostic_stage("capture_finish"):
        summary = capture.finish()
    print("LPAC loader diagnostic summary: " + json.dumps({**summary, "control": control}, sort_keys=True))
    if (not control["passed"] or summary["worker_count"] != 2 or not summary["capture_complete"]
            or failures and not summary["statuses"]):
        raise LoaderDiagnosticUnavailable("evidence:missing_loader_status")


if __name__ == "__main__":
    try:
        with diagnostic_stage("selection"):
            selected = os.environ.get("OMNIX_LPAC_ONEDIR")
            if not selected:
                raise RuntimeError("missing packaged onedir selection")
            bundle = Path(selected).resolve(strict=True)
        run_hosted_diagnostic(bundle)
    except LoaderDiagnosticUnavailable as exc:
        print(f"LPAC loader diagnostic unavailable ({exc}); no raw trace was emitted.", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print("LPAC loader diagnostic unavailable; no raw trace was emitted.", file=sys.stderr)
        raise SystemExit(1) from None

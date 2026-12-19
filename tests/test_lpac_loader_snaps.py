"""Synthetic tests only: never alter Windows image debug settings here."""
from __future__ import annotations

import pytest
import runpy
from pathlib import Path

from scripts.lpac_loader_snaps import (
    _temporary_image_loader_flag,
    classify_operation,
    classify_loader_stage,
    classify_snap,
    debug_string_bytes,
    diagnostic_stage,
    LoaderDiagnosticUnavailable,
    temporary_image_loader_snaps,
)


def test_debug_string_length_is_bytes_and_bounded():
    assert debug_string_bytes(12, True) == 12
    assert debug_string_bytes(13, True) == 12
    assert debug_string_bytes(13, False) == 13
    assert debug_string_bytes(65535, True) == 8192
    assert debug_string_bytes(-1, True) == 0
    assert debug_string_bytes(65536, False) == 0


def test_loader_stage_retains_only_fixed_labels_without_status():
    assert classify_loader_stage(r"LdrpCallInitRoutine C:\private\python313.dll returned FALSE token=secret") == (
        "initialisation", "python313.dll", "failure_candidate")
    assert classify_loader_stage("LdrpMapDll private-path") == ("mapping", "other_or_unavailable", "observed")
    assert classify_loader_stage("private text") is None
    assert classify_loader_stage("Ldr" * 4000) is None


class FakeRegistry:
    HKEY_LOCAL_MACHINE = object()
    KEY_READ = 1
    KEY_WRITE = 2
    KEY_WOW64_64KEY = 4
    REG_DWORD = 4
    REG_SZ = 1

    def __init__(self, values=None):
        self.exists = values is not None
        self.values = dict(values or {})
        self.deleted = False

    def OpenKey(self, *_args):
        if not self.exists:
            raise FileNotFoundError
        return self

    def CreateKeyEx(self, *_args):
        self.exists = True
        return self

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError
        return self.values[name]

    def SetValueEx(self, _key, name, _reserved, kind, value):
        self.values[name] = (value, kind)

    def DeleteValue(self, _key, name):
        del self.values[name]

    def CloseKey(self, _key):
        pass

    def QueryInfoKey(self, _key):
        return (0, len(self.values), 0)

    def DeleteKeyEx(self, *_args):
        if self.values:
            raise OSError("not empty")
        self.exists = False
        self.deleted = True


def test_loader_snap_classifier_never_returns_raw_paths_or_debug_text():
    private = r"LDR: c:\owner\private\python313.dll failed with status 0xC0000022 token=private-value"
    assert classify_snap(private) == ("python313.dll", "0xc0000022")
    assert classify_snap("LDR: python313.dll status 0x00000000 failed with 0xc0000022") == ("python313.dll", "0xc0000022")
    assert classify_snap("LDR: D:\\secret\\unknown.dll error 0xC0000135") == ("other_or_unavailable", "0xc0000135")
    assert classify_snap("1234:5678 - LdrpLoadDllInternal - RETURN: Status: 0xC0000022") == ("other_or_unavailable", "0xc0000022")
    assert classify_snap("1234:5678 - LdrpFindKnownDll - RETURN: Status: 0x00000000") is None
    assert classify_snap("LDR: python313.dll loaded 0x00000000") is None
    assert classify_snap(private * 100) is None


def test_loader_operation_labels_are_fixed_and_bounded():
    assert classify_operation("LdrpCallInitRoutine private-token") == "initialisation"
    assert classify_operation("LdrpSnapModule private-token") == "import_resolution"
    assert classify_operation("private-token") == "unclassified"


def test_image_flag_restores_existing_value_even_after_diagnostic_failure():
    fake = FakeRegistry({"GlobalFlag": (0x100, FakeRegistry.REG_DWORD)})
    with pytest.raises(RuntimeError, match="synthetic"):
        with _temporary_image_loader_flag(fake):
            assert fake.values["GlobalFlag"] == ("0x00000102", FakeRegistry.REG_SZ)
            raise RuntimeError("synthetic")
    assert fake.values == {"GlobalFlag": (0x100, FakeRegistry.REG_DWORD)}
    assert fake.exists and not fake.deleted


def test_image_flag_removes_only_value_and_key_it_created():
    fake = FakeRegistry()
    with _temporary_image_loader_flag(fake):
        assert fake.values == {"GlobalFlag": ("0x00000002", FakeRegistry.REG_SZ)}
    assert not fake.exists and fake.deleted and fake.values == {}


def test_existing_string_flag_is_preserved_and_invalid_values_fail_closed():
    original = {"GlobalFlag": ("0x00000100", FakeRegistry.REG_SZ)}
    fake = FakeRegistry(original)
    with _temporary_image_loader_flag(fake):
        assert fake.values["GlobalFlag"] == ("0x00000102", FakeRegistry.REG_SZ)
    assert fake.values == original
    for invalid in ("unrecognised", "0x100000000", "-1"):
        fake = FakeRegistry({"GlobalFlag": (invalid, FakeRegistry.REG_SZ)})
        with pytest.raises(RuntimeError):
            with _temporary_image_loader_flag(fake):
                pytest.fail("invalid flag accepted")
        assert fake.values == {"GlobalFlag": (invalid, FakeRegistry.REG_SZ)}


def test_existing_image_debugger_prevents_diagnostic_without_change():
    original = {"Debugger": ("protected", 1), "GlobalFlag": (0x100, FakeRegistry.REG_DWORD)}
    fake = FakeRegistry(original)
    with pytest.raises(RuntimeError, match="existing image debugger"):
        with _temporary_image_loader_flag(fake):
            pytest.fail("diagnostic entered with an existing image debugger")
    assert fake.values == original


def test_new_key_preserves_unrelated_values_added_during_diagnostic():
    fake = FakeRegistry()
    with _temporary_image_loader_flag(fake):
        fake.SetValueEx(fake, "Unrelated", 0, fake.REG_DWORD, 7)
    assert fake.exists and not fake.deleted
    assert fake.values == {"Unrelated": (7, fake.REG_DWORD)}


def test_loader_diagnostic_is_inert_without_explicit_hosted_gate(monkeypatch):
    monkeypatch.delenv("OMNIX_LPAC_DIAGNOSTIC_APPROVED", raising=False)
    with pytest.raises(RuntimeError, match="explicit approval"):
        with temporary_image_loader_snaps():
            pytest.fail("host setting changed without the explicit gate")


def test_loader_diagnostic_never_runs_on_self_hosted_runner(monkeypatch):
    monkeypatch.setattr("scripts.lpac_loader_snaps.os.name", "nt")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "self-hosted")
    monkeypatch.setenv("OMNIX_LPAC_LOADER_DIAGNOSTIC", "1")
    monkeypatch.setenv("OMNIX_LPAC_DIAGNOSTIC_APPROVED", "1")
    monkeypatch.setenv("RUNNER_TEMP", "synthetic")
    with pytest.raises(RuntimeError, match="explicit approval"):
        with temporary_image_loader_snaps():
            pytest.fail("self-hosted runner must never change image debug settings")


def test_entry_point_hides_unexpected_failure_details(monkeypatch, capsys):
    monkeypatch.delenv("OMNIX_LPAC_ONEDIR", raising=False)
    script = Path(__file__).resolve().parents[1] / "scripts" / "lpac_loader_snaps.py"
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(script), run_name="__main__")
    captured = capsys.readouterr()
    assert stopped.value.code == 1
    assert captured.out == ""
    assert captured.err == "LPAC loader diagnostic unavailable (selection:invalid_state); no raw trace was emitted.\n"


def test_diagnostic_stage_exposes_only_fixed_categories():
    with pytest.raises(LoaderDiagnosticUnavailable, match="control:access_denied") as error:
        with diagnostic_stage("control"):
            raise PermissionError("private path or credential")
    assert "private" not in str(error.value)
    with pytest.raises(ValueError, match="unknown diagnostic stage"):
        with diagnostic_stage("private stage"):
            pass

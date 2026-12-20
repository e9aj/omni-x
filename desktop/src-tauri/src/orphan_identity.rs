//! Pin an authenticated backend process object before any PID-based cleanup.
use std::os::windows::io::{FromRawHandle, OwnedHandle};
use windows_sys::Win32::{
    Foundation::FILETIME,
    System::Threading::{GetProcessTimes, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION},
};

fn creation_time(handle: windows_sys::Win32::Foundation::HANDLE) -> Option<u64> {
    let (mut created, mut exited, mut kernel, mut user) = (
        FILETIME::default(),
        FILETIME::default(),
        FILETIME::default(),
        FILETIME::default(),
    );
    if unsafe { GetProcessTimes(handle, &mut created, &mut exited, &mut kernel, &mut user) } == 0 {
        return None;
    }
    Some(((created.dwHighDateTime as u64) << 32) | created.dwLowDateTime as u64)
}

/// Keep the process object open until the existing tree cleanup has finished.
/// Windows reserves its PID until the object is freed after the last handle closes.
pub fn pin_authenticated_process(pid: u32, expected_created: u64) -> Result<OwnedHandle, String> {
    if pid == 0 || pid == std::process::id() || expected_created == 0 {
        return Err("backend process identity is invalid".into());
    }
    let raw = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
    if raw.is_null() {
        return Err("backend process identity could not be opened".into());
    }
    let handle = unsafe { OwnedHandle::from_raw_handle(raw) };
    if creation_time(raw) != Some(expected_created) {
        return Err("backend process identity changed".into());
    }
    Ok(handle)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::windows::io::AsRawHandle;
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    #[test]
    fn pins_only_the_matching_process_object() {
        let mut child = Command::new("powershell.exe")
            .args([
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Start-Sleep -Seconds 10",
            ])
            .creation_flags(0x0800_0000)
            .spawn()
            .expect("synthetic child");
        let created = creation_time(child.as_raw_handle()).expect("creation time");
        let pinned = pin_authenticated_process(child.id(), created).expect("matching process");
        assert!(pin_authenticated_process(child.id(), created.saturating_add(1)).is_err());
        assert!(pin_authenticated_process(std::process::id(), created).is_err());
        child.kill().expect("stop synthetic child");
        child.wait().expect("wait for synthetic child");
        // Retain the verified object even after the child exits.
        assert_eq!(creation_time(pinned.as_raw_handle()), Some(created));
    }
}

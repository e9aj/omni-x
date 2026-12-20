#[cfg(windows)]
use std::path::PathBuf;

// Native shell dialogs must not block a WebView IPC callback. Keep the owner
// HWND, new-file checks and local destination validation unchanged.
#[cfg(windows)]
pub(crate) async fn save_local_export(
    bytes: Vec<u8>,
    owner: isize,
    title: &'static str,
    filter: &'static str,
    extension: &'static str,
    suggested: &'static str,
) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || {
        // Shell extensions used by the common dialog require an STA. Use a
        // dedicated thread so a pooled worker's COM apartment cannot leak.
        std::thread::spawn(move || {
            static SAVE_DIALOG: std::sync::Mutex<()> = std::sync::Mutex::new(());
            let _guard = SAVE_DIALOG.try_lock()
                .map_err(|_| "Another save dialog is already open.".to_string())?;
            let Some(path) = choose_local_destination(owner, title, filter, extension, suggested)? else {
                return Ok(false);
            };
            write_new_local_file(&bytes, &path, extension)?;
            Ok(true)
        })
        .join()
        .map_err(|_| "The save dialog could not be completed.".to_string())?
    })
    .await
    .map_err(|_| "The save dialog could not be completed.".to_string())?
}

#[cfg(windows)]
fn choose_local_destination(
    owner: isize,
    title_text: &str,
    filter_text: &str,
    extension_text: &str,
    suggested_text: &str,
) -> Result<Option<PathBuf>, String> {
    use windows_sys::Win32::System::Threading::GetCurrentProcessId;
    use windows_sys::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId;
    use windows_sys::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED};
    let mut owner_process = 0;
    if unsafe { GetWindowThreadProcessId(owner as *mut _, &mut owner_process) } == 0
        || owner_process != unsafe { GetCurrentProcessId() }
    {
        return Err("The desktop window is unavailable.".into());
    }
    struct Apartment;
    impl Drop for Apartment {
        fn drop(&mut self) { unsafe { CoUninitialize() }; }
    }
    if unsafe { CoInitializeEx(std::ptr::null(), COINIT_APARTMENTTHREADED as u32) } < 0 {
        return Err("The save dialog could not initialise.".into());
    }
    let _apartment = Apartment;
    use std::os::windows::ffi::OsStringExt;
    use windows_sys::Win32::UI::Controls::Dialogs::{
        CommDlgExtendedError, GetSaveFileNameW, OFN_EXPLORER, OFN_NOCHANGEDIR,
        OFN_NOREADONLYRETURN, OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    let wide = |text: &str| text.encode_utf16().chain(Some(0)).collect::<Vec<_>>();
    let filter: Vec<u16> = filter_text.encode_utf16().collect();
    let title = wide(title_text);
    let extension = wide(extension_text);
    let mut name = vec![0u16; 32768];
    let suggested = wide(suggested_text);
    name[..suggested.len()].copy_from_slice(&suggested);
    let mut dialog = OPENFILENAMEW {
        lStructSize: std::mem::size_of::<OPENFILENAMEW>() as u32,
        hwndOwner: owner as *mut std::ffi::c_void,
        lpstrFilter: filter.as_ptr(),
        nFilterIndex: 1,
        lpstrFile: name.as_mut_ptr(),
        nMaxFile: name.len() as u32,
        lpstrTitle: title.as_ptr(),
        lpstrDefExt: extension.as_ptr(),
        Flags: OFN_EXPLORER | OFN_NOCHANGEDIR | OFN_NOREADONLYRETURN | OFN_PATHMUSTEXIST,
        ..Default::default()
    };
    if unsafe { GetSaveFileNameW(&mut dialog) } == 0 {
        return if unsafe { CommDlgExtendedError() } == 0 {
            Ok(None)
        } else {
            Err("The save dialog failed.".into())
        };
    }
    let end = name
        .iter()
        .position(|value| *value == 0)
        .ok_or("Invalid selected filename.")?;
    Ok(Some(PathBuf::from(std::ffi::OsString::from_wide(
        &name[..end],
    ))))
}

#[cfg(any(windows, test))]
pub(crate) fn safe_windows_name(name: &str) -> bool {
    if name.is_empty()
        || name.ends_with([' ', '.'])
        || name
            .chars()
            .any(|c| c <= '\u{1f}' || "<>:\"/\\|?*".contains(c))
    {
        return false;
    }
    let stem = name
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end_matches(' ')
        .to_ascii_uppercase();
    if matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$" | "CLOCK$"
    ) {
        return false;
    }
    for prefix in ["COM", "LPT"] {
        if let Some(suffix) = stem.strip_prefix(prefix) {
            if matches!(
                suffix,
                "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³"
            ) {
                return false;
            }
        }
    }
    true
}

#[cfg(windows)]
pub(crate) fn pin_local_destination(
    path: &std::path::Path,
    extension: &str,
) -> Result<(PathBuf, Vec<std::fs::File>), String> {
    use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
    use std::os::windows::io::AsRawHandle;
    use std::path::{Component, Prefix};
    use windows_sys::Win32::Storage::FileSystem::{
        GetDriveTypeW, GetFinalPathNameByHandleW, FILE_ATTRIBUTE_REPARSE_POINT,
        FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_LIST_DIRECTORY,
        FILE_READ_ATTRIBUTES, FILE_SHARE_READ, VOLUME_NAME_GUID,
    };
    let mut components = path.components();
    let drive = match components.next() {
        Some(Component::Prefix(prefix)) => match prefix.kind() {
            Prefix::Disk(letter) => letter,
            _ => return Err("Choose a local disk directory.".into()),
        },
        _ => return Err("Choose an absolute local filename.".into()),
    };
    if components.next() != Some(Component::RootDir) {
        return Err("Choose an absolute local filename.".into());
    }
    let names: Vec<_> = components
        .map(|part| match part {
            Component::Normal(name) if name.to_str().is_some_and(safe_windows_name) => {
                Ok(name.to_owned())
            }
            _ => Err("The selected filename or directory is invalid."),
        })
        .collect::<Result<_, _>>()?;
    let (filename, directories) = names
        .split_last()
        .ok_or("Choose a new file with the requested extension.")?;
    if !std::path::Path::new(filename)
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case(extension))
    {
        return Err("Choose a new file with the requested extension.".into());
    }
    let root = format!("{}:\\", drive as char);
    let wide: Vec<u16> = root.encode_utf16().chain(Some(0)).collect();
    if !matches!(unsafe { GetDriveTypeW(wide.as_ptr()) }, 2 | 3) {
        return Err("Choose a local disk directory.".into());
    }
    let pin = |dir: &std::path::Path| -> Result<std::fs::File, String> {
        // Directory listing access participates in Windows share checks.
        // Attributes-only handles do not reliably deny later write/delete opens.
        let handle = std::fs::OpenOptions::new()
            .access_mode(FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES)
            .share_mode(FILE_SHARE_READ)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
            .open(dir)
            .map_err(|_| "The selected directory could not be pinned.")?;
        let metadata = handle
            .metadata()
            .map_err(|_| "The selected directory could not be verified.")?;
        if !metadata.is_dir() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err("Reparse-point directories are not allowed.".into());
        }
        Ok(handle)
    };
    let root_handle = pin(std::path::Path::new(&root))?;
    // Resolve the pinned root to a volume GUID, avoiding mutable drive-letter mappings.
    let mut resolved = vec![0u16; 32768];
    let length = unsafe {
        GetFinalPathNameByHandleW(
            root_handle.as_raw_handle() as _,
            resolved.as_mut_ptr(),
            resolved.len() as u32,
            VOLUME_NAME_GUID,
        )
    } as usize;
    if length == 0 || length >= resolved.len() {
        return Err("The local volume could not be verified.".into());
    }
    let volume = String::from_utf16(&resolved[..length]).map_err(|_| "Invalid local volume.")?;
    if !volume.starts_with(r"\\?\Volume{") || !volume.ends_with("}\\") {
        return Err("Choose a local volume root.".into());
    }
    let mut current = PathBuf::from(volume);
    let mut handles = vec![root_handle];
    for name in directories {
        current.push(name);
        handles.push(pin(&current)?);
    }
    current.push(filename);
    Ok((current, handles))
}

#[cfg(windows)]
pub(crate) fn write_new_local_file(
    bytes: &[u8],
    path: &std::path::Path,
    extension: &str,
) -> Result<(), String> {
    use std::io::Write;
    use std::os::windows::fs::OpenOptionsExt;
    use windows_sys::Win32::Storage::FileSystem::FILE_FLAG_OPEN_REPARSE_POINT;
    let (path, _pinned_directories) = pin_local_destination(path, extension)?;
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .share_mode(0)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .create_new(true)
        .open(path)
        .map_err(|_| "The new file could not be created. Choose an unused local filename.")?;
    file.write_all(bytes)
        .and_then(|_| file.sync_all())
        .map_err(|_| "Writing failed. The selected new file may be incomplete.".to_owned())
}

#[cfg(all(windows, test))]
mod tests {
    use super::write_new_local_file;

    #[test]
    fn profile_export_creates_only_a_new_json_file() {
        let directory = std::env::temp_dir().join(format!(
            "omnix-profile-export-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&directory).unwrap();
        let destination = directory.join("profile.json");
        assert!(write_new_local_file(b"{}", &destination, "png").is_err());
        write_new_local_file(b"{}", &destination, "json").unwrap();
        assert!(write_new_local_file(b"changed", &destination, "json").is_err());
        assert_eq!(std::fs::read(&destination).unwrap(), b"{}");
        std::fs::remove_file(destination).unwrap();
        std::fs::remove_dir(directory).unwrap();
    }
}

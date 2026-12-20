//! Select a workspace source without copying or reading its contents.
//! The existing Python importer independently opens and verifies the file.

#[tauri::command]
pub async fn pick_migration_source(
    window: tauri::WebviewWindow,
    app: tauri::AppHandle,
    kind: String,
) -> Result<Option<String>, String> {
    if !matches!(kind.as_str(), "conversation" | "markdown") {
        return Err("Unsupported migration source type.".into());
    }
    #[cfg(windows)]
    {
        use tauri::Manager;
        let owner = window.hwnd().map_err(|_| "The desktop window is unavailable.")?.0 as isize;
        tauri::async_runtime::spawn_blocking(move || {
            let state = app.state::<crate::BackendState>();
            let result = crate::request(&state, "GET", "/v1/brain/import/workspace-root", None)?;
            let root = result["workspace"].as_str().ok_or("The workspace is unavailable.")?;
            choose(owner, std::path::Path::new(root), &kind)
        }).await.map_err(|_| "The source dialog could not be completed.".to_string())?
    }
    #[cfg(not(windows))]
    {
        let _ = (window, app);
        Err("The workspace source picker is available on Windows.".into())
    }
}

#[cfg(any(windows, test))]
fn relative_source(root: &std::path::Path, selected: &std::path::Path, kind: &str) -> Result<String, String> {
    use std::path::Component;
    let relative = selected.strip_prefix(root).map_err(|_| "Choose a file inside the OMNI-X workspace.")?;
    let components = relative.components().map(|part| match part {
        Component::Normal(name) => name.to_str().filter(|s| crate::local_file_export::safe_windows_name(s)
            && !s.chars().any(|c| c.is_control() || matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}')))
            .ok_or("The selected filename is invalid."),
        _ => Err("The selected filename is invalid."),
    }).collect::<Result<Vec<_>, _>>()?;
    let extension = relative.extension().and_then(|s| s.to_str()).unwrap_or("").to_ascii_lowercase();
    if components.is_empty() || !match kind {
        "conversation" => matches!(extension.as_str(), "json" | "zip"),
        "markdown" => extension == "md",
        _ => false,
    } {
        return Err("Choose a supported workspace source file.".into());
    }
    let path = components.join("/");
    if path.len() > 400 { return Err("The workspace source path is too long.".into()); }
    Ok(path)
}

#[cfg(windows)]
fn choose(owner: isize, root: &std::path::Path, kind: &str) -> Result<Option<String>, String> {
    use std::os::windows::ffi::{OsStrExt, OsStringExt};
    use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::Storage::FileSystem::{
        GetFinalPathNameByHandleW, FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_OPEN_REPARSE_POINT,
        FILE_SHARE_READ, VOLUME_NAME_GUID,
    };
    use windows_sys::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED};
    use windows_sys::Win32::System::Threading::GetCurrentProcessId;
    use windows_sys::Win32::UI::Controls::Dialogs::{
        CommDlgExtendedError, GetOpenFileNameW, OFN_DONTADDTORECENT, OFN_EXPLORER, OFN_FILEMUSTEXIST,
        OFN_NOCHANGEDIR, OFN_NONETWORKBUTTON, OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId;

    static DIALOG: std::sync::Mutex<()> = std::sync::Mutex::new(());
    let _guard = DIALOG.try_lock().map_err(|_| "Another source dialog is already open.")?;
    let mut pid = 0;
    if unsafe { GetWindowThreadProcessId(owner as *mut _, &mut pid) } == 0 || pid != unsafe { GetCurrentProcessId() } {
        return Err("The desktop window is unavailable.".into());
    }
    struct Apartment;
    impl Drop for Apartment { fn drop(&mut self) { unsafe { CoUninitialize() }; } }
    if unsafe { CoInitializeEx(std::ptr::null(), COINIT_APARTMENTTHREADED as u32) } < 0 {
        return Err("The source dialog could not initialise.".into());
    }
    let _apartment = Apartment;
    let initial: Vec<u16> = root.as_os_str().encode_wide().chain(Some(0)).collect();
    let title: Vec<u16> = "Choose a source in the OMNI-X workspace".encode_utf16().chain(Some(0)).collect();
    let filter: Vec<u16> = match kind {
        "conversation" => "Conversation exports\0*.json;*.zip\0\0",
        "markdown" => "Markdown files\0*.md\0\0",
        _ => return Err("Unsupported migration source type.".into()),
    }.encode_utf16().collect();
    let mut name = vec![0u16; 32768];
    let mut dialog = OPENFILENAMEW {
        lStructSize: std::mem::size_of::<OPENFILENAMEW>() as u32,
        hwndOwner: owner as *mut _,
        lpstrFilter: filter.as_ptr(), nFilterIndex: 1, lpstrFile: name.as_mut_ptr(),
        nMaxFile: name.len() as u32, lpstrInitialDir: initial.as_ptr(), lpstrTitle: title.as_ptr(),
        Flags: OFN_EXPLORER | OFN_NOCHANGEDIR | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NONETWORKBUTTON | OFN_DONTADDTORECENT,
        ..Default::default()
    };
    if unsafe { GetOpenFileNameW(&mut dialog) } == 0 {
        return if unsafe { CommDlgExtendedError() } == 0 { Ok(None) } else { Err("The source dialog failed.".into()) };
    }
    let end = name.iter().position(|&c| c == 0).ok_or("Invalid selected filename.")?;
    let selected = std::path::PathBuf::from(std::ffi::OsString::from_wide(&name[..end]));
    // Reject paths outside the workspace before opening any selected handles.
    let relative = relative_source(root, &selected, kind)?;
    // Pin the workspace and selected directory chains only after the dialog
    // closes. No file content is read by this picker.
    let (root_probe, _root_pins) = crate::local_file_export::pin_local_destination(&root.join("probe.json"), "json")?;
    let ext = selected.extension().and_then(|s| s.to_str()).ok_or("Invalid source extension.")?;
    let (pinned_path, _pins) = crate::local_file_export::pin_local_destination(&selected, ext)?;
    if !pinned_path.starts_with(root_probe.parent().ok_or("Invalid workspace.")?) {
        return Err("Choose a file inside the OMNI-X workspace.".into());
    }
    let handle = std::fs::OpenOptions::new().read(true).share_mode(FILE_SHARE_READ)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(&pinned_path)
        .map_err(|_| "The selected source could not be verified.")?;
    let metadata = handle.metadata().map_err(|_| "The selected source could not be verified.")?;
    if !metadata.is_file() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err("Redirected or non-file sources are not allowed.".into());
    }
    let mut final_path = vec![0u16; 32768];
    let length = unsafe { GetFinalPathNameByHandleW(handle.as_raw_handle() as _, final_path.as_mut_ptr(),
        final_path.len() as u32, VOLUME_NAME_GUID) } as usize;
    if length == 0 || length >= final_path.len() {
        return Err("The selected source could not be verified.".into());
    }
    let actual = String::from_utf16(&final_path[..length]).map_err(|_| "Invalid source path.")?;
    if !actual.eq_ignore_ascii_case(&pinned_path.to_string_lossy()) {
        return Err("Redirected sources are not allowed.".into());
    }
    Ok(Some(relative))
}

#[cfg(test)]
mod tests {
    use super::relative_source;

    #[test]
    fn source_must_be_a_supported_relative_workspace_file() {
        let root = std::path::Path::new("workspace");
        assert_eq!(relative_source(root, &root.join("nested").join("export.zip"), "conversation").unwrap(), "nested/export.zip");
        assert!(relative_source(root, &root.join("..").join("other.json"), "conversation").is_err());
        assert!(relative_source(root, std::path::Path::new("other/export.json"), "conversation").is_err());
        assert!(relative_source(root, &root.join("export.json"), "markdown").is_err());
        assert!(relative_source(root, &root.join("hidden\u{202e}.json"), "conversation").is_err());
        assert!(relative_source(root, &root.join("notes.md"), "markdown").is_ok());
    }
}

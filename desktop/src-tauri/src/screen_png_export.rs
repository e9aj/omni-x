#[cfg(windows)]
use std::path::PathBuf;

const MAX_PNG_BYTES: usize = 12_000_000;
const MAX_PIXELS: u64 = 2_000_000;

fn crc32(data: &[u8]) -> u32 {
    let mut table = [0u32; 256];
    for (index, item) in table.iter_mut().enumerate() {
        let mut value = index as u32;
        for _ in 0..8 {
            value = if value & 1 != 0 {
                0xedb8_8320 ^ (value >> 1)
            } else {
                value >> 1
            };
        }
        *item = value;
    }
    let mut crc = !0u32;
    for &byte in data {
        crc = table[((crc ^ u32::from(byte)) & 255) as usize] ^ (crc >> 8);
    }
    !crc
}

/// Accept only the metadata-free PNG subset produced by the local canvas.
fn validate_png(bytes: &[u8]) -> Result<(), String> {
    if bytes.len() < 45 || bytes.len() > MAX_PNG_BYTES || !bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        return Err("Invalid or oversized reviewed PNG.".into());
    }
    let mut offset = 8usize;
    let mut header = false;
    let mut image = false;
    while offset < bytes.len() {
        if bytes.len() - offset < 12 {
            return Err("Incomplete PNG chunk.".into());
        }
        let size = u32::from_be_bytes(bytes[offset..offset + 4].try_into().unwrap()) as usize;
        let end = offset
            .checked_add(12)
            .and_then(|n| n.checked_add(size))
            .ok_or("Invalid PNG chunk size.")?;
        if end > bytes.len() {
            return Err("Incomplete PNG chunk.".into());
        }
        let kind = &bytes[offset + 4..offset + 8];
        let data = &bytes[offset + 8..end - 4];
        let checksum = u32::from_be_bytes(bytes[end - 4..end].try_into().unwrap());
        if crc32(&bytes[offset + 4..end - 4]) != checksum {
            return Err("PNG checksum failed.".into());
        }
        match kind {
            b"IHDR" if !header && offset == 8 && size == 13 => {
                let width = u32::from_be_bytes(data[0..4].try_into().unwrap()) as u64;
                let height = u32::from_be_bytes(data[4..8].try_into().unwrap()) as u64;
                if width == 0
                    || height == 0
                    || width * height > MAX_PIXELS
                    || data[8] != 8
                    || !matches!(data[9], 2 | 6)
                    || data[10..13] != [0, 0, 0]
                {
                    return Err("Unsupported reviewed PNG dimensions or format.".into());
                }
                header = true;
            }
            b"IDAT" if header && size > 0 => {
                image = true;
            }
            b"IEND" if header && image && size == 0 && end == bytes.len() => return Ok(()),
            _ => return Err("PNG contains unsupported metadata or chunks.".into()),
        }
        offset = end;
    }
    Err("PNG has no end marker.".into())
}

#[cfg(windows)]
fn choose_png_destination(owner: isize) -> Result<Option<PathBuf>, String> {
    use std::os::windows::ffi::OsStringExt;
    use windows_sys::Win32::UI::Controls::Dialogs::{
        CommDlgExtendedError, GetSaveFileNameW, OFN_EXPLORER, OFN_NOCHANGEDIR,
        OFN_NOREADONLYRETURN, OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    let wide = |text: &str| text.encode_utf16().chain(Some(0)).collect::<Vec<_>>();
    let filter: Vec<u16> = "PNG images\0*.png\0\0".encode_utf16().collect();
    let title = wide("Save reviewed screenshot as a new PNG");
    let extension = wide("png");
    let mut name = vec![0u16; 32768];
    let suggested = wide("omnix-reviewed-screenshot.png");
    name[..suggested.len()].copy_from_slice(&suggested);
    let mut dialog = OPENFILENAMEW::default();
    dialog.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    dialog.hwndOwner = owner as *mut std::ffi::c_void;
    dialog.lpstrFilter = filter.as_ptr();
    dialog.nFilterIndex = 1;
    dialog.lpstrFile = name.as_mut_ptr();
    dialog.nMaxFile = name.len() as u32;
    dialog.lpstrTitle = title.as_ptr();
    dialog.lpstrDefExt = extension.as_ptr();
    dialog.Flags = OFN_EXPLORER | OFN_NOCHANGEDIR | OFN_NOREADONLYRETURN | OFN_PATHMUSTEXIST;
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
fn safe_windows_name(name: &str) -> bool {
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
fn pin_local_destination(path: &std::path::Path) -> Result<(PathBuf, Vec<std::fs::File>), String> {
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
    let (filename, directories) = names.split_last().ok_or("Choose a new .png file.")?;
    if !std::path::Path::new(filename)
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case("png"))
    {
        return Err("Choose a new .png file.".into());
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
pub fn save_new_png(bytes: &[u8], owner: isize) -> Result<bool, String> {
    use std::io::Write;
    use std::os::windows::fs::OpenOptionsExt;
    use windows_sys::Win32::Storage::FileSystem::FILE_FLAG_OPEN_REPARSE_POINT;
    validate_png(bytes)?;
    let Some(path) = choose_png_destination(owner)? else {
        return Ok(false);
    };
    let (path, _pinned_directories) = pin_local_destination(&path)?;
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .share_mode(0)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .create_new(true)
        .open(path)
        .map_err(|_| "The new file could not be created. Choose an unused local filename.")?;
    file.write_all(bytes)
        .and_then(|_| file.sync_all())
        .map_err(|_| "Writing failed. The selected new file may be incomplete.")?;
    Ok(true)
}

#[cfg(not(windows))]
pub fn save_new_png(bytes: &[u8], _owner: isize) -> Result<bool, String> {
    validate_png(bytes)?;
    Err("Native screenshot export is available on Windows.".into())
}

#[tauri::command]
pub fn save_reviewed_screen_png(
    window: tauri::WebviewWindow,
    request: tauri::ipc::Request<'_>,
) -> Result<bool, String> {
    let tauri::ipc::InvokeBody::Raw(bytes) = request.body() else {
        return Err("Reviewed PNG bytes are required.".into());
    };
    #[cfg(windows)]
    let owner = window
        .hwnd()
        .map_err(|_| "The desktop window is unavailable.")?
        .0 as isize;
    #[cfg(not(windows))]
    let owner = {
        let _ = window;
        0
    };
    save_new_png(bytes, owner)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn windows_names_exclude_devices_streams_and_aliases() {
        for name in [
            "CON.png",
            "nul",
            "COM¹.png",
            "lpt9.png",
            "CONOUT$",
            "a.png:stream",
            "a:stream.png",
            "name.",
            "name ",
            "a\u{1f}b",
        ] {
            assert!(!safe_windows_name(name), "{name}");
        }
        assert!(safe_windows_name("reviewed screenshot.png"));
        assert!(safe_windows_name("COM10.png"));
    }
    #[cfg(windows)]
    #[test]
    fn pinned_local_directory_blocks_rename_and_create_never_overwrites() {
        use std::os::windows::fs::OpenOptionsExt;
        use windows_sys::Win32::Storage::FileSystem::FILE_FLAG_OPEN_REPARSE_POINT;
        let dir = std::env::temp_dir().join(format!(
            "omnix-png-pin-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&dir).unwrap();
        let moved = dir.with_extension("moved");
        let (path, pins) = pin_local_destination(&dir.join("review.png")).unwrap();
        assert!(std::fs::rename(&dir, &moved).is_err());
        let file = std::fs::OpenOptions::new()
            .write(true)
            .share_mode(0)
            .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
            .create_new(true)
            .open(&path)
            .unwrap();
        drop(file);
        assert!(std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)
            .is_err());
        drop(pins);
        std::fs::remove_file(dir.join("review.png")).unwrap();
        std::fs::remove_dir(&dir).unwrap();
    }
    fn chunk(kind: &[u8; 4], data: &[u8]) -> Vec<u8> {
        let mut result = Vec::new();
        result.extend_from_slice(&(data.len() as u32).to_be_bytes());
        result.extend_from_slice(kind);
        result.extend_from_slice(data);
        result.extend_from_slice(&crc32(&result[4..]).to_be_bytes());
        result
    }
    fn fixture(width: u32, height: u32) -> Vec<u8> {
        let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
        let mut header = Vec::new();
        header.extend_from_slice(&width.to_be_bytes());
        header.extend_from_slice(&height.to_be_bytes());
        header.extend_from_slice(&[8, 6, 0, 0, 0]);
        png.extend(chunk(b"IHDR", &header));
        png.extend(chunk(b"IDAT", &[0x78, 0x9c, 0]));
        png.extend(chunk(b"IEND", &[]));
        png
    }
    #[test]
    fn png_requires_bounded_metadata_free_structure_and_checksums() {
        let valid = fixture(1, 1);
        assert!(validate_png(&valid).is_ok());
        assert!(validate_png(&fixture(2001, 1000)).is_err());
        assert!(validate_png(&fixture(0, 1)).is_err());
        let mut corrupted = valid.clone();
        corrupted[20] ^= 1;
        assert!(validate_png(&corrupted).is_err());
        let mut metadata = valid.clone();
        metadata.splice(33..33, chunk(b"tEXt", b"private"));
        assert!(validate_png(&metadata).is_err());
        let mut trailing = valid.clone();
        trailing.push(0);
        assert!(validate_png(&trailing).is_err());
        assert!(validate_png(&valid[..valid.len() - 1]).is_err());
    }
}

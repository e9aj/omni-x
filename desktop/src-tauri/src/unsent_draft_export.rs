//! Explicit, new-file-only export of a reviewed unsent text draft.

fn validate_draft(text: &str) -> Result<&[u8], String> {
    if text.trim().is_empty()
        || text.encode_utf16().count() > 100_000
        || text.chars().any(|c| (c.is_control() && !matches!(c, '\n' | '\r' | '\t')) || c == '\u{7f}')
    {
        return Err("The unsent draft is empty, too long or contains unsupported control characters.".into());
    }
    Ok(text.as_bytes())
}

#[tauri::command]
pub fn save_unsent_chat_draft(window: tauri::WebviewWindow, text: String) -> Result<bool, String> {
    let bytes = validate_draft(&text)?;
    #[cfg(windows)]
    {
        use crate::local_file_export::{choose_local_destination, write_new_local_file};
        let owner = window.hwnd().map_err(|_| "The desktop window is unavailable.")?.0 as isize;
        let Some(path) = choose_local_destination(owner, "Save reviewed unsent Chat text as a new plaintext file",
            "Text files\0*.txt\0\0", "txt", "omnix-unsent-draft.txt")? else {
            return Ok(false);
        };
        write_new_local_file(bytes, &path, "txt")?;
        Ok(true)
    }
    #[cfg(not(windows))]
    {
        let _ = (window, bytes);
        Err("Native draft export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_draft;

    #[test]
    fn preserves_exact_text_and_rejects_invalid_drafts() {
        let text = "  Example α\r\nsecond\tline  ";
        assert_eq!(validate_draft(text).unwrap(), text.as_bytes());
        for invalid in ["", " \n", "bad\0text", "bad\u{7f}text", "bad\u{0085}text"] {
            assert!(validate_draft(invalid).is_err());
        }
        assert!(validate_draft(&"x".repeat(100_001)).is_err());
        assert!(validate_draft(&"😀".repeat(50_001)).is_err());
    }
}

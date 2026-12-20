//! Explicit new-file-only export of a reviewed migration note.

fn validate_markdown(text: &str) -> Result<&[u8], String> {
    if text.trim().is_empty()
        || text.encode_utf16().count() > 500_000
        || text.len() > 2_000_000
        || text
            .chars()
            .any(|c| c.is_control() && !matches!(c, '\n' | '\r' | '\t'))
    {
        return Err(
            "The reviewed Markdown is empty, too long or contains unsupported control characters."
                .into(),
        );
    }
    Ok(text.as_bytes())
}

#[tauri::command]
pub async fn save_reviewed_migration_markdown(
    window: tauri::WebviewWindow,
    text: String,
) -> Result<bool, String> {
    let bytes = validate_markdown(&text)?;
    #[cfg(windows)]
    {
        use crate::local_file_export::save_local_export;
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        save_local_export(
            bytes.to_vec(),
            owner,
            "Save reviewed migration note as a new plaintext file",
            "Markdown files\0*.md\0\0",
            "md",
            "omnix-reviewed-conversation.md",
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = (window, bytes);
        Err("Native Markdown export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_markdown;

    #[test]
    fn preserves_exact_bytes_and_rejects_invalid_content() {
        let text = "# Example α\r\n\n  text\tend  ";
        assert_eq!(validate_markdown(text).unwrap(), text.as_bytes());
        for invalid in ["", " \n", "bad\0text", "bad\u{7f}text", "bad\u{0085}text"] {
            assert!(validate_markdown(invalid).is_err());
        }
        assert!(validate_markdown(&"x".repeat(500_001)).is_err());
        assert!(validate_markdown(&"😀".repeat(250_001)).is_err());
    }
}

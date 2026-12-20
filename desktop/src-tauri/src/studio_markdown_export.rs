//! Create-only native export of reviewed local Studio Markdown.

#[derive(serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum StudioMarkdownKind {
    Draft,
    Checklist,
    Matrix,
}

fn validate_markdown(text: &str) -> Result<&[u8], String> {
    if text.trim().is_empty()
        || text.encode_utf16().count() > 100_000
        || text.len() > 400_000
        || text
            .chars()
            .any(|c| c.is_control() && !matches!(c, '\n' | '\r' | '\t'))
    {
        return Err(
            "The reviewed Studio Markdown is invalid or exceeds the supported limit.".into(),
        );
    }
    Ok(text.as_bytes())
}

#[tauri::command]
pub async fn save_reviewed_studio_markdown(
    window: tauri::WebviewWindow,
    kind: StudioMarkdownKind,
    text: String,
) -> Result<bool, String> {
    let bytes = validate_markdown(&text)?;
    #[cfg(windows)]
    {
        let suggested = match kind {
            StudioMarkdownKind::Draft => "omnix-studio-draft.md",
            StudioMarkdownKind::Checklist => "omnix-studio-checklist.md",
            StudioMarkdownKind::Matrix => "omnix-studio-matrix.md",
        };
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        crate::local_file_export::save_local_export(
            bytes.to_vec(),
            owner,
            "Save reviewed Studio Markdown as a new plaintext file",
            "Markdown files\0*.md\0\0",
            "md",
            suggested,
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = (window, kind, bytes);
        Err("Native Studio Markdown export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_markdown;

    #[test]
    fn preserves_exact_text_and_bounds_utf16_and_controls() {
        let text = "# Draft α\r\n\n  text\tend  ";
        assert_eq!(validate_markdown(text).unwrap(), text.as_bytes());
        for invalid in ["", " \n", "bad\0text", "bad\u{7f}text", "bad\u{85}text"] {
            assert!(validate_markdown(invalid).is_err());
        }
        assert!(validate_markdown(&"x".repeat(100_001)).is_err());
        assert!(validate_markdown(&"😀".repeat(50_001)).is_err());
        assert!(validate_markdown(&"😀".repeat(50_000)).is_ok());
    }
}

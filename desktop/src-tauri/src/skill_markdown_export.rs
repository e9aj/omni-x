//! New-file-only export of a reviewed, instruction-only skill.

fn validate_skill<'a>(name: &str, text: &'a str) -> Result<&'a [u8], String> {
    let invalid =
        || "The reviewed SKILL.md is invalid or exceeds the supported limits.".to_string();
    if name.is_empty()
        || name.len() > 64
        || !name
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
        || name.split('-').any(str::is_empty)
        || text.len() > 20_000
        || text
            .chars()
            .any(|c| c.is_control() && !matches!(c, '\n' | '\r' | '\t'))
    {
        return Err(invalid());
    }
    let mut lines = text.splitn(5, '\n');
    fn line(s: &str) -> &str {
        s.strip_suffix('\r').unwrap_or(s)
    }
    if lines.next().map(line) != Some("---") {
        return Err(invalid());
    }
    let name_line = lines.next().map(line).ok_or_else(invalid)?;
    let description_line = lines.next().map(line).ok_or_else(invalid)?;
    if name_line.strip_prefix("name: ") != Some(name) {
        return Err(invalid());
    }
    let description = description_line
        .strip_prefix("description: ")
        .ok_or_else(invalid)?;
    if description.trim().is_empty()
        || description.encode_utf16().count() > 200
        || description.chars().any(char::is_control)
        || lines.next().map(line) != Some("---")
    {
        return Err(invalid());
    }
    let remainder = lines.next().ok_or_else(invalid)?;
    let body = remainder
        .strip_prefix('\n')
        .or_else(|| remainder.strip_prefix("\r\n"))
        .ok_or_else(invalid)?;
    let instructions = body.trim();
    if instructions.is_empty() || instructions.encode_utf16().count() > 15_000 {
        return Err(invalid());
    }
    // Mirror the portable review's rejection of authority declarations.
    for line in text.split(['\n', '\r', '\u{2028}', '\u{2029}']) {
        if let Some((key, _)) = line.trim_start().split_once(':') {
            if [
                "permissions",
                "credentials",
                "api_keys",
                "dependencies",
                "requires",
            ]
            .iter()
            .any(|field| key.trim_end().eq_ignore_ascii_case(field))
            {
                return Err(invalid());
            }
        }
    }
    Ok(text.as_bytes())
}

#[tauri::command]
pub async fn save_reviewed_skill_markdown(
    window: tauri::WebviewWindow,
    name: String,
    text: String,
) -> Result<bool, String> {
    let bytes = validate_skill(&name, &text)?;
    #[cfg(windows)]
    {
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        crate::local_file_export::save_local_export(
            bytes.to_vec(),
            owner,
            "Save reviewed SKILL.md as a new plaintext file",
            "Markdown files\0*.md\0\0",
            "md",
            "SKILL.md",
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = (window, bytes);
        Err("Native skill export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_skill;

    #[test]
    fn accepts_exact_instruction_bytes_and_crlf() {
        let text =
            "---\r\nname: notes-review\r\ndescription: Review notes\r\n---\r\n\r\nRead α.\r\n";
        assert_eq!(
            validate_skill("notes-review", text).unwrap(),
            text.as_bytes()
        );
    }

    #[test]
    fn rejects_authority_metadata_invalid_names_and_oversized_content() {
        let valid = "---\nname: notes-review\ndescription: Review notes\n---\n\nRead notes.\n";
        assert!(validate_skill("different", valid).is_err());
        assert!(validate_skill("../notes", valid).is_err());
        for key in [
            "permissions",
            "Credentials",
            "api_keys",
            "dependencies",
            "requires",
        ] {
            assert!(validate_skill("notes-review", &format!("{valid}{key}: value\n")).is_err());
        }
        for bad in [
            valid.replace("Read notes.", ""),
            valid.replace("Read notes.", "bad\0text"),
            valid.replace("description: Review notes", "permissions: write"),
            format!("{valid}{}", "😀".repeat(7501)),
            format!("{valid}{}", "x".repeat(20_000)),
        ] {
            assert!(validate_skill("notes-review", &bad).is_err());
        }
    }
}

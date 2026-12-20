//! Native, create-only export of a reviewed selected-findings report.

fn valid_id(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(index, byte)| {
            if matches!(index, 8 | 13 | 18 | 23) {
                byte == b'-'
            } else {
                byte.is_ascii_hexdigit()
            }
        })
        && matches!(value.as_bytes()[14], b'1'..=b'8')
        && matches!(
            value.as_bytes()[19].to_ascii_lowercase(),
            b'8' | b'9' | b'a' | b'b'
        )
}

fn validate_report(text: &str) -> Result<&[u8], String> {
    let invalid = || "The reviewed Guardian report is invalid.".to_string();
    if text.len() > 1_048_576
        || text
            .chars()
            .any(|c| c.is_control() && !matches!(c, '\n' | '\t'))
        || crate::reviewed_json_export::credential_marker(text)
        || text
            .chars()
            .any(|c| matches!(c, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}'))
    {
        return Err(invalid());
    }
    let mut lines = text.lines();
    if lines.next() != Some("# OMNI-X selected Guardian findings")
        || lines.next() != Some("")
        || lines.next() != Some("Selected saved records only. Assessment and remediation statements are owner-recorded and are not independently verified.")
        || lines.next() != Some("")
    {
        return Err(invalid());
    }
    let id = lines
        .next()
        .and_then(|line| line.strip_prefix("Assessment: "))
        .ok_or_else(invalid)?;
    let revision = lines
        .next()
        .and_then(|line| line.strip_prefix("Saved revision: "))
        .ok_or_else(invalid)?;
    let count = lines
        .next()
        .and_then(|line| line.strip_prefix("Selected findings: "))
        .and_then(|value| value.parse::<u8>().ok())
        .ok_or_else(invalid)?;
    let fields = lines
        .next()
        .and_then(|line| line.strip_prefix("Optional fields: "))
        .ok_or_else(invalid)?;
    let mut seen = std::collections::HashSet::new();
    if !valid_id(id)
        || !revision.parse::<f64>().is_ok_and(f64::is_finite)
        || !(1..=20).contains(&count)
        || (fields != "none"
            && !fields.split(", ").all(|field| {
                matches!(
                    field,
                    "title" | "guidance" | "target" | "plan" | "decisions"
                ) && seen.insert(field)
            }))
    {
        return Err(invalid());
    }
    let mut findings = std::collections::HashSet::new();
    let mut fence: Option<String> = None;
    for line in lines {
        if let Some(end) = &fence {
            if line == end {
                fence = None;
            }
            continue;
        }
        if let Some(marker) = line.strip_suffix("text") {
            if marker.len() >= 3 && marker.bytes().all(|byte| byte == b'~') {
                if marker.len() > 65 {
                    return Err(invalid());
                }
                fence = Some(marker.to_string());
                continue;
            }
        }
        if let Some(finding) = line.strip_prefix("## Finding ") {
            if !valid_id(finding) || !findings.insert(finding.to_ascii_lowercase()) {
                return Err(invalid());
            }
        }
    }
    if fence.is_some() || findings.len() != usize::from(count) {
        return Err(invalid());
    }
    Ok(text.as_bytes())
}

#[tauri::command]
pub async fn save_reviewed_guardian_markdown(
    window: tauri::WebviewWindow,
    text: String,
) -> Result<bool, String> {
    let bytes = validate_report(&text)?;
    #[cfg(windows)]
    {
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        crate::local_file_export::save_local_export(
            bytes.to_vec(),
            owner,
            "Save reviewed Guardian report as a new plaintext file",
            "Markdown files\0*.md\0\0",
            "md",
            "omnix-selected-guardian-findings.md",
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = (window, bytes);
        Err("Native Guardian report export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_report;

    fn sample() -> String {
        "# OMNI-X selected Guardian findings\n\nSelected saved records only. Assessment and remediation statements are owner-recorded and are not independently verified.\n\nAssessment: 12345678-1234-4234-8234-123456789abc\nSaved revision: 123\nSelected findings: 1\nOptional fields: title, guidance\n\n## Finding 12345678-1234-4234-8234-123456789def\n\nSeverity: high\nState: triaged\n".into()
    }

    #[test]
    fn preserves_reviewed_bytes() {
        let text = sample();
        assert_eq!(validate_report(&text).unwrap(), text.as_bytes());
    }

    #[test]
    fn rejects_invalid_envelopes_and_credentials() {
        let text = sample();
        for bad in [
            text.replace("Selected findings: 1", "Selected findings: 21"),
            text.replace("Selected findings: 1", "Selected findings: 2"),
            text.replace("title, guidance", "title, title"),
            text.replace("12345678-1234-4234-8234-123456789abc", "../outside"),
            format!("{text}password=synthetic-value"),
            format!("{text}\u{202e}"),
            format!("{text}~~~text\nunclosed\n"),
            format!("{text}{}", "x".repeat(1_048_576)),
        ] {
            assert!(validate_report(&bad).is_err());
        }
    }
}

//! Save only bounded, recognised local meeting exports to a new user-selected file.
use serde::Deserialize;
use std::collections::HashSet;

#[derive(Deserialize)]
#[serde(tag = "format", deny_unknown_fields)]
enum MeetingExport {
    #[serde(rename = "omnix-local-voice-transcript-v1")]
    Transcript {
        status: String,
        title: String,
        transcript: String,
    },
    #[serde(rename = "omnix-reviewed-meeting-minutes-v1")]
    Minutes {
        status: String,
        title: String,
        items: Vec<Minute>,
    },
    #[serde(rename = "omnix-reviewed-meeting-actions-v1")]
    Actions {
        status: String,
        actions: Vec<Action>,
    },
    #[serde(rename = "omnix-meeting-follow-up-v1")]
    FollowUp {
        status: String,
        as_of: String,
        actions: Vec<Action>,
        statuses: Vec<Status>,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Minute {
    kind: String,
    source_line: u32,
    text: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Action {
    action: String,
    owner: Option<String>,
    due: Option<String>,
    source_line: u32,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Status {
    line: u32,
    state: String,
}

fn text(value: &str, max: usize, multiline: bool) -> bool {
    !value.trim().is_empty() && value.encode_utf16().count() <= max && value.chars().all(|c| {
        (!c.is_control() || (multiline && matches!(c, '\n' | '\r' | '\t')))
            && !matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}')
    })
}

fn date(value: &str) -> bool {
    let b = value.as_bytes();
    if b.len() != 10
        || b[4] != b'-'
        || b[7] != b'-'
        || !b
            .iter()
            .enumerate()
            .all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit())
    {
        return false;
    }
    let year = value[..4].parse::<u32>().unwrap_or(0);
    let month = value[5..7].parse::<usize>().unwrap_or(0);
    let day = value[8..].parse::<u32>().unwrap_or(0);
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days = [
        0,
        31,
        if leap { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ];
    year >= 1900 && month <= 12 && day > 0 && day <= days[month]
}

fn line(line: u32, seen: &mut HashSet<u32>) -> bool {
    (1..=20_001).contains(&line) && seen.insert(line)
}

fn actions(items: &[Action]) -> bool {
    let mut seen = HashSet::new();
    (1..=12).contains(&items.len())
        && items.iter().all(|a| {
            line(a.source_line, &mut seen)
                && text(&a.action, 500, false)
                && a.owner.as_ref().is_none_or(|v| text(v, 100, false))
                && a.due.as_ref().is_none_or(|v| date(v))
        })
}

fn validate(raw: &str) -> Result<(&'static str, &'static str), String> {
    if raw.len() > 128 * 1024 {
        return Err("Meeting JSON exceeds the local limit.".into());
    }
    let document: MeetingExport = serde_json::from_str(raw).map_err(|_| "Invalid meeting JSON.")?;
    let result = match document {
        MeetingExport::Transcript {
            status,
            title,
            transcript,
        } if status == "untrusted-local-text"
            && text(&title, 100, false)
            && text(&transcript, 20_000, true) =>
        {
            (
                "Save reviewed voice transcript as a new JSON",
                "omnix-voice-transcript.json",
            )
        }
        MeetingExport::Minutes {
            status,
            title,
            items,
        } if status == "owner-reviewed-unverified"
            && text(&title, 100, false)
            && (1..=36).contains(&items.len())
            && {
                let mut seen = HashSet::new();
                items.iter().all(|i| {
                    matches!(i.kind.as_str(), "decision" | "action" | "question")
                        && line(i.source_line, &mut seen)
                        && text(&i.text, 500, false)
                })
            } =>
        {
            (
                "Save reviewed meeting minutes as a new JSON",
                "omnix-meeting-minutes.json",
            )
        }
        MeetingExport::Actions {
            status,
            actions: items,
        } if status == "owner-reviewed-unverified" && actions(&items) => (
            "Save reviewed meeting actions as a new JSON",
            "omnix-meeting-actions.json",
        ),
        MeetingExport::FollowUp {
            status,
            as_of,
            actions: items,
            statuses,
        } if status == "owner-reported-unverified"
            && date(&as_of)
            && actions(&items)
            && statuses.len() == items.len()
            && statuses.iter().zip(items.iter()).all(|(s, a)| {
                s.line == a.source_line
                    && matches!(s.state.as_str(), "open" | "blocked" | "done" | "unknown")
            }) =>
        {
            (
                "Save reviewed meeting follow-up as a new JSON",
                "omnix-meeting-follow-up.json",
            )
        }
        _ => return Err("Unsupported meeting JSON fields.".into()),
    };
    Ok(result)
}

#[tauri::command]
pub async fn save_reviewed_meeting_json(
    window: tauri::WebviewWindow,
    json: String,
) -> Result<bool, String> {
    let (title, filename) = validate(&json)?;
    #[cfg(windows)]
    {
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        crate::local_file_export::save_local_export(
            json.into_bytes(),
            owner,
            title,
            "JSON files\0*.json\0\0",
            "json",
            filename,
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = (window, title, filename);
        Err("Native meeting export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn accepts_only_bounded_supported_exports() {
        let action = json!({"action":"Review", "owner":null, "due":"2028-02-29", "source_line":1});
        let cases = [
            json!({"format":"omnix-local-voice-transcript-v1","status":"untrusted-local-text","title":"Example","transcript":"Action: Review\n"}),
            json!({"format":"omnix-reviewed-meeting-minutes-v1","status":"owner-reviewed-unverified","title":"Example","items":[{"kind":"action","source_line":1,"text":"Review"}]}),
            json!({"format":"omnix-reviewed-meeting-actions-v1","status":"owner-reviewed-unverified","actions":[action.clone()]}),
            json!({"format":"omnix-meeting-follow-up-v1","status":"owner-reported-unverified","as_of":"2028-02-29","actions":[action],"statuses":[{"line":1,"state":"open"}]}),
        ];
        for valid in cases {
            assert!(validate(&valid.to_string()).is_ok());
            let mut extra = valid.clone();
            extra["path"] = json!("elsewhere");
            assert!(validate(&extra.to_string()).is_err());
            let mut status = valid;
            status["status"] = json!("verified");
            assert!(validate(&status.to_string()).is_err());
        }
        assert!(validate(&" ".repeat(128 * 1024 + 1)).is_err());
        assert!(!date("2027-02-29"));
        assert!(!date("2028-00-01"));
        assert!(!text("bad\u{202e}text", 100, false));
    }
}

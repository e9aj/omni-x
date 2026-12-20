//! Bounded local exports for reviewed, recognised JSON documents.
use serde::Deserialize;
use std::collections::HashSet;

#[derive(Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ReviewKind {
    GoalOutline,
    Diagnostics,
    ScreenCheckpoint,
    BackupPlan,
    MigrationPlan,
}

#[derive(Deserialize)]
#[serde(tag = "format", deny_unknown_fields)]
enum Document {
    #[serde(rename = "omnix-goal-outline-v1")]
    Goal {
        objective: String,
        criteria: Vec<String>,
    },
    #[serde(rename = "omnix-diagnostics-v2")]
    Diagnostics {
        version: Option<String>,
        database_check: Option<String>,
        captured_at: Option<f64>,
        queued_jobs: Option<u64>,
        running_jobs: Option<u64>,
        active_goals: Option<u64>,
        queue_items_needing_review: Option<u64>,
    },
    #[serde(rename = "omnix-screen-text-checkpoint")]
    Screen {
        version: u8,
        text: String,
        sha256: String,
    },
    #[serde(rename = "omnix-backup-note-plan-v1")]
    Backup { items: Vec<BackupItem> },
    #[serde(rename = "omnix-migration-selection")]
    Migration {
        version: u8,
        plan: MigrationPlan,
        sha256: String,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct BackupItem {
    note: BackupNote,
    destination: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct BackupNote {
    path: String,
    sha256: String,
    bytes: u64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MigrationPlan {
    version: u8,
    source_sha256: String,
    folder: String,
    positions: Vec<u32>,
}

fn digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn text(s: &str, limit: usize, multiline: bool) -> bool {
    !s.trim().is_empty() && s.encode_utf16().count() <= limit
        && s.chars().all(|c| {
            (!c.is_control() || (multiline && matches!(c, '\n' | '\r' | '\t')))
                && !matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}')
        })
}

fn credential_marker(s: &str) -> bool {
    let lower = s.to_ascii_lowercase();
    let boundary = |at: usize| {
        at == 0
            || !lower.as_bytes()[at - 1].is_ascii_alphanumeric() && lower.as_bytes()[at - 1] != b'_'
    };
    let fields = [
        "api_key",
        "api-key",
        "apikey",
        "access_token",
        "access-token",
        "refresh_token",
        "client_secret",
        "client-secret",
        "password",
    ];
    fields.iter().any(|key| {
        lower.match_indices(key).any(|(at, _)| {
            let rest = lower[at + key.len()..].trim_start();
            boundary(at) && (rest.starts_with('=') || rest.starts_with(':'))
        })
    }) || [
        ("sk-", 16),
        ("ghp_", 20),
        ("gho_", 20),
        ("ghs_", 20),
        ("ghu_", 20),
        ("ghr_", 20),
    ]
    .iter()
    .any(|(prefix, minimum)| {
        lower.match_indices(prefix).any(|(at, _)| {
            boundary(at)
                && lower[at + prefix.len()..]
                    .bytes()
                    .take_while(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
                    .count()
                    >= *minimum
        })
    }) || lower.match_indices("bearer").any(|(at, _)| {
        let rest = &lower[at + 6..];
        boundary(at)
            && rest.starts_with(char::is_whitespace)
            && rest
                .trim_start()
                .bytes()
                .take_while(|c| c.is_ascii_alphanumeric() || b"._~+/-".contains(c))
                .count()
                >= 12
    })
}

fn relative_path(s: &str) -> bool {
    text(s, 400, false)
        && s == s.trim()
        && !s.contains(['\\', '<', '>', ':', '"', '|', '?', '*'])
        && s.split('/').all(|part| {
            !part.is_empty() && part != "." && part != ".." && !part.ends_with(['.', ' '])
        })
}

fn folder(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 360
        && s.split('/').all(|p| {
            !p.is_empty()
                && p.bytes()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
        })
}

fn validate(kind: ReviewKind, raw: &str) -> Result<(&'static str, &'static str), String> {
    let limit = match kind {
        ReviewKind::GoalOutline => 64 * 1024,
        ReviewKind::ScreenCheckpoint => 100_000,
        ReviewKind::BackupPlan => 16_384,
        ReviewKind::Diagnostics | ReviewKind::MigrationPlan => 4096,
    };
    if raw.is_empty() || raw.len() > limit {
        return Err("The reviewed JSON exceeds its local limit.".into());
    }
    let document: Document = serde_json::from_str(raw).map_err(|_| "Invalid reviewed JSON.")?;
    let result = match (kind, document) {
        (
            ReviewKind::GoalOutline,
            Document::Goal {
                objective,
                criteria,
            },
        ) if text(&objective, 3000, true)
            && !credential_marker(&objective)
            && (1..=10).contains(&criteria.len())
            && criteria
                .iter()
                .all(|s| text(s, 500, false) && !credential_marker(s))
            && criteria
                .iter()
                .map(|s| s.trim().to_lowercase())
                .collect::<HashSet<_>>()
                .len()
                == criteria.len() =>
        {
            (
                "Save reviewed goal outline as a new JSON",
                "omnix-goal-outline.json",
            )
        }
        (
            ReviewKind::Diagnostics,
            Document::Diagnostics {
                version,
                database_check,
                captured_at,
                queued_jobs,
                running_jobs,
                active_goals,
                queue_items_needing_review,
            },
        ) if [
            version.is_some(),
            database_check.is_some(),
            captured_at.is_some(),
            queued_jobs.is_some(),
            running_jobs.is_some(),
            active_goals.is_some(),
            queue_items_needing_review.is_some(),
        ]
        .contains(&true)
            && version.as_ref().is_none_or(|v| {
                text(v, 64, false)
                    && v.bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b".+-".contains(&c))
            })
            && database_check
                .as_ref()
                .is_none_or(|v| matches!(v.as_str(), "passed" | "failed" | "unavailable"))
            && captured_at.is_none_or(|v| v.is_finite() && v > 0.0 && v <= 253402300799.0)
            && [
                queued_jobs,
                running_jobs,
                active_goals,
                queue_items_needing_review,
            ]
            .iter()
            .all(|v| v.is_none_or(|n| n <= 9_007_199_254_740_991)) =>
        {
            (
                "Save reviewed diagnostics as a new JSON",
                "omnix-diagnostics.json",
            )
        }
        (
            ReviewKind::ScreenCheckpoint,
            Document::Screen {
                version: 1,
                text: content,
                sha256,
            },
        ) if text(&content, 20_000, true) && !credential_marker(&content) && digest(&sha256) => (
            "Save reviewed screenshot text checkpoint as a new JSON",
            "omnix-screen-text-checkpoint.json",
        ),
        (ReviewKind::BackupPlan, Document::Backup { items })
            if (1..=10).contains(&items.len())
                && items.iter().all(|item| {
                    relative_path(&item.note.path)
                        && digest(&item.note.sha256)
                        && item.note.bytes <= 500_000
                        && relative_path(&item.destination)
                        && item.destination.to_ascii_lowercase().ends_with(".md")
                })
                && items
                    .iter()
                    .map(|i| &i.note.path)
                    .collect::<HashSet<_>>()
                    .len()
                    == items.len()
                && items
                    .iter()
                    .map(|i| i.destination.to_lowercase())
                    .collect::<HashSet<_>>()
                    .len()
                    == items.len() =>
        {
            (
                "Save reviewed backup plan as a new JSON",
                "omnix-backup-note-plan.json",
            )
        }
        (
            ReviewKind::MigrationPlan,
            Document::Migration {
                version: 1,
                plan,
                sha256,
            },
        ) if digest(&sha256)
            && plan.version == 1
            && digest(&plan.source_sha256)
            && folder(&plan.folder)
            && (1..=10).contains(&plan.positions.len())
            && plan.positions.iter().all(|p| *p < 10_000)
            && plan.positions.windows(2).all(|p| p[0] < p[1]) =>
        {
            (
                "Save reviewed migration plan as a new JSON",
                "omnix-migration-selection.json",
            )
        }
        _ => return Err("Unsupported reviewed JSON fields.".into()),
    };
    Ok(result)
}

#[tauri::command]
pub async fn save_reviewed_json(
    window: tauri::WebviewWindow,
    kind: ReviewKind,
    json: String,
) -> Result<bool, String> {
    let (title, filename) = validate(kind, &json)?;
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
        Err("Native reviewed JSON export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn accepts_recognised_documents_and_rejects_wrong_kinds_and_extra_fields() {
        let cases = [
            (
                "goal-outline",
                json!({"format":"omnix-goal-outline-v1","objective":"Review","criteria":["Verify"]}),
            ),
            (
                "diagnostics",
                json!({"format":"omnix-diagnostics-v2","database_check":"passed","queued_jobs":0}),
            ),
            (
                "screen-checkpoint",
                json!({"format":"omnix-screen-text-checkpoint","version":1,"text":"Example","sha256":"a".repeat(64)}),
            ),
            (
                "backup-plan",
                json!({"format":"omnix-backup-note-plan-v1","items":[{"note":{"path":"note.md","sha256":"a".repeat(64),"bytes":12},"destination":"review/note.md"}]}),
            ),
            (
                "migration-plan",
                json!({"format":"omnix-migration-selection","version":1,"plan":{"version":1,"source_sha256":"a".repeat(64),"folder":"review","positions":[0,2]},"sha256":"b".repeat(64)}),
            ),
        ];
        for (kind, value) in cases {
            let parse_kind = || serde_json::from_value::<ReviewKind>(json!(kind)).unwrap();
            assert!(validate(parse_kind(), &value.to_string()).is_ok(), "{kind}");
            let mut extra = value.clone();
            extra["path"] = json!("elsewhere");
            assert!(validate(parse_kind(), &extra.to_string()).is_err());
            assert!(validate(parse_kind(), &"x".repeat(100_001)).is_err());
        }
        assert!(validate(
            ReviewKind::Diagnostics,
            r#"{"format":"omnix-goal-outline-v1","objective":"Review","criteria":["Verify"]}"#
        )
        .is_err());
    }

    #[test]
    fn rejects_credentials_traversal_and_invalid_positions() {
        assert!(validate(ReviewKind::GoalOutline, r#"{"format":"omnix-goal-outline-v1","objective":"password=example","criteria":["Verify"]}"#).is_err());
        assert!(!credential_marker(
            "Review task-planning and bearer of news"
        ));
        assert!(credential_marker("sk-abcdefghijklmnop1234"));
        assert!(!relative_path("../outside.md"));
        assert!(!folder("a/../b"));
        let plan = json!({"format":"omnix-migration-selection","version":1,"plan":{"version":1,"source_sha256":"a".repeat(64),"folder":"review","positions":[2,1]},"sha256":"b".repeat(64)});
        assert!(validate(ReviewKind::MigrationPlan, &plan.to_string()).is_err());
    }
}

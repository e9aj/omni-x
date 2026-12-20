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
    MigrationBatchReceipt,
    MigrationPassagePlan,
    MigrationCoverage,
    ScreenPngReceipt,
    ScreenRegionReceipt,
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
    #[serde(rename = "omnix-migration-batch-receipt")]
    MigrationBatch {
        version: u8,
        plan: MigrationBatchPlan,
        sha256: String,
    },
    #[serde(rename = "omnix-migration-passage-plan")]
    MigrationPassage {
        version: u8,
        plan: MigrationPassagePlan,
        sha256: String,
    },
    #[serde(rename = "omnix-migration-coverage-v1")]
    MigrationCoverage {
        source_sha256: String,
        source_rows: u32,
        supported: u32,
        skipped: u32,
        reason_filter: String,
        rows: Vec<CoverageRow>,
    },
    #[serde(rename = "omnix-screen-png-receipt")]
    ScreenPng {
        version: u8,
        sha256: String,
        bytes: u64,
        width: u32,
        height: u32,
    },
    #[serde(rename = "omnix-screen-png-region-review")]
    ScreenRegions {
        version: u8,
        png: ScreenPng,
        regions: Vec<ScreenRegion>,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CoverageRow {
    source_row: u32,
    reason: String,
}

fn coverage_reason(s: &str) -> bool {
    matches!(s, "invalid_row" | "unsupported_structure" | "ambiguous_branch" | "no_visible_text")
}

fn valid_coverage(hash: &str, total: u32, supported: u32, skipped: u32, filter: &str, rows: &[CoverageRow]) -> bool {
    digest(hash) && total <= 10_000 && supported.checked_add(skipped) == Some(total)
        && (filter == "all" || coverage_reason(filter)) && rows.len() <= skipped as usize
        && (filter != "all" || rows.len() == skipped as usize)
        && rows.iter().all(|row| row.source_row > 0 && row.source_row <= total
            && coverage_reason(&row.reason) && (filter == "all" || row.reason == filter))
        && rows.windows(2).all(|pair| pair[0].source_row < pair[1].source_row)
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

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MigrationBatchPlan {
    source_sha256: String,
    entries: Vec<MigrationBatchEntry>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MigrationBatchEntry {
    path: String,
    position: u32,
    content_sha256: String,
    message_count: u32,
    #[serde(rename = "import_truncated")]
    _import_truncated: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MigrationPassagePlan {
    source_sha256: String,
    position: u32,
    note_sha256: String,
    pages: Vec<PassagePage>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PassagePage {
    offset: u32,
    passages: Vec<Passage>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Passage {
    index: u32,
    start: u32,
    end: u32,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ScreenPng {
    format: String,
    version: u8,
    sha256: String,
    bytes: u64,
    width: u32,
    height: u32,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ScreenRegion {
    region: PixelRegion,
    black: u64,
    total: u64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PixelRegion {
    left: u32,
    top: u32,
    width: u32,
    height: u32,
}

fn digest(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn runtime_version(s: &str) -> bool {
    let (core, suffix) = s
        .find(['-', '+'])
        .map_or((s, None), |index| (&s[..index], Some(&s[index + 1..])));
    let parts: Vec<_> = core.split('.').collect();
    parts.len() == 3
        && parts
            .iter()
            .all(|part| (1..=8).contains(&part.len()) && part.bytes().all(|c| c.is_ascii_digit()))
        && suffix.is_none_or(|part| {
            (1..=32).contains(&part.len())
                && part
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'-'))
        })
}

fn text(s: &str, limit: usize, multiline: bool) -> bool {
    !s.trim().is_empty() && s.encode_utf16().count() <= limit
        && s.chars().all(|c| {
            (!c.is_control() || (multiline && matches!(c, '\n' | '\r' | '\t')))
                && !matches!(c, '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}')
        })
}

pub(crate) fn credential_marker(s: &str) -> bool {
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

fn migration_note_path(s: &str) -> bool {
    relative_path(s)
        && !credential_marker(s)
        && s.to_lowercase().ends_with(".md")
        && !s
            .split('/')
            .next()
            .is_some_and(|part| matches!(part.to_lowercase().as_str(), "attachments" | ".history"))
        && s.split('/').all(|part| {
            let stem = part.split('.').next().unwrap_or("").to_uppercase();
            !matches!(
                stem.as_str(),
                "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
            ) && !["COM", "LPT"].iter().any(|prefix| {
                stem.strip_prefix(prefix).is_some_and(|n| {
                    matches!(
                        n,
                        "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³"
                    )
                })
            })
        })
}

fn valid_batch(plan: &MigrationBatchPlan) -> bool {
    digest(&plan.source_sha256)
        && (1..=10).contains(&plan.entries.len())
        && plan.entries.iter().all(|entry| {
            migration_note_path(&entry.path)
                && entry.position < 10_000
                && digest(&entry.content_sha256)
                && (1..=100).contains(&entry.message_count)
        })
        && plan
            .entries
            .windows(2)
            .all(|pair| pair[0].position < pair[1].position)
        && plan
            .entries
            .iter()
            .map(|entry| entry.path.to_lowercase())
            .collect::<HashSet<_>>()
            .len()
            == plan.entries.len()
}

fn valid_passage(plan: &MigrationPassagePlan) -> bool {
    if !digest(&plan.source_sha256)
        || !digest(&plan.note_sha256)
        || plan.position >= 10_000
        || !(2..=3).contains(&plan.pages.len())
        || !plan
            .pages
            .windows(2)
            .all(|pair| pair[0].offset < pair[1].offset)
    {
        return false;
    }
    let mut total = 0u64;
    for page in &plan.pages {
        if page.offset > 100_000
            || page.offset % 4 != 0
            || !(1..=4).contains(&page.passages.len())
            || !page
                .passages
                .windows(2)
                .all(|pair| pair[0].index < pair[1].index)
        {
            return false;
        }
        for part in &page.passages {
            if part.index >= 4 || part.end <= part.start || part.end > 40_000 {
                return false;
            }
            total += u64::from(part.end - part.start);
        }
    }
    total <= 8_000
}

fn valid_png_fields(sha256: &str, bytes: u64, width: u32, height: u32) -> bool {
    digest(sha256)
        && (45..=12_000_000).contains(&bytes)
        && width > 0
        && height > 0
        && u64::from(width) * u64::from(height) <= 2_000_000
}

fn valid_regions(png: &ScreenPng, regions: &[ScreenRegion]) -> bool {
    if png.format != "omnix-screen-png-receipt"
        || png.version != 1
        || !valid_png_fields(&png.sha256, png.bytes, png.width, png.height)
        || !(1..=8).contains(&regions.len())
    {
        return false;
    }
    let mut seen = HashSet::new();
    regions.iter().all(|item| {
        let r = &item.region;
        r.width > 0
            && r.height > 0
            && u64::from(r.left) + u64::from(r.width) <= u64::from(png.width)
            && u64::from(r.top) + u64::from(r.height) <= u64::from(png.height)
            && item.total == u64::from(r.width) * u64::from(r.height)
            && item.black <= item.total
            && seen.insert((r.left, r.top, r.width, r.height))
    })
}

fn validate(kind: ReviewKind, raw: &str) -> Result<(&'static str, &'static str), String> {
    let limit = match kind {
        ReviewKind::GoalOutline => 64 * 1024,
        ReviewKind::ScreenCheckpoint => 100_000,
        ReviewKind::BackupPlan => 16_384,
        ReviewKind::MigrationBatchReceipt => 32_768,
        ReviewKind::MigrationCoverage => 2_000_000,
        ReviewKind::ScreenPngReceipt => 2_048,
        ReviewKind::ScreenRegionReceipt => 8_192,
        ReviewKind::Diagnostics | ReviewKind::MigrationPlan | ReviewKind::MigrationPassagePlan => {
            4096
        }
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
            && version.as_ref().is_none_or(|v| runtime_version(v))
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
        (
            ReviewKind::MigrationCoverage,
            Document::MigrationCoverage { source_sha256, source_rows, supported, skipped, reason_filter, rows },
        ) if valid_coverage(&source_sha256, source_rows, supported, skipped, &reason_filter, &rows) => (
            "Save reviewed migration coverage as a new JSON",
            "omnix-migration-coverage.json",
        ),
        (
            ReviewKind::MigrationBatchReceipt,
            Document::MigrationBatch {
                version: 1,
                plan,
                sha256,
            },
        ) if digest(&sha256) && valid_batch(&plan) => (
            "Save reviewed migration batch receipt as a new JSON",
            "omnix-migration-batch-receipt.json",
        ),
        (
            ReviewKind::MigrationPassagePlan,
            Document::MigrationPassage {
                version: 1,
                plan,
                sha256,
            },
        ) if digest(&sha256) && valid_passage(&plan) => (
            "Save reviewed migration passage plan as a new JSON",
            "omnix-migration-passage-plan.json",
        ),
        (
            ReviewKind::ScreenPngReceipt,
            Document::ScreenPng {
                version: 1,
                sha256,
                bytes,
                width,
                height,
            },
        ) if valid_png_fields(&sha256, bytes, width, height) => (
            "Save reviewed PNG receipt as a new JSON",
            "omnix-screen-png-receipt.json",
        ),
        (
            ReviewKind::ScreenRegionReceipt,
            Document::ScreenRegions {
                version: 1,
                png,
                regions,
            },
        ) if valid_regions(&png, &regions) => (
            "Save reviewed PNG region receipt as a new JSON",
            "omnix-screen-png-region-review.json",
        ),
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
    fn migration_coverage_export_checks_fixed_metadata_and_order() {
        let report = json!({"format":"omnix-migration-coverage-v1", "source_sha256":"a".repeat(64),
            "source_rows":3,"supported":1,"skipped":2,"reason_filter":"all",
            "rows":[{"source_row":1,"reason":"invalid_row"},{"source_row":3,"reason":"no_visible_text"}]});
        assert!(validate(ReviewKind::MigrationCoverage, &report.to_string()).is_ok());
        for (pointer, value) in [
            ("/source_sha256", json!("invalid")), ("/supported", json!(2)),
            ("/reason_filter", json!("invalid_row")), ("/rows/0/source_row", json!(0)),
            ("/rows/1/source_row", json!(1)), ("/rows/0/reason", json!("source text")),
        ] {
            let mut invalid = report.clone();
            *invalid.pointer_mut(pointer).unwrap() = value;
            assert!(validate(ReviewKind::MigrationCoverage, &invalid.to_string()).is_err(), "{pointer}");
        }
        let mut extra = report.clone();
        extra["content"] = json!("unexpected");
        assert!(validate(ReviewKind::MigrationCoverage, &extra.to_string()).is_err());
        assert!(validate(ReviewKind::MigrationPlan, &report.to_string()).is_err());
        let mut filtered = report;
        filtered["reason_filter"] = json!("invalid_row");
        filtered["rows"] = json!([{"source_row":1,"reason":"invalid_row"}]);
        assert!(validate(ReviewKind::MigrationCoverage, &filtered.to_string()).is_ok());
    }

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
            (
                "migration-batch-receipt",
                json!({"format":"omnix-migration-batch-receipt","version":1,"plan":{"source_sha256":"a".repeat(64),"entries":[{"path":"review/note.md","position":2,"content_sha256":"b".repeat(64),"message_count":4,"import_truncated":false}]},"sha256":"c".repeat(64)}),
            ),
            (
                "migration-passage-plan",
                json!({"format":"omnix-migration-passage-plan","version":1,"plan":{"source_sha256":"a".repeat(64),"position":3,"note_sha256":"b".repeat(64),"pages":[{"offset":0,"passages":[{"index":0,"start":0,"end":20}]},{"offset":4,"passages":[{"index":2,"start":1,"end":30}]}]},"sha256":"c".repeat(64)}),
            ),
            (
                "screen-png-receipt",
                json!({"format":"omnix-screen-png-receipt","version":1,"sha256":"a".repeat(64),"bytes":45,"width":10,"height":20}),
            ),
            (
                "screen-region-receipt",
                json!({"format":"omnix-screen-png-region-review","version":1,"png":{"format":"omnix-screen-png-receipt","version":1,"sha256":"a".repeat(64),"bytes":45,"width":10,"height":20},"regions":[{"region":{"left":1,"top":2,"width":3,"height":4},"black":5,"total":12}]}),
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
        assert!(validate(
            ReviewKind::Diagnostics,
            r#"{"format":"omnix-diagnostics-v2","version":"arbitrary-text"}"#
        )
        .is_err());
        assert!(runtime_version("1.2.3-rc.1"));
        assert!(!runtime_version("1.2.3+secret=example"));
    }

    #[test]
    fn rejects_invalid_nested_receipt_fields_and_bounds() {
        let batch = json!({"format":"omnix-migration-batch-receipt","version":1,"plan":{
            "source_sha256":"a".repeat(64),"entries":[
                {"path":"review/a.md","position":0,"content_sha256":"b".repeat(64),"message_count":1,"import_truncated":false},
                {"path":"review/b.md","position":1,"content_sha256":"b".repeat(64),"message_count":100,"import_truncated":true}
            ]},"sha256":"c".repeat(64)});
        for (pointer, value) in [
            ("/plan/entries/0/path", json!("../outside.md")),
            ("/plan/entries/0/path", json!("CON.md")),
            ("/plan/entries/0/path", json!("attachments/a.md")),
            ("/plan/entries/1/path", json!("REVIEW/A.MD")),
            ("/plan/entries/1/position", json!(0)),
            ("/plan/entries/0/message_count", json!(101)),
            ("/plan/entries/0/content_sha256", json!("bad")),
            ("/plan/entries/0/import_truncated", json!("false")),
        ] {
            let mut invalid = batch.clone();
            *invalid.pointer_mut(pointer).unwrap() = value;
            assert!(
                validate(ReviewKind::MigrationBatchReceipt, &invalid.to_string()).is_err(),
                "{pointer}"
            );
        }
        let passage = json!({"format":"omnix-migration-passage-plan","version":1,"plan":{
            "source_sha256":"a".repeat(64),"position":0,"note_sha256":"b".repeat(64),
            "pages":[{"offset":0,"passages":[{"index":0,"start":0,"end":4000}]},
                {"offset":4,"passages":[{"index":1,"start":0,"end":4000}]}]},"sha256":"c".repeat(64)});
        assert!(validate(ReviewKind::MigrationPassagePlan, &passage.to_string()).is_ok());
        for (pointer, value) in [
            ("/plan/position", json!(10_000)),
            ("/plan/pages/1/offset", json!(3)),
            ("/plan/pages/1/offset", json!(0)),
            ("/plan/pages/0/passages/0/index", json!(4)),
            ("/plan/pages/0/passages/0/end", json!(4001)),
            ("/plan/pages/0/passages/0/start", json!(4000)),
        ] {
            let mut invalid = passage.clone();
            *invalid.pointer_mut(pointer).unwrap() = value;
            assert!(
                validate(ReviewKind::MigrationPassagePlan, &invalid.to_string()).is_err(),
                "{pointer}"
            );
        }
        let png = json!({"format":"omnix-screen-png-receipt","version":1,"sha256":"a".repeat(64),"bytes":45,"width":10,"height":20});
        let region = json!({"format":"omnix-screen-png-region-review","version":1,"png":png,
            "regions":[{"region":{"left":1,"top":2,"width":3,"height":4},"black":5,"total":12}]});
        for (pointer, value) in [
            ("/png/width", json!(2_000_001)),
            ("/png/bytes", json!(12_000_001)),
            ("/regions/0/region/left", json!(10)),
            ("/regions/0/black", json!(13)),
            ("/regions/0/total", json!(11)),
        ] {
            let mut invalid = region.clone();
            *invalid.pointer_mut(pointer).unwrap() = value;
            assert!(
                validate(ReviewKind::ScreenRegionReceipt, &invalid.to_string()).is_err(),
                "{pointer}"
            );
        }
        let mut duplicate = region.clone();
        let first = duplicate["regions"][0].clone();
        duplicate["regions"].as_array_mut().unwrap().push(first);
        assert!(validate(ReviewKind::ScreenRegionReceipt, &duplicate.to_string()).is_err());
        let mut extra = batch.clone();
        extra["plan"]["entries"][0]["text"] = json!("unreviewed");
        assert!(validate(ReviewKind::MigrationBatchReceipt, &extra.to_string()).is_err());
    }
}

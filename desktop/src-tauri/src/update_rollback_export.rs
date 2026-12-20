//! Save a bounded, unsigned rollback review worksheet as a new local file.
use serde::Deserialize;
use std::cmp::Ordering;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Worksheet {
    schema: u8,
    kind: String,
    installed_version: String,
    signing_key_sha256: String,
    reference: Artifact,
    candidate: Artifact,
    owner_attestations: Attestations,
    installation_authorised: bool,
    trust_settings_changed: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Artifact {
    version: String,
    artifact_name: String,
    artifact_size: u64,
    sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Attestations {
    release_policy_and_revocation: bool,
    data_backup_and_recovery: bool,
    compatibility: bool,
}

fn digest(value: &str) -> bool {
    value.len() == 64
        && value
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn version(value: &str) -> Option<([u64; 3], Vec<&str>)> {
    if value.len() > 100 || !value.is_ascii() {
        return None;
    }
    let (core_and_pre, build) = value
        .split_once('+')
        .map_or((value, None), |(a, b)| (a, Some(b)));
    let identifiers = |s: &str| {
        !s.is_empty()
            && s.split('.').all(|part| {
                !part.is_empty() && part.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
            })
    };
    if build.is_some_and(|s| !identifiers(s)) {
        return None;
    }
    let (core, pre) = core_and_pre
        .split_once('-')
        .map_or((core_and_pre, None), |(a, b)| (a, Some(b)));
    if pre.is_some_and(|s| !identifiers(s)) {
        return None;
    }
    let parts: Vec<_> = core.split('.').collect();
    if parts.len() != 3
        || parts.iter().any(|p| {
            p.is_empty()
                || p.len() > 9
                || !p.bytes().all(|c| c.is_ascii_digit())
                || (p.len() > 1 && p.starts_with('0'))
        })
    {
        return None;
    }
    let core = [
        parts[0].parse().ok()?,
        parts[1].parse().ok()?,
        parts[2].parse().ok()?,
    ];
    let pre: Vec<_> = pre.map(|s| s.split('.').collect()).unwrap_or_default();
    if pre
        .iter()
        .any(|p| p.len() > 1 && p.starts_with('0') && p.bytes().all(|c| c.is_ascii_digit()))
    {
        return None;
    }
    Some((core, pre))
}

fn precedence(left: &str, right: &str) -> Option<Ordering> {
    let (a, ap) = version(left)?;
    let (b, bp) = version(right)?;
    if a != b {
        return Some(a.cmp(&b));
    }
    if ap.is_empty() || bp.is_empty() {
        return Some(ap.is_empty().cmp(&bp.is_empty()));
    }
    for (a, b) in ap.iter().zip(&bp) {
        let an = a.bytes().all(|c| c.is_ascii_digit());
        let bn = b.bytes().all(|c| c.is_ascii_digit());
        let order = match (an, bn) {
            (true, true) => a.len().cmp(&b.len()).then_with(|| a.cmp(b)),
            (true, false) => Ordering::Less,
            (false, true) => Ordering::Greater,
            (false, false) => a.cmp(b),
        };
        if order != Ordering::Equal {
            return Some(order);
        }
    }
    Some(ap.len().cmp(&bp.len()))
}

fn artifact(value: &Artifact) -> bool {
    let name = &value.artifact_name;
    let ext = name
        .rsplit_once('.')
        .map(|(_, ext)| ext.to_ascii_lowercase());
    version(&value.version).is_some()
        && (1..=128 * 1024 * 1024).contains(&value.artifact_size)
        && digest(&value.sha256)
        && name.len() <= 124
        && name
            .as_bytes()
            .first()
            .is_some_and(|c| c.is_ascii_alphanumeric())
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
        && ext
            .as_deref()
            .is_some_and(|e| matches!(e, "exe" | "msi" | "zip"))
}

fn validate(raw: &str) -> Result<(), String> {
    if raw.len() > 8192 {
        return Err("The rollback worksheet exceeds the local limit.".into());
    }
    let value: Worksheet = serde_json::from_str(raw).map_err(|_| "Invalid rollback worksheet.")?;
    if value.schema != 1
        || value.kind != "omnix-offline-rollback-review"
        || !digest(&value.signing_key_sha256)
        || !artifact(&value.reference)
        || !artifact(&value.candidate)
        || value.installed_version != value.reference.version
        || precedence(&value.candidate.version, &value.installed_version) != Some(Ordering::Less)
        || value.candidate.sha256 == value.reference.sha256
        || !value.owner_attestations.release_policy_and_revocation
        || !value.owner_attestations.data_backup_and_recovery
        || !value.owner_attestations.compatibility
        || value.installation_authorised
        || value.trust_settings_changed
    {
        return Err("Unsupported rollback worksheet fields.".into());
    }
    Ok(())
}

#[tauri::command]
pub async fn save_update_rollback_worksheet(
    window: tauri::WebviewWindow,
    json: String,
) -> Result<bool, String> {
    validate(&json)?;
    #[cfg(windows)]
    {
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        crate::local_file_export::save_local_export(
            json.into_bytes(),
            owner,
            "Save unsigned rollback worksheet as a new JSON",
            "JSON files\0*.json\0\0",
            "json",
            "omnix-offline-rollback-review.json",
        )
        .await
    }
    #[cfg(not(windows))]
    {
        let _ = window;
        Err("Native worksheet export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_accepts_bounded_unsigned_rollback_records() {
        let valid = json!({
            "schema": 1, "kind": "omnix-offline-rollback-review", "installed_version": "1.2.0",
            "signing_key_sha256": "a".repeat(64),
            "reference": {"version":"1.2.0","artifact_name":"current.exe","artifact_size":12,"sha256":"b".repeat(64)},
            "candidate": {"version":"1.1.9","artifact_name":"older.exe","artifact_size":10,"sha256":"c".repeat(64)},
            "owner_attestations": {"release_policy_and_revocation":true,"data_backup_and_recovery":true,"compatibility":true},
            "installation_authorised": false, "trust_settings_changed": false
        });
        assert!(validate(&valid.to_string()).is_ok());
        for (pointer, replacement) in [
            ("/installation_authorised", json!(true)),
            ("/trust_settings_changed", json!(true)),
            ("/candidate/version", json!("2.0.0")),
            ("/candidate/artifact_name", json!("../bad.exe")),
            ("/owner_attestations/compatibility", json!(false)),
            ("/reference/sha256", json!("invalid")),
        ] {
            let mut invalid = valid.clone();
            *invalid.pointer_mut(pointer).unwrap() = replacement;
            assert!(validate(&invalid.to_string()).is_err());
        }
        let mut extra = valid.clone();
        extra["path"] = json!("elsewhere");
        assert!(validate(&extra.to_string()).is_err());
        assert!(validate(&"x".repeat(8193)).is_err());
    }

    #[test]
    fn version_precedence_matches_prerelease_rules() {
        assert_eq!(
            precedence("1.0.0-alpha.2", "1.0.0-alpha.10"),
            Some(Ordering::Less)
        );
        assert_eq!(precedence("1.0.0", "1.0.0-rc.1"), Some(Ordering::Greater));
        assert_eq!(precedence("1.0.0+one", "1.0.0+two"), Some(Ordering::Equal));
        assert_eq!(precedence("1.0.0-01", "1.0.0"), None);
    }
}

use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct PortableProfile {
    version: u8,
    name: String,
    appearance: Appearance,
    sidebar_collapsed: bool,
    communication: String,
    reasoning: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Appearance {
    theme: String,
    density: String,
    font_size: f64,
    sidebar_width: f64,
    context_width: f64,
    context_visible: bool,
    reduced_motion: bool,
    accent: String,
}

fn validate_profile(raw: &str) -> Result<Vec<u8>, String> {
    if raw.len() > 64 * 1024 {
        return Err("Profile JSON exceeds the local limit.".into());
    }
    let profile: PortableProfile =
        serde_json::from_str(raw).map_err(|_| "Invalid portable profile fields.")?;
    let appearance = &profile.appearance;
    if profile.version != 1
        || profile.name.trim().is_empty()
        || profile.name.encode_utf16().count() > 50
        || profile.name.chars().any(char::is_control)
        || !matches!(
            profile.communication.as_str(),
            "concise" | "balanced" | "detailed"
        )
        || !matches!(profile.reasoning.as_str(), "low" | "standard" | "high")
        || !matches!(appearance.theme.as_str(), "dark" | "light" | "system")
        || !matches!(appearance.density.as_str(), "comfortable" | "compact")
        || !matches!(appearance.accent.as_str(), "white" | "silver" | "grey")
        || !(12.0..=18.0).contains(&appearance.font_size)
        || !(208.0..=300.0).contains(&appearance.sidebar_width)
        || !(280.0..=440.0).contains(&appearance.context_width)
    {
        return Err("Invalid portable profile preferences.".into());
    }
    serde_json::to_vec_pretty(&profile).map_err(|_| "Profile could not be encoded.".into())
}

#[tauri::command]
pub fn save_workspace_profile_export(
    window: tauri::WebviewWindow,
    profile_json: String,
) -> Result<bool, String> {
    let bytes = validate_profile(&profile_json)?;
    #[cfg(windows)]
    {
        use crate::local_file_export::{choose_local_destination, write_new_local_file};
        let owner = window
            .hwnd()
            .map_err(|_| "The desktop window is unavailable.")?
            .0 as isize;
        let Some(path) = choose_local_destination(
            owner,
            "Save reviewed workspace profile as a new JSON",
            "JSON profiles\0*.json\0\0",
            "json",
            "omnix-workspace-profile.json",
        )?
        else {
            return Ok(false);
        };
        write_new_local_file(&bytes, &path, "json")?;
        Ok(true)
    }
    #[cfg(not(windows))]
    {
        let _ = (window, bytes);
        Err("Native profile export is available on Windows.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::validate_profile;
    use serde_json::json;

    fn fixture() -> serde_json::Value {
        json!({
            "version": 1, "name": "Workspace", "sidebarCollapsed": false,
            "communication": "balanced", "reasoning": "standard",
            "appearance": { "theme": "dark", "density": "comfortable", "fontSize": 14,
                "sidebarWidth": 296, "contextWidth": 428, "contextVisible": true,
                "reducedMotion": false, "accent": "white" }
        })
    }

    #[test]
    fn only_bounded_allowlisted_preferences_are_exported() {
        let valid = fixture();
        assert!(validate_profile(&valid.to_string()).is_ok());
        for (field, value) in [
            ("provider", json!("private")),
            ("api_key", json!("private")),
            ("version", json!(2)),
            ("name", json!("bad\nname")),
            ("reasoning", json!("unbounded")),
        ] {
            let mut invalid = valid.clone();
            invalid[field] = value;
            assert!(validate_profile(&invalid.to_string()).is_err(), "{field}");
        }
        let mut invalid = valid.clone();
        invalid["appearance"]["sidebarWidth"] = json!(999);
        assert!(validate_profile(&invalid.to_string()).is_err());
        invalid = valid;
        invalid["appearance"]["path"] = json!("private");
        assert!(validate_profile(&invalid.to_string()).is_err());
        assert!(validate_profile(&" ".repeat(65 * 1024)).is_err());
    }
}

//! Which credential-store service a build keeps its session under. Each app identity has its own:
//! the production app (app.gravitre.desktop) and the QA app (app.gravitre.desktop.qa) never read
//! or write each other's session. An unknown identity gets none, so it can't fall back to production.

const KNOWN_IDENTIFIERS: [&str; 2] = ["app.gravitre.desktop", "app.gravitre.desktop.qa"];
const SECRET_NAMES: [&str; 1] = ["session"];

/// The service and account for a secret, or an error for an unknown identity or name.
pub fn secret_key<'a>(identifier: &'a str, name: &'a str) -> Result<(&'a str, &'a str), String> {
    if !KNOWN_IDENTIFIERS.contains(&identifier) {
        return Err(format!("no credential store for app identity {identifier}"));
    }
    if !SECRET_NAMES.contains(&name) {
        return Err(format!("unknown secret {name}"));
    }
    Ok((identifier, name))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn production_keeps_its_existing_service() {
        assert_eq!(secret_key("app.gravitre.desktop", "session"), Ok(("app.gravitre.desktop", "session")));
    }

    #[test]
    fn qa_has_its_own_service() {
        let (service, _) = secret_key("app.gravitre.desktop.qa", "session").unwrap();
        assert_ne!(service, "app.gravitre.desktop");
    }

    #[test]
    fn unknown_identities_and_names_are_refused() {
        assert!(secret_key("app.gravitre.desktop.dev", "session").is_err());
        assert!(secret_key("", "session").is_err());
        assert!(secret_key("app.gravitre.desktop", "refresh").is_err());
    }
}

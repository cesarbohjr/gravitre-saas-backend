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

/// The command-line flag the Windows uninstaller passes (see windows/uninstall-hooks.nsh). It can also be run by
/// hand before removing the app on macOS or Linux, where no uninstaller runs app code.
pub const REMOVE_SAVED_CREDENTIALS_FLAG: &str = "--remove-saved-credentials";

/// Whether this launch is only to remove saved credentials. Checked before any window, tray or single-instance
/// handling starts, so it never opens the app or hands off to a running copy.
pub fn wants_credential_removal<I: IntoIterator<Item = String>>(args: I) -> bool {
    args.into_iter().skip(1).any(|a| a == REMOVE_SAVED_CREDENTIALS_FLAG)
}

/// Removes every secret this app identity keeps in the OS credential store, with `delete` doing the store call for a
/// (service, account) pair. Ok when each was removed or wasn't there; the first other error stops and is returned.
/// Only this identity's own entries are touched, so the QA app never removes production's session or the reverse.
pub fn remove_saved_credentials<E>(
    identifier: &str,
    mut delete: impl FnMut(&str, &str) -> Result<bool, E>,
) -> Result<usize, String>
where
    E: std::fmt::Display,
{
    let mut removed = 0;
    for name in SECRET_NAMES {
        let (service, account) = secret_key(identifier, name)?;
        if delete(service, account).map_err(|e| e.to_string())? {
            removed += 1;
        }
    }
    Ok(removed)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn removal_is_only_for_the_flag_after_the_program_name() {
        let args = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert!(wants_credential_removal(args(&["gravitre-desktop", "--remove-saved-credentials"])));
        assert!(!wants_credential_removal(args(&["gravitre-desktop"])));
        assert!(!wants_credential_removal(args(&["--remove-saved-credentials"])));
        assert!(!wants_credential_removal(args(&["gravitre-desktop", "gravitre://open?x=--remove-saved-credentials"])));
    }

    #[test]
    fn removes_this_identitys_session_and_leaves_the_other_identity() {
        let mut store: HashSet<(String, String)> = [
            ("app.gravitre.desktop".to_string(), "session".to_string()),
            ("app.gravitre.desktop.qa".to_string(), "session".to_string()),
            ("unrelated.app".to_string(), "session".to_string()),
        ]
        .into_iter()
        .collect();
        let removed = remove_saved_credentials("app.gravitre.desktop.qa", |service, account| {
            Ok::<bool, String>(store.remove(&(service.to_string(), account.to_string())))
        });
        assert_eq!(removed, Ok(1));
        assert!(store.contains(&("app.gravitre.desktop".to_string(), "session".to_string())));
        assert!(store.contains(&("unrelated.app".to_string(), "session".to_string())));
        assert!(!store.contains(&("app.gravitre.desktop.qa".to_string(), "session".to_string())));
    }

    #[test]
    fn nothing_stored_is_success_and_a_store_error_is_reported() {
        assert_eq!(remove_saved_credentials("app.gravitre.desktop", |_, _| Ok::<bool, String>(false)), Ok(0));
        assert_eq!(
            remove_saved_credentials("app.gravitre.desktop", |_, _| Err::<bool, String>("locked".into())),
            Err("locked".to_string())
        );
        assert!(remove_saved_credentials("app.gravitre.desktop.dev", |_, _| Ok::<bool, String>(true)).is_err());
    }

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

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

/// The production entry point for `--remove-saved-credentials`, called by `run()` before anything else starts.
/// None when the flag isn't present (a normal launch, or an update's relaunch): nothing is removed. Otherwise the
/// process exit code and the line to log: 0 when this identity's entries were removed or absent, 1 when the store
/// couldn't be reached.
///
/// Before removing anything it leaves the uninstall marker (`mark`), so the next launch's restore boundary treats the
/// app as uninstalled even where removal fails, and restores nothing. An update never passes the flag, so it leaves
/// no marker and the sign-in and legacy migration carry on.
pub fn handle_removal_flag<I, E>(
    args: I,
    identifier: &str,
    mark: impl FnOnce() -> Result<(), String>,
    delete: impl FnMut(&str, &str) -> Result<bool, E>,
) -> Option<(i32, String)>
where
    I: IntoIterator<Item = String>,
    E: std::fmt::Display,
{
    if !wants_credential_removal(args) {
        return None;
    }
    let marked = mark();
    Some(match (remove_saved_credentials(identifier, delete), marked) {
        (Ok(n), Ok(())) => (0, format!("removed {n} saved credential(s) for {identifier}")),
        (Ok(n), Err(err)) => (1, format!("removed {n} saved credential(s) for {identifier}, but could not leave the uninstall marker: {err}")),
        (Err(err), _) => (1, format!("could not remove saved credentials for {identifier}: {err}")),
    })
}

/// File name of the uninstall marker in this identity's app-data folder. It holds no secret: only that the app was
/// uninstalled. Deleting the app data (NSIS checkbox) removes it along with everything else.
pub const UNINSTALL_MARKER: &str = "uninstalled-keep-data";

/// `<data dir>/<identifier>/uninstalled-keep-data`: the same folder Tauri uses for app data on desktop
/// (dirs::data_dir joined with the identifier). Both the removal flag and the next launch use this function.
pub fn uninstall_marker_path(data_dir: Option<std::path::PathBuf>, identifier: &str) -> Option<std::path::PathBuf> {
    secret_key(identifier, SECRET_NAMES[0]).ok()?;
    Some(data_dir?.join(identifier).join(UNINSTALL_MARKER))
}

/// Leaves the marker (creating the folder if needed).
pub fn write_uninstall_marker(path: Option<std::path::PathBuf>) -> Result<(), String> {
    let path = path.ok_or("no app-data folder for this identity")?;
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    std::fs::write(&path, b"uninstalled\n").map_err(|e| e.to_string())
}

/// Whether this identity's marker is there: Ok(true) after an uninstall whose cleanup hasn't finished, Ok(false) when
/// there is none (an ordinary launch or update). Err when it can't be told (no app-data folder, the path can't be
/// read, or something other than a file sits there): the restore boundary then restores nothing, fail closed.
/// Reading never removes it; `clear_uninstall_marker` does, once the restore boundary's cleanup has succeeded.
pub fn uninstall_marker_state(path: Option<std::path::PathBuf>) -> Result<bool, String> {
    let path = path.ok_or("no app-data folder for this identity")?;
    match std::fs::symlink_metadata(&path) {
        Ok(m) if m.is_file() => Ok(true),
        Ok(_) => Err(format!("{} is not a file", path.display())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(e.to_string()),
    }
}

/// Removes the marker after the restore boundary finished its cleanup. Ok when it is gone (or was already gone); Err
/// leaves it, so the next launch repeats the cleanup.
pub fn clear_uninstall_marker(path: Option<std::path::PathBuf>) -> Result<(), String> {
    let path = path.ok_or("no app-data folder for this identity")?;
    match std::fs::remove_file(&path) {
        Ok(()) => Ok(()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.to_string()),
    }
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

    /// Keep-data uninstall against a disposable store, through the production entry point and the shared fixture
    /// the desktop reinstall regression (src/__tests__/uninstall-keep-data.test.ts) starts from.
    mod keep_data_uninstall {
        use super::super::handle_removal_flag;
        use std::collections::BTreeSet;

        const FIXTURE: &str = include_str!("../../tests/fixtures/keep-data-uninstall.json");

        fn fixture() -> serde_json::Value {
            serde_json::from_str(FIXTURE).expect("fixture parses")
        }

        fn store(v: &serde_json::Value) -> BTreeSet<(String, String)> {
            v.as_array()
                .unwrap()
                .iter()
                .map(|e| (e["service"].as_str().unwrap().to_string(), e["account"].as_str().unwrap().to_string()))
                .collect()
        }

        fn args(v: &serde_json::Value) -> Vec<String> {
            v.as_array().unwrap().iter().map(|a| a.as_str().unwrap().to_string()).collect()
        }

        fn run(store: &mut BTreeSet<(String, String)>, args: Vec<String>, identity: &str) -> Option<(i32, String)> {
            let mut marked = false;
            let out = handle_removal_flag(args, identity, || { marked = true; Ok(()) }, |service, account| {
                Ok::<bool, String>(store.remove(&(service.to_string(), account.to_string())))
            });
            let f = fixture();
            let expected = if out.is_some() { &f["marker_after_uninstall"] } else { &f["marker_after_update"] };
            assert_eq!(Some(marked), expected.as_bool(), "uninstall marker");
            out
        }

        #[test]
        fn uninstall_removes_only_this_identity_and_is_repeatable() {
            let f = fixture();
            let identity = f["identity"].as_str().unwrap();
            let mut disposable = store(&f["store_before"]);
            let (code, line) = run(&mut disposable, args(&f["uninstall_args"]), identity).expect("flag handled");
            assert_eq!(code, 0, "{line}");
            assert_eq!(disposable, store(&f["store_after_uninstall"]));
            assert!(disposable.iter().any(|(s, _)| s == f["other_identity"].as_str().unwrap()));
            // The uninstaller may run twice (repair, retry): nothing left to remove is still success.
            let (code, line) = run(&mut disposable, args(&f["uninstall_args"]), identity).expect("flag handled");
            assert_eq!((code, line.contains("removed 0")), (0, true));
            assert_eq!(disposable, store(&f["store_after_uninstall"]));
        }

        #[test]
        fn update_and_normal_launch_remove_nothing() {
            let f = fixture();
            let mut disposable = store(&f["store_before"]);
            assert!(run(&mut disposable, args(&f["update_args"]), f["identity"].as_str().unwrap()).is_none());
            assert_eq!(disposable, store(&f["store_before"]));
        }

        #[test]
        fn marker_is_kept_until_cleared_and_per_identity() {
            use super::super::{clear_uninstall_marker, uninstall_marker_path, uninstall_marker_state, write_uninstall_marker};
            let f = fixture();
            let dir = std::env::temp_dir().join(format!("gravitre-marker-{}", std::process::id()));
            let prod = uninstall_marker_path(Some(dir.clone()), f["identity"].as_str().unwrap());
            let qa = uninstall_marker_path(Some(dir.clone()), f["other_identity"].as_str().unwrap());
            assert!(uninstall_marker_path(Some(dir.clone()), "com.example.other").is_none());
            assert_eq!(uninstall_marker_state(prod.clone()), Ok(false), "no marker before an uninstall");
            write_uninstall_marker(prod.clone()).unwrap();
            assert_eq!(uninstall_marker_state(qa.clone()), Ok(false), "the sibling identity has its own marker");
            assert_eq!(uninstall_marker_state(prod.clone()), Ok(true));
            assert_eq!(uninstall_marker_state(prod.clone()), Ok(true), "reading doesn't remove it");
            clear_uninstall_marker(prod.clone()).unwrap();
            assert_eq!(uninstall_marker_state(prod.clone()), Ok(false), "removed only by the clear after cleanup");
            clear_uninstall_marker(prod).unwrap(); // already gone: Ok
            let _ = std::fs::remove_dir_all(dir);
        }

        #[test]
        fn marker_read_and_clear_failures_fail_closed() {
            use super::super::{clear_uninstall_marker, uninstall_marker_path, uninstall_marker_state};
            let f = fixture();
            // Injected failures: no app-data folder, and a directory where the marker file belongs (unreadable as a
            // marker, and not removable as one). Neither may read as "no marker", and a failed clear leaves it.
            assert!(uninstall_marker_state(None).is_err());
            assert!(clear_uninstall_marker(None).is_err());
            let dir = std::env::temp_dir().join(format!("gravitre-marker-fail-{}", std::process::id()));
            let prod = uninstall_marker_path(Some(dir.clone()), f["identity"].as_str().unwrap()).unwrap();
            std::fs::create_dir_all(&prod).unwrap();
            assert!(uninstall_marker_state(Some(prod.clone())).is_err(), "unreadable marker is not 'absent'");
            assert!(clear_uninstall_marker(Some(prod.clone())).is_err(), "a failed clear is reported");
            assert!(prod.exists(), "and leaves the marker in place");
            let qa = uninstall_marker_path(Some(dir.clone()), f["other_identity"].as_str().unwrap());
            assert_eq!(uninstall_marker_state(qa), Ok(false), "the sibling identity is unaffected");
            let _ = std::fs::remove_dir_all(dir);
        }

        #[test]
        fn marker_failure_still_removes_credentials_and_exits_1() {
            let f = fixture();
            let mut disposable = store(&f["store_before"]);
            let (code, line) = handle_removal_flag(args(&f["uninstall_args"]), f["identity"].as_str().unwrap(), || Err("read-only".into()), |s, a| {
                Ok::<bool, String>(disposable.remove(&(s.to_string(), a.to_string())))
            })
            .expect("flag handled");
            assert_eq!(code, 1);
            assert!(line.contains("uninstall marker"));
            assert_eq!(disposable, store(&f["store_after_uninstall"]));
        }

        #[test]
        fn unreachable_store_exits_1_and_reports_it() {
            let f = fixture();
            let out = handle_removal_flag(args(&f["uninstall_args"]), f["identity"].as_str().unwrap(), || Ok(()), |_, _| {
                Err::<bool, String>("no secret service".into())
            });
            let (code, line) = out.expect("flag handled");
            assert_eq!(code, 1);
            assert!(line.contains("no secret service"));
        }
    }
}

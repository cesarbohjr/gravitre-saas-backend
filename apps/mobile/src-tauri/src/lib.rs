//! Gravitre for iOS and Android. The page does the work; this crate only opens the browser for
//! sign-in, receives the gravitre://auth link, and keeps the session tokens in secure storage.

/// Each app identity keeps its session under its own Keychain service: the production app
/// (app.gravitre.mobile) and the QA app (app.gravitre.mobile.qa) never read or write each other's
/// session. An unknown identity gets none, so it can't fall back to production. Same rule as desktop.
const KNOWN_IDENTIFIERS: [&str; 2] = ["app.gravitre.mobile", "app.gravitre.mobile.qa"];
const SECRET_NAMES: [&str; 2] = ["session", "signin_verifier"];

/// The Keychain service and account for a secret, or an error for an unknown identity or name.
fn secret_key<'a>(identifier: &'a str, name: &'a str) -> Result<(&'a str, &'a str), String> {
    if !KNOWN_IDENTIFIERS.contains(&identifier) {
        return Err(format!("no secure store for app identity {identifier}"));
    }
    if !SECRET_NAMES.contains(&name) {
        return Err(format!("unknown secret {name}"));
    }
    Ok((identifier, name))
}

#[cfg(target_os = "ios")]
mod secure {
    fn entry(service: &str, name: &str) -> Result<keyring::Entry, String> {
        keyring::Entry::new(service, name).map_err(|e| e.to_string())
    }

    pub fn get(service: &str, name: &str) -> Result<Option<String>, String> {
        match entry(service, name)?.get_password() {
            Ok(value) => Ok(Some(value)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    pub fn set(service: &str, name: &str, value: &str) -> Result<(), String> {
        entry(service, name)?.set_password(value).map_err(|e| e.to_string())
    }

    pub fn delete(service: &str, name: &str) -> Result<(), String> {
        match entry(service, name)?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }
}

/// No secure store wired here yet (Android Keystore, desktop builds of this crate). Refusing is
/// deliberate: the page then keeps the session in memory and never writes tokens anywhere else.
#[cfg(not(target_os = "ios"))]
mod secure {
    const UNAVAILABLE: &str = "secure storage isn't available on this device yet";

    pub fn get(_service: &str, _name: &str) -> Result<Option<String>, String> {
        Ok(None)
    }

    pub fn set(_service: &str, _name: &str, _value: &str) -> Result<(), String> {
        Err(UNAVAILABLE.into())
    }

    pub fn delete(_service: &str, _name: &str) -> Result<(), String> {
        Ok(())
    }
}

fn get_for(identifier: &str, name: &str) -> Result<Option<String>, String> {
    let (service, account) = secret_key(identifier, name)?;
    secure::get(service, account)
}

fn set_for(identifier: &str, name: &str, value: &str) -> Result<(), String> {
    let (service, account) = secret_key(identifier, name)?;
    secure::set(service, account, value)
}

fn delete_for(identifier: &str, name: &str) -> Result<(), String> {
    let (service, account) = secret_key(identifier, name)?;
    secure::delete(service, account)
}

#[tauri::command]
fn secret_get(app: tauri::AppHandle, name: String) -> Result<Option<String>, String> {
    get_for(&app.config().identifier, &name)
}

#[tauri::command]
fn secret_set(app: tauri::AppHandle, name: String, value: String) -> Result<(), String> {
    set_for(&app.config().identifier, &name, &value)
}

#[tauri::command]
fn secret_delete(app: tauri::AppHandle, name: String) -> Result<(), String> {
    delete_for(&app.config().identifier, &name)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_opener::init())
        // The phone's unlock prompt before approvals (Face ID, fingerprint or passcode). It only works on
        // iOS and Android; other builds of this crate never call it.
        .plugin(tauri_plugin_biometric::init())
        .invoke_handler(tauri::generate_handler![secret_get, secret_set, secret_delete])
        .run(tauri::generate_context!())
        .expect("error while running Gravitre");
}

#[cfg(test)]
mod tests {
    use super::*;

    const PROD: &str = "app.gravitre.mobile";
    const QA: &str = "app.gravitre.mobile.qa";

    #[test]
    fn only_the_session_and_sign_in_verifier_are_reachable() {
        assert!(get_for(PROD, "session").is_ok());
        assert!(get_for(PROD, "signin_verifier").is_ok());
        assert!(get_for(PROD, "other").is_err());
        assert!(set_for(PROD, "other", "x").is_err());
        assert!(delete_for(PROD, "../session").is_err());
    }

    #[test]
    fn production_and_qa_keep_separate_services_and_unknown_apps_get_none() {
        assert_eq!(secret_key(PROD, "session").unwrap().0, PROD);
        assert_eq!(secret_key(QA, "session").unwrap().0, QA);
        assert_ne!(secret_key(QA, "session").unwrap().0, PROD);
        assert!(secret_key("app.gravitre.desktop", "session").is_err());
        assert!(get_for("com.example.other", "session").is_err());
    }

    #[cfg(not(target_os = "ios"))]
    #[test]
    fn without_secure_storage_a_write_is_refused_not_faked() {
        assert!(set_for(PROD, "session", "token").is_err());
        assert_eq!(get_for(PROD, "session"), Ok(None));
    }
}

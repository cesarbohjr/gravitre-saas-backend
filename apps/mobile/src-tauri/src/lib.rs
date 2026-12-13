//! Gravitre for iOS and Android. The page does the work; this crate only opens the browser for
//! sign-in, receives the gravitre://auth link, and keeps the session tokens in secure storage.

mod voice_socket;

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

/// Where secrets are kept. Every call has already passed `secret_key`.
trait Backend {
    fn get(&self, service: &str, name: &str) -> Result<Option<String>, String>;
    fn set(&self, service: &str, name: &str, value: &str) -> Result<(), String>;
    fn delete(&self, service: &str, name: &str) -> Result<(), String>;
}

/// iOS: the Keychain.
#[cfg(target_os = "ios")]
struct Keychain;

#[cfg(target_os = "ios")]
impl Keychain {
    fn entry(service: &str, name: &str) -> Result<keyring::Entry, String> {
        keyring::Entry::new(service, name).map_err(|e| e.to_string())
    }
}

#[cfg(target_os = "ios")]
impl Backend for Keychain {
    fn get(&self, service: &str, name: &str) -> Result<Option<String>, String> {
        match Self::entry(service, name)?.get_password() {
            Ok(value) => Ok(Some(value)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    fn set(&self, service: &str, name: &str, value: &str) -> Result<(), String> {
        Self::entry(service, name)?.set_password(value).map_err(|e| e.to_string())
    }

    fn delete(&self, service: &str, name: &str) -> Result<(), String> {
        match Self::entry(service, name)?.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }
}

/// Android: AES-GCM under a key held in Android Keystore (plugins/secure-store).
#[cfg(target_os = "android")]
struct Keystore<'a, R: tauri::Runtime>(&'a tauri_plugin_gravitre_secure_store::SecureStore<R>);

#[cfg(target_os = "android")]
impl<R: tauri::Runtime> Backend for Keystore<'_, R> {
    fn get(&self, service: &str, name: &str) -> Result<Option<String>, String> {
        self.0.get(service, name)
    }

    fn set(&self, service: &str, name: &str, value: &str) -> Result<(), String> {
        self.0.set(service, name, value)
    }

    fn delete(&self, service: &str, name: &str) -> Result<(), String> {
        self.0.delete(service, name)
    }
}

/// Any other build of this crate has no secure store. Refusing is deliberate: the page then keeps
/// the session in memory and never writes tokens anywhere else.
#[cfg_attr(any(target_os = "ios", target_os = "android"), allow(dead_code))]
struct Unavailable;

impl Backend for Unavailable {
    fn get(&self, _service: &str, _name: &str) -> Result<Option<String>, String> {
        Ok(None)
    }

    fn set(&self, _service: &str, _name: &str, _value: &str) -> Result<(), String> {
        Err("secure storage isn't available on this device".into())
    }

    fn delete(&self, _service: &str, _name: &str) -> Result<(), String> {
        Ok(())
    }
}

fn get_for(store: &dyn Backend, identifier: &str, name: &str) -> Result<Option<String>, String> {
    let (service, account) = secret_key(identifier, name)?;
    store.get(service, account)
}

fn set_for(store: &dyn Backend, identifier: &str, name: &str, value: &str) -> Result<(), String> {
    let (service, account) = secret_key(identifier, name)?;
    store.set(service, account, value)
}

fn delete_for(store: &dyn Backend, identifier: &str, name: &str) -> Result<(), String> {
    let (service, account) = secret_key(identifier, name)?;
    store.delete(service, account)
}

/// Runs `f` with this platform's store.
fn with_store<T>(_app: &tauri::AppHandle, f: impl FnOnce(&dyn Backend) -> T) -> T {
    #[cfg(target_os = "ios")]
    return f(&Keychain);
    #[cfg(target_os = "android")]
    {
        use tauri_plugin_gravitre_secure_store::SecureStoreExt;
        return f(&Keystore(_app.secure_store()));
    }
    #[cfg(not(any(target_os = "ios", target_os = "android")))]
    return f(&Unavailable);
}

#[tauri::command]
fn secret_get(app: tauri::AppHandle, name: String) -> Result<Option<String>, String> {
    with_store(&app, |store| get_for(store, &app.config().identifier, &name))
}

#[tauri::command]
fn secret_set(app: tauri::AppHandle, name: String, value: String) -> Result<(), String> {
    with_store(&app, |store| set_for(store, &app.config().identifier, &name, &value))
}

#[tauri::command]
fn secret_delete(app: tauri::AppHandle, name: String) -> Result<(), String> {
    with_store(&app, |store| delete_for(store, &app.config().identifier, &name))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_opener::init())
        // The phone's unlock prompt before approvals (Face ID, fingerprint or passcode). It only works on
        // iOS and Android; other builds of this crate never call it.
        .plugin(tauri_plugin_biometric::init())
        // Android Keystore-backed store for the session (no page-facing commands; see secret_*).
        .plugin(tauri_plugin_gravitre_secure_store::init())
        .plugin(tauri_plugin_gravitre_audio_session::init())
        .manage(voice_socket::VoiceSockets::default())
        .invoke_handler(tauri::generate_handler![
            secret_get,
            secret_set,
            secret_delete,
            voice_socket::voice_socket_open,
            voice_socket::voice_socket_send,
            voice_socket::voice_socket_close
        ])
        .run(tauri::generate_context!())
        .expect("error while running Gravitre");
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::HashMap;

    const PROD: &str = "app.gravitre.mobile";
    const QA: &str = "app.gravitre.mobile.qa";

    /// In-memory store that records every call it receives.
    #[derive(Default)]
    struct Recording {
        values: RefCell<HashMap<(String, String), String>>,
        calls: RefCell<Vec<String>>,
    }

    impl Backend for Recording {
        fn get(&self, service: &str, name: &str) -> Result<Option<String>, String> {
            self.calls.borrow_mut().push(format!("get {service}/{name}"));
            Ok(self.values.borrow().get(&(service.into(), name.into())).cloned())
        }
        fn set(&self, service: &str, name: &str, value: &str) -> Result<(), String> {
            self.calls.borrow_mut().push(format!("set {service}/{name}"));
            self.values.borrow_mut().insert((service.into(), name.into()), value.into());
            Ok(())
        }
        fn delete(&self, service: &str, name: &str) -> Result<(), String> {
            self.calls.borrow_mut().push(format!("delete {service}/{name}"));
            self.values.borrow_mut().remove(&(service.into(), name.into()));
            Ok(())
        }
    }

    #[test]
    fn only_the_session_and_sign_in_verifier_are_reachable() {
        let store = Recording::default();
        assert!(get_for(&store, PROD, "session").is_ok());
        assert!(get_for(&store, PROD, "signin_verifier").is_ok());
        assert!(get_for(&store, PROD, "other").is_err());
        assert!(set_for(&store, PROD, "other", "x").is_err());
        assert!(delete_for(&store, PROD, "../session").is_err());
        assert!(get_for(&store, "com.example.other", "session").is_err());
        // Refused requests never reach the store.
        assert_eq!(
            *store.calls.borrow(),
            vec!["get app.gravitre.mobile/session", "get app.gravitre.mobile/signin_verifier"]
        );
    }

    #[test]
    fn production_and_qa_keep_separate_services_and_unknown_apps_get_none() {
        assert_eq!(secret_key(PROD, "session").unwrap().0, PROD);
        assert_eq!(secret_key(QA, "session").unwrap().0, QA);
        assert_ne!(secret_key(QA, "session").unwrap().0, PROD);
        assert!(secret_key("app.gravitre.desktop", "session").is_err());

        let store = Recording::default();
        set_for(&store, QA, "session", "qa-token").unwrap();
        assert_eq!(get_for(&store, PROD, "session"), Ok(None));
        assert_eq!(get_for(&store, QA, "session"), Ok(Some("qa-token".into())));
        delete_for(&store, QA, "session").unwrap();
        assert_eq!(get_for(&store, QA, "session"), Ok(None));
    }

    #[test]
    fn without_secure_storage_a_write_is_refused_not_faked() {
        assert!(set_for(&Unavailable, PROD, "session", "token").is_err());
        assert_eq!(get_for(&Unavailable, PROD, "session"), Ok(None));
    }
}

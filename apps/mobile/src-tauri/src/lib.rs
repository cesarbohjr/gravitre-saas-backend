//! Gravitre for iOS and Android. The page does the work; this crate only opens the browser for
//! sign-in, receives the gravitre://auth link, and keeps the session tokens in secure storage.

const SECRET_SERVICE: &str = "app.gravitre.mobile";
const SECRET_NAMES: [&str; 1] = ["session"];

fn checked(name: &str) -> Result<(), String> {
    if SECRET_NAMES.contains(&name) {
        Ok(())
    } else {
        Err(format!("unknown secret {name}"))
    }
}

#[cfg(target_os = "ios")]
mod secure {
    use super::SECRET_SERVICE;

    fn entry(name: &str) -> Result<keyring::Entry, String> {
        keyring::Entry::new(SECRET_SERVICE, name).map_err(|e| e.to_string())
    }

    pub fn get(name: &str) -> Result<Option<String>, String> {
        match entry(name)?.get_password() {
            Ok(value) => Ok(Some(value)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    pub fn set(name: &str, value: &str) -> Result<(), String> {
        entry(name)?.set_password(value).map_err(|e| e.to_string())
    }

    pub fn delete(name: &str) -> Result<(), String> {
        match entry(name)?.delete_credential() {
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

    pub fn get(_name: &str) -> Result<Option<String>, String> {
        Ok(None)
    }

    pub fn set(_name: &str, _value: &str) -> Result<(), String> {
        let _ = super::SECRET_SERVICE;
        Err(UNAVAILABLE.into())
    }

    pub fn delete(_name: &str) -> Result<(), String> {
        Ok(())
    }
}

#[tauri::command]
fn secret_get(name: String) -> Result<Option<String>, String> {
    checked(&name)?;
    secure::get(&name)
}

#[tauri::command]
fn secret_set(name: String, value: String) -> Result<(), String> {
    checked(&name)?;
    secure::set(&name, &value)
}

#[tauri::command]
fn secret_delete(name: String) -> Result<(), String> {
    checked(&name)?;
    secure::delete(&name)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![secret_get, secret_set, secret_delete])
        .run(tauri::generate_context!())
        .expect("error while running Gravitre");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_session_secret_is_reachable() {
        assert!(secret_get("session".into()).is_ok());
        assert!(secret_get("other".into()).is_err());
        assert!(secret_set("other".into(), "x".into()).is_err());
        assert!(secret_delete("../session".into()).is_err());
    }

    #[cfg(not(target_os = "ios"))]
    #[test]
    fn without_secure_storage_a_write_is_refused_not_faked() {
        assert!(secret_set("session".into(), "token".into()).is_err());
        assert_eq!(secret_get("session".into()), Ok(None));
    }
}

//! Android Keystore-backed storage for the phone app's session and sign-in verifier.
//!
//! Each value is encrypted with AES-256-GCM under a key that is generated inside Android Keystore
//! and can't be exported. The ciphertext lives in app-private storage, one file per app identity,
//! bound to its identity and name, so a value can't be read back under another name or identity.
//! A value that can no longer be decrypted (for example, restored onto another device) is removed
//! and reads as absent: the app then shows the user as signed out.
//!
//! The page can't call this plugin: it registers no commands. Only the app crate calls it, after
//! its own identity and name checks.

#[cfg(target_os = "android")]
use serde::{Deserialize, Serialize};
use tauri::{
    plugin::{Builder, TauriPlugin},
    Manager, Runtime,
};

#[cfg(target_os = "android")]
const PLUGIN_IDENTIFIER: &str = "app.gravitre.securestore";

#[cfg(target_os = "android")]
#[derive(Serialize)]
struct Key<'a> {
    service: &'a str,
    name: &'a str,
}

#[cfg(target_os = "android")]
#[derive(Serialize)]
struct Entry<'a> {
    service: &'a str,
    name: &'a str,
    value: &'a str,
}

#[cfg(target_os = "android")]
#[derive(Deserialize)]
struct Value {
    value: Option<String>,
}

/// Handle to the native store. Present only on Android.
pub struct SecureStore<R: Runtime>(
    #[cfg(target_os = "android")] tauri::plugin::PluginHandle<R>,
    #[cfg(not(target_os = "android"))] std::marker::PhantomData<fn() -> R>,
);

#[cfg(target_os = "android")]
impl<R: Runtime> SecureStore<R> {
    pub fn get(&self, service: &str, name: &str) -> Result<Option<String>, String> {
        self.0
            .run_mobile_plugin::<Value>("get", Key { service, name })
            .map(|v| v.value)
            .map_err(|e| e.to_string())
    }

    pub fn set(&self, service: &str, name: &str, value: &str) -> Result<(), String> {
        self.0
            .run_mobile_plugin::<serde_json::Value>("set", Entry { service, name, value })
            .map(|_| ())
            .map_err(|e| e.to_string())
    }

    pub fn delete(&self, service: &str, name: &str) -> Result<(), String> {
        self.0
            .run_mobile_plugin::<serde_json::Value>("delete", Key { service, name })
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
}

pub trait SecureStoreExt<R: Runtime> {
    fn secure_store(&self) -> &SecureStore<R>;
}

impl<R: Runtime, T: Manager<R>> SecureStoreExt<R> for T {
    fn secure_store(&self) -> &SecureStore<R> {
        self.state::<SecureStore<R>>().inner()
    }
}

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("gravitre-secure-store")
        .setup(|app, _api| {
            #[cfg(target_os = "android")]
            let store = SecureStore(_api.register_android_plugin(PLUGIN_IDENTIFIER, "SecureStorePlugin")?);
            #[cfg(not(target_os = "android"))]
            let store = SecureStore::<R>(std::marker::PhantomData);
            app.manage(store);
            Ok(())
        })
        .build()
}

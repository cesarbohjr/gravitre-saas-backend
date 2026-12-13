//! The phone's audio session for Driving mode (FRONT-007 D4 and D5).
//!
//! iOS: `AVAudioSession` with `playAndRecord`, `voiceChat` and Bluetooth hands-free, held only while
//! a drive is active. Android: audio focus for voice communication, routed to a Bluetooth or wired
//! headset when one is connected. Both report interruptions (calls, Siri, navigation prompts), route
//! changes (the car or headset going away) and audio service resets to the page as `audio` events.
//!
//! The plugin never records, plays or stores audio: the page's Driving session does that, and
//! decides what a pause means (apps/mobile/src/lib/audio-session.ts). Behind the Driving gate:
//! nothing in the app calls it yet. Other platforms have no native side; the commands then fail and
//! the page treats the audio route as unavailable.

use tauri::{
    plugin::{Builder, TauriPlugin},
    Runtime,
};

#[cfg(target_os = "android")]
const PLUGIN_IDENTIFIER: &str = "app.gravitre.audiosession";

#[cfg(target_os = "ios")]
tauri::ios_plugin_binding!(init_plugin_gravitre_audio_session);

pub fn init<R: Runtime>() -> TauriPlugin<R> {
    Builder::new("gravitre-audio-session")
        .setup(|_app, _api| {
            #[cfg(target_os = "android")]
            _api.register_android_plugin(PLUGIN_IDENTIFIER, "AudioSessionPlugin")?;
            #[cfg(target_os = "ios")]
            _api.register_ios_plugin(init_plugin_gravitre_audio_session)?;
            Ok(())
        })
        .build()
}

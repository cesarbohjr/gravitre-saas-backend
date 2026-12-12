// The page calls these on the native side directly (Tauri routes a mobile plugin's commands to its
// Swift or Kotlin class). They only hold or release the phone's audio session; they never record,
// play or store audio.
const COMMANDS: &[&str] = &["activate", "deactivate"];

fn main() {
    tauri_plugin::Builder::new(COMMANDS)
        .android_path("android")
        .ios_path("ios")
        .build();
}

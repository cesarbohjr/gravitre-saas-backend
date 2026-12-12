// No commands are exposed to the page: only the app's own Rust code (secret_get/set/delete in
// apps/mobile/src-tauri/src/lib.rs, which checks the app identity and secret name first) calls the
// native side, through run_mobile_plugin.
const COMMANDS: &[&str] = &[];

fn main() {
    tauri_plugin::Builder::new(COMMANDS)
        .android_path("android")
        .build();
}

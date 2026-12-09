// Desktop builds of the mobile crate exist only so `cargo check` and `tauri dev` work on a laptop.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    gravitre_mobile_lib::run()
}

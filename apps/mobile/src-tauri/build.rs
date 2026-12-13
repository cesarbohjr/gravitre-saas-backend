fn main() {
    // The QA app's only Voice origin is compiled in from this variable (see voice_socket.rs).
    println!("cargo:rerun-if-env-changed=VITE_GRAVITRE_QA_API_BASE");
    tauri_build::build()
}

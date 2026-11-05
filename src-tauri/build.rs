fn main() {
    // Declares Oculiz's own custom commands (set_float_mode, set_overlay_visible,
    // resize_widget) so tauri-build auto-generates their allow-<command> ACL
    // permissions — without this, those identifiers never exist at all, and
    // referencing them in capabilities/default.json fails the build; without
    // referencing them there, remote-origin windows can never invoke them
    // ("not allowed by ACL" at runtime, silently rejected by the IPC layer).
    let attributes = tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "set_float_mode",
            "set_overlay_visible",
            "resize_widget",
            "set_quickpanel_visible",
            "set_global_hotkey",
            "get_global_hotkey",
            "show_main_window",
            "hide_for_capture",
        ]),
    );
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}

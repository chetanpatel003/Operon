# Phase 9: blocked

- **Rust tests (`cargo test`).** The build script needs `src-tauri/backend-bin`
  (made by `Oculiz_MacOS/build_mac.sh`) and bundles `../voice_models`, which in
  this worktree is a link into `~/Desktop/Operon`, a folder this phase must not
  read. Not run. This phase changes nothing in `src-tauri/`. To run it: from a
  checkout with its own `voice_models`, build the backend, then
  `cd src-tauri && cargo test`.

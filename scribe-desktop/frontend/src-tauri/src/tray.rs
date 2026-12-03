use std::sync::atomic::{AtomicBool, Ordering};
use tauri::{
    Emitter,
    image::Image,
    menu::{MenuBuilder, MenuItemBuilder, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, Runtime,
};
use tauri_plugin_shell::ShellExt;

const CHANGELOG_URL: &str =
    "https://wusool-capital.gitbook.io/docs/vttVgqrltuEtLAJkX7dL/release-notes/scribe-changelog";

// Embedded at compile time so the tray icon doesn't depend on the
// Next.js `public/` dir being present at runtime (it's dev-server/build
// output, not a bundled resource).
const TRAY_ICON_PNG: &[u8] = include_bytes!("../../public/tray-icon.png");
const RECORDING_DOT_RGB: [u8; 3] = [0xEF, 0x44, 0x44];
const PAUSED_DOT_RGB: [u8; 3] = [0xF5, 0x9E, 0x0B];

static STOP_IN_PROGRESS: AtomicBool = AtomicBool::new(false);

#[derive(Debug, Clone)]
pub enum RecordingState {
    Stopped,
    Starting,
    Recording,
    Pausing,
    Paused,
    Resuming,
    Stopping,
}

// On macOS the icon opens Scribe's own panel instead of a native menu. Recent
// macOS versions open an attached menu themselves and never report the click,
// so no menu is attached there at all.
const USES_PANEL: bool = cfg!(target_os = "macos");

pub fn create_tray<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    let tray_icon = Image::from_bytes(TRAY_ICON_PNG)?;

    let mut builder = TrayIconBuilder::with_id("main-tray")
        .tooltip("WusoolScribe")
        .icon(tray_icon)
        .on_menu_event(|app, event| handle_menu_event(app, event.id.as_ref()))
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button, button_state: MouseButtonState::Up, rect, .. } = event {
                log::info!("Tray: {:?} click", button);
                if USES_PANEL && matches!(button, MouseButton::Left | MouseButton::Right) {
                    crate::tray_panel::toggle(tray.app_handle(), rect);
                }
            }
        });
    if !USES_PANEL {
        // Start with default menu, will update with actual state after initialization
        // Pass can_record=true initially, will be updated by update_tray_menu immediately
        let menu = build_menu(app, RecordingState::Stopped, true)?;
        builder = builder.menu(&menu).show_menu_on_left_click(true);
    }
    builder.build(app)?;

    // Update tray menu with actual recording state after creation
    update_tray_menu(app);

    Ok(())
}

pub(crate) fn handle_menu_event<R: Runtime>(app: &AppHandle<R>, item_id: &str) {
    match item_id {
        "toggle_recording" => toggle_recording_handler(app),
        "pause_recording" => pause_recording_handler(app),
        "resume_recording" => resume_recording_handler(app),
        "stop_recording" => stop_recording_handler(app),
        "open_notepad" => crate::notes::notepad::open(app),
        "open_window" => focus_main_window(app),
        "settings" => {
            focus_main_window(app);
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.eval("window.location.assign('/settings')");
            }
        }
        "check_updates" => check_updates_handler(app),
        "view_changelog" => open_changelog_in_browser(app),
        "quit" => app.exit(0),
        _ => {}
    }
}
fn toggle_recording_handler<R: Runtime>(app: &AppHandle<R>) {
    focus_main_window(app);
    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move {
        if crate::is_recording().await {
            // Immediately show stopping state
            set_tray_state(&app_clone, RecordingState::Stopping);

            log::info!("Tray toggle: Stopping recording...");

            // Generate save path (same as RecordingControls.tsx)
            let data_dir = match app_clone.path().app_data_dir() {
                Ok(dir) => dir,
                Err(e) => {
                    log::error!("Failed to get app data dir: {}", e);
                    update_tray_menu_async(&app_clone).await;
                    return;
                }
            };

            let timestamp = chrono::Local::now().format("%Y-%m-%dT%H-%M-%S").to_string();
            let save_path = data_dir.join(format!("recording-{}.wav", timestamp));

            // Call Rust stop_recording command (like pause/resume pattern)
            let stop_result = crate::audio::recording_commands::stop_recording(
                app_clone.clone(),
                crate::audio::recording_commands::RecordingArgs {
                    save_path: save_path.to_string_lossy().to_string(),
                },
            )
            .await;

            // Handle result
            match stop_result {
                Ok(_) => {
                    log::info!("Tray toggle: Recording stopped successfully");

                    // Trigger frontend post-processing via event (works from any page)
                    // (SQLite save, navigation, analytics)
                    if let Err(e) = app_clone.emit("recording-stop-complete", true) {
                        log::error!("Tray toggle: Failed to emit recording-stop-complete event: {}", e);
                    }
                }
                Err(e) => {
                    log::error!("Tray toggle: Failed to stop recording: {}", e);
                    // Revert tray state on error
                    update_tray_menu_async(&app_clone).await;
                }
            }
        } else {
            start_recording_from_home(&app_clone);
        }
    });
}

/// Sends the main window home with an auto-start flag. Unlike an in-page event
/// this works from any route and even if the home page isn't mounted yet.
pub(crate) fn start_recording_from_home<R: Runtime>(app: &AppHandle<R>) {
    // Immediately show starting state
    set_tray_state(app, RecordingState::Starting);

    log::info!("Starting recording via home page auto-start");
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval("sessionStorage.setItem('autoStartRecording', 'true')"); // Set the flag to start recording automatically
        let _ = window.eval("window.location.assign('/')");
    }
}

fn pause_recording_handler<R: Runtime>(app: &AppHandle<R>) {
    // Immediately show pausing state
    set_tray_state(app, RecordingState::Pausing);

    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move {
        if let Err(e) = crate::audio::recording_commands::pause_recording(app_clone.clone()).await {
            log::error!("Failed to pause recording from tray: {}", e);
            // Revert to current state on error
            update_tray_menu_async(&app_clone).await;
        } else {
            log::info!("Recording paused from tray");
            // The pause_recording function will call update_tray_menu, so no need to call it here
        }
    });
}

fn resume_recording_handler<R: Runtime>(app: &AppHandle<R>) {
    // Immediately show resuming state
    set_tray_state(app, RecordingState::Resuming);

    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move {
        if let Err(e) = crate::audio::recording_commands::resume_recording(app_clone.clone()).await
        {
            log::error!("Failed to resume recording from tray: {}", e);
            // Revert to current state on error
            update_tray_menu_async(&app_clone).await;
        } else {
            log::info!("Recording resumed from tray");
            // The resume_recording function will call update_tray_menu, so no need to call it here
        }
    });
}

fn stop_recording_handler<R: Runtime>(app: &AppHandle<R>) {
    focus_main_window(app);
    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move { stop_and_finalize(&app_clone).await });
}

/// Stops the recording and hands off to the frontend for saving. Shared by the
/// tray, the recording pill and meeting-end auto-stop.
pub(crate) async fn stop_and_finalize<R: Runtime>(app: &AppHandle<R>) {
    // A double-click or a click racing auto-stop must not stop twice: the
    // second call would re-emit recording-stop-complete and re-run saving.
    if STOP_IN_PROGRESS.swap(true, Ordering::SeqCst) {
        return;
    }
    if crate::audio::recording_commands::is_recording().await {
        finalize_stop(app).await;
    }
    STOP_IN_PROGRESS.store(false, Ordering::SeqCst);
}

async fn finalize_stop<R: Runtime>(app: &AppHandle<R>) {
    // Immediately show stopping state
    set_tray_state(app, RecordingState::Stopping);

    log::info!("Stopping recording...");

    // Generate save path (same as RecordingControls.tsx)
    let data_dir = match app.path().app_data_dir() {
        Ok(dir) => dir,
        Err(e) => {
            log::error!("Failed to get app data dir: {}", e);
            update_tray_menu_async(app).await;
            return;
        }
    };

    let timestamp = chrono::Local::now().format("%Y-%m-%dT%H-%M-%S").to_string();
    let save_path = data_dir.join(format!("recording-{}.wav", timestamp));

    // Call Rust stop_recording command (like pause/resume pattern)
    let stop_result = crate::audio::recording_commands::stop_recording(
        app.clone(),
        crate::audio::recording_commands::RecordingArgs {
            save_path: save_path.to_string_lossy().to_string(),
        },
    )
    .await;

    // Handle result
    match stop_result {
        Ok(_) => {
            log::info!("Recording stopped successfully");

            // Trigger frontend post-processing via event (works from any page)
            // (SQLite save, navigation, analytics)
            if let Err(e) = app.emit("recording-stop-complete", true) {
                log::error!("Failed to emit recording-stop-complete event: {}", e);
            }
        }
        Err(e) => {
            log::error!("Failed to stop recording: {}", e);
            // Revert tray state on error
            update_tray_menu_async(app).await;
        }
    }
}

fn open_changelog_in_browser<R: Runtime>(app: &AppHandle<R>) {
    #[allow(deprecated)]
    if let Err(e) = app.shell().open(CHANGELOG_URL, None) {
        log::error!("Failed to open changelog: {}", e);
    }
}

/// Lets the frontend open the changelog without duplicating the URL.
#[tauri::command]
pub fn open_changelog<R: Runtime>(app: AppHandle<R>) {
    open_changelog_in_browser(&app);
}

/// Lets the frontend bring Scribe forward once a stopped recording's meeting opens.
#[tauri::command]
pub fn focus_main_window_command<R: Runtime>(app: AppHandle<R>) {
    focus_main_window(&app);
}

fn check_updates_handler<R: Runtime>(app: &AppHandle<R>) {
    focus_main_window(app);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval(
            "window.dispatchEvent(new CustomEvent('check-updates-from-tray'))"
        );
    }
}

pub fn update_tray_menu<R: Runtime>(app: &AppHandle<R>) {
    // For sync update, spawn async task to get current state
    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move {
        // Small delay to ensure recording state has been updated
        tokio::time::sleep(tokio::time::Duration::from_millis(100)).await;
        update_tray_menu_async(&app_clone).await;
    });
}

pub fn set_tray_state<R: Runtime>(app: &AppHandle<R>, state: RecordingState) {
    log::info!("Tray: Setting intermediate state: {:?}", state);
    set_tray_icon(app, &state);
    emit_panel_state(app, &state, true);
    if USES_PANEL {
        return;
    }
    // During recording state transitions, we assume recording is allowed (we're already recording)
    if let Ok(menu) = build_menu(app, state, true) {
        if let Some(tray) = app.tray_by_id("main-tray") {
            let result = tray.set_menu(Some(menu));
            log::info!("Tray: Intermediate state menu update result: {:?}", result);
        } else {
            log::warn!("Tray: Could not find tray with id 'main-tray'");
        }
    } else {
        log::error!("Tray: Failed to build menu for intermediate state");
    }
}

impl RecordingState {
    fn as_str(&self) -> &'static str {
        match self {
            RecordingState::Stopped => "stopped",
            RecordingState::Starting => "starting",
            RecordingState::Recording => "recording",
            RecordingState::Pausing => "pausing",
            RecordingState::Paused => "paused",
            RecordingState::Resuming => "resuming",
            RecordingState::Stopping => "stopping",
        }
    }
}

fn emit_panel_state<R: Runtime>(app: &AppHandle<R>, state: &RecordingState, can_record: bool) {
    let payload = crate::tray_panel::TrayPanelState { recording: state.as_str(), can_record };
    let _ = app.emit_to(crate::tray_panel::PANEL_LABEL, "tray-state-changed", payload);
}

pub(crate) async fn current_panel_state<R: Runtime>(app: &AppHandle<R>) -> crate::tray_panel::TrayPanelState {
    crate::tray_panel::TrayPanelState {
        recording: get_current_recording_state().await.as_str(),
        can_record: check_can_record(app).await,
    }
}

async fn get_current_recording_state() -> RecordingState {
    // Check if currently recording
    let is_recording = crate::audio::recording_commands::is_recording().await;
    log::info!(
        "Tray: get_current_recording_state - is_recording: {}",
        is_recording
    );

    if !is_recording {
        log::info!("Tray: Recording state is Stopped");
        return RecordingState::Stopped;
    }

    // Check if paused
    let is_paused = crate::audio::recording_commands::is_recording_paused().await;
    log::info!("Tray: is_paused: {}", is_paused);

    if is_paused {
        log::info!("Tray: Recording state is Paused");
        RecordingState::Paused
    } else {
        log::info!("Tray: Recording state is Recording");
        RecordingState::Recording
    }
}

/// Check if recording is allowed based on onboarding status and transcription model availability
/// Returns true if:
/// - Onboarding is complete (user may prefer Whisper later), OR
/// - Parakeet transcription model is ready (downloaded)
async fn check_can_record<R: Runtime>(app: &AppHandle<R>) -> bool {
    // First check if onboarding is complete
    let onboarding_complete = match crate::onboarding::load_onboarding_status(app).await {
        Ok(status) => status.completed,
        Err(e) => {
            log::warn!("Tray: Failed to load onboarding status: {}, assuming complete", e);
            true // Assume complete if we can't check (safe default)
        }
    };

    // If onboarding is complete, always allow recording
    // (user may prefer Whisper or have their own transcription setup)
    if onboarding_complete {
        return true;
    }

    // During onboarding, check if Parakeet transcription model is ready
    match crate::parakeet_engine::commands::parakeet_has_available_models().await {
        Ok(has_models) => has_models,
        Err(e) => {
            log::warn!("Tray: Failed to check Parakeet models: {}, assuming not ready", e);
            false
        }
    }
}

pub async fn update_tray_menu_async<R: Runtime>(app: &AppHandle<R>) {
    log::info!("Tray: update_tray_menu_async called");
    // Get the current recording state
    let recording_state = get_current_recording_state().await;
    log::info!("Tray: Current recording state: {:?}", recording_state);

    // Determine if recording should be allowed
    // Only block recording during incomplete onboarding when no transcription model is ready
    let can_record = check_can_record(app).await;
    log::info!("Tray: can_record: {}", can_record);

    set_tray_icon(app, &recording_state);
    emit_panel_state(app, &recording_state, can_record);
    if USES_PANEL {
        return;
    }
    if let Ok(menu) = build_menu(app, recording_state, can_record) {
        if let Some(tray) = app.tray_by_id("main-tray") {
            let result = tray.set_menu(Some(menu));
            log::info!("Tray: Menu update result: {:?}", result);
        } else {
            log::warn!("Tray: Could not find tray with id 'main-tray'");
        }
    } else {
        log::error!("Tray: Failed to build menu");
    }
}

fn set_tray_icon<R: Runtime>(app: &AppHandle<R>, state: &RecordingState) {
    let Some(tray) = app.tray_by_id("main-tray") else {
        return;
    };
    let icon = match Image::from_bytes(TRAY_ICON_PNG) {
        Ok(icon) => icon,
        Err(e) => {
            log::error!("Tray: Failed to decode tray icon: {}", e);
            return;
        }
    };
    let icon = match state {
        RecordingState::Stopped => icon,
        RecordingState::Paused => with_status_dot(&icon, PAUSED_DOT_RGB),
        _ => with_status_dot(&icon, RECORDING_DOT_RGB),
    };
    if let Err(e) = tray.set_icon(Some(icon)) {
        log::error!("Tray: Failed to set tray icon: {}", e);
    }
}

/// Draws a status dot in the icon's bottom-right corner, with a transparent
/// ring that separates it from the logo.
fn with_status_dot(icon: &Image<'_>, [r, g, b]: [u8; 3]) -> Image<'static> {
    let (width, height) = (icon.width(), icon.height());
    let mut rgba = icon.rgba().to_vec();

    // About 30% of the icon's height, so it stays visible once macOS shrinks it to menu-bar size.
    let radius = height as f32 * 0.15;
    let ring = radius * 0.3;
    let cx = width as f32 - radius - ring;
    let cy = height as f32 - radius - ring;
    let outer = radius + ring;

    let x0 = (cx - outer).max(0.0) as u32;
    let y0 = (cy - outer).max(0.0) as u32;
    for y in y0..height {
        for x in x0..width {
            let dx = x as f32 + 0.5 - cx;
            let dy = y as f32 + 0.5 - cy;
            let distance = (dx * dx + dy * dy).sqrt();
            if distance > outer {
                continue;
            }
            let coverage = (radius + 0.5 - distance).clamp(0.0, 1.0);
            let i = ((y * width + x) * 4) as usize;
            rgba[i..i + 4].copy_from_slice(&[r, g, b, (coverage * 255.0) as u8]);
        }
    }

    Image::new_owned(rgba, width, height)
}

fn build_menu<R: Runtime>(
    app: &AppHandle<R>,
    state: RecordingState,
    can_record: bool, // True if recording is allowed (onboarding complete OR transcription model ready)
) -> tauri::Result<tauri::menu::Menu<R>> {
    let mut builder = MenuBuilder::new(app);

    // If recording is not allowed (during onboarding, no transcription model), show disabled message
    if !can_record {
        builder = builder.item(
            &MenuItemBuilder::new("⏳ Downloading transcription model...")
                .enabled(false)
                .build(app)?,
        );
    } else {
        match state {
            RecordingState::Stopped => {
                builder = builder
                    .item(&MenuItemBuilder::with_id("toggle_recording", "Start Recording").build(app)?);
            }
            RecordingState::Starting => {
                builder = builder.item(
                    &MenuItemBuilder::new("🔄 Starting Recording...")
                        .enabled(false)
                        .build(app)?,
                );
            }
            RecordingState::Recording => {
                builder = builder
                    .item(&MenuItemBuilder::with_id("pause_recording", "⏸ Pause Recording").build(app)?)
                    .item(&MenuItemBuilder::with_id("stop_recording", "⏹ Stop Recording").build(app)?)
                    .item(&MenuItemBuilder::with_id("open_notepad", "Open Notepad").build(app)?);
            }
            RecordingState::Pausing => {
                builder = builder
                    .item(
                        &MenuItemBuilder::new("⏸ Pausing...")
                            .enabled(false)
                            .build(app)?,
                    )
                    .item(&MenuItemBuilder::with_id("stop_recording", "⏹ Stop Recording").build(app)?);
            }
            RecordingState::Paused => {
                builder = builder
                    .item(
                        &MenuItemBuilder::with_id("resume_recording", "▶ Resume Recording")
                            .build(app)?,
                    )
                    .item(&MenuItemBuilder::with_id("stop_recording", "⏹ Stop Recording").build(app)?)
                    .item(&MenuItemBuilder::with_id("open_notepad", "Open Notepad").build(app)?);
            }
            RecordingState::Resuming => {
                builder = builder
                    .item(
                        &MenuItemBuilder::new("▶ Resuming...")
                            .enabled(false)
                            .build(app)?,
                    )
                    .item(&MenuItemBuilder::with_id("stop_recording", "⏹ Stop Recording").build(app)?);
            }
            RecordingState::Stopping => {
                builder = builder.item(
                    &MenuItemBuilder::new("⏹ Stopping...")
                        .enabled(false)
                        .build(app)?,
                );
            }
        }
    }

    builder
        .item(&PredefinedMenuItem::separator(app)?)
        .item(&MenuItemBuilder::with_id("open_window", "Open Main Window").build(app)?)
        .item(&MenuItemBuilder::with_id("settings", "Settings").build(app)?)
        .item(&MenuItemBuilder::with_id("check_updates", "Check for Updates").build(app)?)
        .item(&MenuItemBuilder::with_id("view_changelog", "View Changelog").build(app)?)
        .item(&PredefinedMenuItem::separator(app)?)
        .item(&MenuItemBuilder::with_id("quit", "Quit").build(app)?)
        .build()
}

pub(crate) fn focus_main_window<R: Runtime>(app: &AppHandle<R>) {
    if let Some(window) = app.get_webview_window("main") {
        if let Err(e) = window.unminimize() {
            log::error!("Failed to unminimize main window: {}", e);
        }

        if let Err(e) = window.show() {
            log::error!("Failed to show main window: {}", e);
        }

        if let Err(e) = window.set_focus() {
            log::error!("Failed to focus main window: {}", e);
        }

        if let Err(e) = window.eval("window.focus()") {
            log::error!("Failed to focus main webview: {}", e);
        }
    } else {
        log::warn!("Could not find main window");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pixel(icon: &Image<'_>, x: u32, y: u32) -> [u8; 4] {
        let i = ((y * icon.width() + x) * 4) as usize;
        icon.rgba()[i..i + 4].try_into().unwrap()
    }

    #[test]
    fn status_dot_fills_bottom_right_and_leaves_logo_untouched() {
        let base = Image::from_bytes(TRAY_ICON_PNG).unwrap();
        let dotted = with_status_dot(&base, RECORDING_DOT_RGB);
        let (w, h) = (base.width(), base.height());
        let radius = h as f32 * 0.15;
        let center = (w as f32 - radius * 1.3) as u32;
        let center_y = (h as f32 - radius * 1.3) as u32;

        assert_eq!(pixel(&dotted, center, center_y), [0xEF, 0x44, 0x44, 255]);
        assert_eq!(pixel(&dotted, w / 2, h / 2), pixel(&base, w / 2, h / 2));
        assert_eq!(pixel(&dotted, 0, 0), pixel(&base, 0, 0));
    }

    #[test]
    fn status_dot_clears_a_ring_around_the_dot() {
        let base = Image::from_bytes(TRAY_ICON_PNG).unwrap();
        let dotted = with_status_dot(&base, PAUSED_DOT_RGB);
        let (w, h) = (base.width(), base.height());
        let radius = h as f32 * 0.15;
        let ring_x = (w as f32 - radius * 1.3 - radius * 1.15) as u32;
        let center_y = (h as f32 - radius * 1.3) as u32;

        assert_eq!(pixel(&dotted, ring_x, center_y)[3], 0);
    }
}

// macOS only: other platforms keep the native tray menu.

use serde::{Deserialize, Serialize};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, Runtime};
use tauri_plugin_shell::ShellExt;

pub const PANEL_LABEL: &str = "tray-panel";
pub const PANEL_WIDTH: f64 = 340.0;
const INITIAL_HEIGHT: f64 = 420.0;
const MIN_HEIGHT: f64 = 120.0;
const MAX_HEIGHT: f64 = 640.0;
/// Gap between the bottom of the menu bar icon and the panel.
const DROP_GAP: f64 = 6.0;
/// Distance kept from the screen's side edges.
const EDGE_MARGIN: f64 = 8.0;

// An icon click first hides the open panel, then arrives; it must not reopen it.
const REOPEN_GUARD: Duration = Duration::from_millis(250);

static LAST_HIDDEN: Mutex<Option<Instant>> = Mutex::new(None);
static ANCHOR: Mutex<Option<(f64, f64)>> = Mutex::new(None);

/// A screen-space rectangle in logical points.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Bounds {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

/// Top-left corner for the panel: centred under the icon, kept on screen.
pub fn panel_origin(icon: Bounds, screen: Bounds, panel_width: f64) -> (f64, f64) {
    let centred = icon.x + icon.width / 2.0 - panel_width / 2.0;
    let min_x = screen.x + EDGE_MARGIN;
    let max_x = (screen.x + screen.width - panel_width - EDGE_MARGIN).max(min_x);
    (centred.clamp(min_x, max_x), icon.y + icon.height + DROP_GAP)
}

/// Only web meeting links may be opened from the panel.
pub fn is_joinable_url(raw: &str) -> bool {
    url::Url::parse(raw)
        .map(|url| matches!(url.scheme(), "https" | "http") && url.host_str().is_some())
        .unwrap_or(false)
}

/// What the panel shows about recording; mirrors the tray icon's state.
#[derive(Debug, Clone, Serialize)]
pub struct TrayPanelState {
    pub recording: &'static str,
    pub can_record: bool,
}

/// Every action the panel can ask for. Tagged so the frontend sends `{ "type": "stop" }`.
#[derive(Debug, Clone, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum TrayPanelAction {
    StartRecording,
    PauseRecording,
    ResumeRecording,
    StopRecording,
    OpenNotepad,
    OpenWindow,
    OpenSettings,
    SignIn,
    ConnectCalendar,
    CheckUpdates,
    Quit,
    /// Starts a recording named after a calendar event.
    StartNotes { title: String },
    /// Opens the call, and starts notes too when `start_notes` is set.
    JoinMeeting { url: String, title: String, start_notes: bool },
    Close,
}

#[tauri::command]
pub async fn tray_panel_state<R: Runtime>(app: AppHandle<R>) -> TrayPanelState {
    crate::tray::current_panel_state(&app).await
}

#[tauri::command]
pub fn tray_panel_action<R: Runtime>(app: AppHandle<R>, action: TrayPanelAction) -> Result<(), String> {
    log::info!("[TrayPanel] action {:?}", action);
    hide(&app);
    match action {
        TrayPanelAction::StartRecording => crate::tray::handle_menu_event(&app, "toggle_recording"),
        TrayPanelAction::PauseRecording => crate::tray::handle_menu_event(&app, "pause_recording"),
        TrayPanelAction::ResumeRecording => crate::tray::handle_menu_event(&app, "resume_recording"),
        TrayPanelAction::StopRecording => crate::tray::handle_menu_event(&app, "stop_recording"),
        TrayPanelAction::OpenNotepad => crate::tray::handle_menu_event(&app, "open_notepad"),
        TrayPanelAction::OpenWindow => crate::tray::handle_menu_event(&app, "open_window"),
        TrayPanelAction::OpenSettings => crate::tray::handle_menu_event(&app, "settings"),
        TrayPanelAction::SignIn => open_main_at(&app, "/sign-in"),
        TrayPanelAction::ConnectCalendar => {
            let app = app.clone();
            tauri::async_runtime::spawn(async move {
                if let Err(e) = crate::calendar::start_connect(&app).await {
                    log::warn!("[TrayPanel] calendar connect failed: {e:?}");
                    // The main window explains what went wrong.
                    open_main_at(&app, "/settings?tab=calendar");
                }
            });
        }
        TrayPanelAction::CheckUpdates => crate::tray::handle_menu_event(&app, "check_updates"),
        TrayPanelAction::Quit => crate::tray::handle_menu_event(&app, "quit"),
        TrayPanelAction::StartNotes { title } => start_notes(&app, title),
        TrayPanelAction::JoinMeeting { url, title, start_notes: notes } => {
            if !is_joinable_url(&url) {
                return Err("Not a web meeting link".into());
            }
            #[allow(deprecated)]
            app.shell().open(&url, None).map_err(|e| e.to_string())?;
            if notes {
                start_notes(&app, title);
            }
        }
        TrayPanelAction::Close => {}
    }
    Ok(())
}

/// The panel sizes itself to its content; the top edge stays under the icon.
#[tauri::command]
pub fn tray_panel_resize<R: Runtime>(app: AppHandle<R>, height: f64) {
    let Some(window) = app.get_webview_window(PANEL_LABEL) else { return };
    let height = height.clamp(MIN_HEIGHT, MAX_HEIGHT);
    let _ = window.set_size(LogicalSize::new(PANEL_WIDTH, height));
    if let Some((x, y)) = *ANCHOR.lock().unwrap() {
        let _ = window.set_position(LogicalPosition::new(x, y));
    }
}

/// The main window's recorder names the recording; it is already mounted, even while hidden.
fn start_notes<R: Runtime>(app: &AppHandle<R>, title: String) {
    crate::tray::focus_main_window(app);
    if let Err(e) = app.emit_to("main", "tray-start-notes", title) {
        log::error!("[TrayPanel] failed to hand start-notes to the main window: {e}");
    }
}

fn open_main_at<R: Runtime>(app: &AppHandle<R>, path: &'static str) {
    crate::tray::focus_main_window(app);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval(format!("window.location.assign('{path}')"));
    }
}

/// Shows the panel under the icon, or hides it if it is open.
pub fn toggle<R: Runtime>(app: &AppHandle<R>, icon_rect: tauri::Rect) {
    let recently_hidden = LAST_HIDDEN
        .lock()
        .unwrap()
        .is_some_and(|at| at.elapsed() < REOPEN_GUARD);
    if recently_hidden {
        log::info!("[TrayPanel] click closed the panel");
        return;
    }

    let visible = app
        .get_webview_window(PANEL_LABEL)
        .and_then(|w| w.is_visible().ok())
        .unwrap_or(false);
    if visible {
        hide(app);
        return;
    }

    let Some(origin) = origin_for(app, icon_rect) else {
        log::warn!("[TrayPanel] no monitor for the tray icon at {icon_rect:?}");
        return;
    };
    log::info!("[TrayPanel] showing at {origin:?}");
    *ANCHOR.lock().unwrap() = Some(origin);
    show_at(app, origin);
}

fn origin_for<R: Runtime>(app: &AppHandle<R>, rect: tauri::Rect) -> Option<(f64, f64)> {
    let physical = rect.position.to_physical::<f64>(1.0);
    let monitor = app
        .monitor_from_point(physical.x, physical.y)
        .ok()
        .flatten()
        .or_else(|| app.primary_monitor().ok().flatten())?;
    let scale = monitor.scale_factor();
    let icon_pos = rect.position.to_logical::<f64>(scale);
    let icon_size = rect.size.to_logical::<f64>(scale);
    let screen_pos = monitor.position().to_logical::<f64>(scale);
    let screen_size = monitor.size().to_logical::<f64>(scale);
    Some(panel_origin(
        Bounds { x: icon_pos.x, y: icon_pos.y, width: icon_size.width, height: icon_size.height },
        Bounds { x: screen_pos.x, y: screen_pos.y, width: screen_size.width, height: screen_size.height },
        PANEL_WIDTH,
    ))
}

fn show_at<R: Runtime>(app: &AppHandle<R>, (x, y): (f64, f64)) {
    let app_clone = app.clone();
    let _ = app.run_on_main_thread(move || {
        #[cfg(target_os = "macos")]
        {
            let wry = (&app_clone as &dyn std::any::Any).downcast_ref::<AppHandle>();
            if let Some(wry) = wry {
                macos::show(wry, x, y);
            }
        }
        // Tells the page to refresh its meetings and reset which one is open.
        let _ = app_clone.emit_to(PANEL_LABEL, "tray-panel-shown", ());
    });
}

pub fn hide<R: Runtime>(app: &AppHandle<R>) {
    let app_clone = app.clone();
    let _ = app.run_on_main_thread(move || {
        #[cfg(target_os = "macos")]
        {
            use tauri_nspanel::ManagerExt;
            if let Ok(panel) = app_clone.get_webview_panel(PANEL_LABEL) {
                if panel.is_visible() {
                    panel.hide();
                    *LAST_HIDDEN.lock().unwrap() = Some(Instant::now());
                }
            }
        }
        #[cfg(not(target_os = "macos"))]
        let _ = app_clone;
    });
}

#[cfg(target_os = "macos")]
mod macos {
    use super::{hide, INITIAL_HEIGHT, PANEL_LABEL, PANEL_WIDTH};
    use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, Position, Size, WebviewUrl};
    use tauri_nspanel::{
        tauri_panel, CollectionBehavior, ManagerExt, PanelBuilder, PanelLevel, StyleMask,
    };

    tauri_panel! {
        panel!(ScribeTrayPanel {
            config: {
                can_become_key_window: true,
                can_become_main_window: false,
                is_floating_panel: true
            }
        })

        panel_event!(ScribeTrayPanelEvents {
            window_did_resign_key(notification: &NSNotification) -> ()
        })
    }

    pub(super) fn show(app: &AppHandle, x: f64, y: f64) {
        if let Ok(panel) = app.get_webview_panel(PANEL_LABEL) {
            if let Some(window) = app.get_webview_window(PANEL_LABEL) {
                let _ = window.set_position(LogicalPosition::new(x, y));
            }
            panel.show_and_make_key();
            return;
        }

        let built = PanelBuilder::<_, ScribeTrayPanel>::new(app, PANEL_LABEL)
            .url(WebviewUrl::App("tray-panel".into()))
            .size(Size::Logical(LogicalSize::new(PANEL_WIDTH, INITIAL_HEIGHT)))
            .position(Position::Logical(LogicalPosition::new(x, y)))
            .level(PanelLevel::PopUpMenu)
            .has_shadow(true)
            .transparent(true)
            .hides_on_deactivate(false)
            // Opening the panel must not bring Scribe's main window forward.
            .add_style_mask(StyleMask::empty().nonactivating_panel())
            .collection_behavior(
                CollectionBehavior::new()
                    .can_join_all_spaces()
                    .full_screen_auxiliary(),
            )
            .with_window(|window| {
                window
                    .title("")
                    .resizable(false)
                    .decorations(false)
                    .transparent(true)
                    .skip_taskbar(true)
                    .accept_first_mouse(true)
                    .disable_drag_drop_handler()
            })
            .build();

        let panel = match built {
            Ok(panel) => panel,
            Err(err) => {
                log::warn!("[TrayPanel] panel build failed: {err:?}");
                return;
            }
        };

        // Clicking anywhere else closes it, like a menu.
        let handler = ScribeTrayPanelEvents::new();
        let app_for_close = app.clone();
        handler.window_did_resign_key(move |_| hide(&app_for_close));
        panel.set_event_handler(Some(handler.as_ref()));
        panel.show_and_make_key();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCREEN: Bounds = Bounds { x: 0.0, y: 0.0, width: 1512.0, height: 982.0 };

    #[test]
    fn centres_the_panel_under_the_icon() {
        let icon = Bounds { x: 1000.0, y: 0.0, width: 30.0, height: 24.0 };
        assert_eq!(panel_origin(icon, SCREEN, 340.0), (845.0, 30.0));
    }

    #[test]
    fn keeps_the_panel_on_screen_near_the_right_edge() {
        let icon = Bounds { x: 1480.0, y: 0.0, width: 30.0, height: 24.0 };
        assert_eq!(panel_origin(icon, SCREEN, 340.0), (1164.0, 30.0));
    }

    #[test]
    fn respects_a_second_screen_offset() {
        let screen = Bounds { x: 1512.0, y: 0.0, width: 1920.0, height: 1080.0 };
        let icon = Bounds { x: 1520.0, y: 0.0, width: 30.0, height: 24.0 };
        assert_eq!(panel_origin(icon, screen, 340.0).0, 1520.0);
    }

    #[test]
    fn only_web_links_are_joinable() {
        assert!(is_joinable_url("https://meet.google.com/abc-defg-hij"));
        assert!(is_joinable_url("http://zoom.us/j/1"));
        assert!(!is_joinable_url("file:///etc/passwd"));
        assert!(!is_joinable_url("javascript:alert(1)"));
        assert!(!is_joinable_url("zoommtg://zoom.us/join"));
        assert!(!is_joinable_url("not a url"));
    }
}

// Reads the signed-in person's meetings from this build's Scribe server.

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Runtime};
use tauri_plugin_shell::ShellExt;

const REQUEST_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(15);

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct MeetingPerson {
    pub name: Option<String>,
    pub email: String,
}

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct MeetingAttendee {
    pub name: Option<String>,
    pub email: String,
    pub response: String,
    #[serde(alias = "is_self", rename(serialize = "isSelf"))]
    pub is_self: bool,
}

/// One meeting: read in the server's snake_case, handed to the frontend in camelCase.
#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct UpcomingMeeting {
    pub id: String,
    pub title: String,
    pub start: String,
    pub end: String,
    #[serde(alias = "is_all_day", rename(serialize = "isAllDay"))]
    pub is_all_day: bool,
    pub location: Option<String>,
    #[serde(alias = "join_url", rename(serialize = "joinUrl"))]
    pub join_url: Option<String>,
    pub provider: Option<String>,
    pub organizer: Option<MeetingPerson>,
    pub attendees: Vec<MeetingAttendee>,
    pub description: Option<String>,
    // Older servers send neither field, so both default.
    #[serde(default = "default_event_type", alias = "event_type", rename(serialize = "eventType"))]
    pub event_type: String,
    #[serde(default, alias = "self_response", rename(serialize = "selfResponse"))]
    pub self_response: Option<String>,
}

fn default_event_type() -> String {
    "default".to_string()
}

#[derive(Debug, Deserialize)]
struct UpcomingMeetingsResponse {
    connected: bool,
    meetings: Vec<UpcomingMeeting>,
}

/// Mirrors `UpcomingMeetingsResult` in src/types/calendar.ts.
#[derive(Debug, Serialize, PartialEq)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum UpcomingMeetingsResult {
    Connected { meetings: Vec<UpcomingMeeting> },
    NotConnected,
    SignInRequired,
}

fn upcoming_url(server_url: &str) -> String {
    // This build filters by kind itself, so it asks for declined and special events too.
    format!("{}/desktop/calendar/upcoming?include_all=true", server_url.trim_end_matches('/'))
}

fn parse_response(body: &str) -> Result<UpcomingMeetingsResult, String> {
    let parsed: UpcomingMeetingsResponse = serde_json::from_str(body)
        .map_err(|e| format!("The server returned an unexpected calendar response: {e}"))?;
    Ok(if parsed.connected {
        UpcomingMeetingsResult::Connected { meetings: parsed.meetings }
    } else {
        UpcomingMeetingsResult::NotConnected
    })
}

#[tauri::command]
pub async fn get_upcoming_meetings<R: Runtime>(
    app: AppHandle<R>,
) -> Result<UpcomingMeetingsResult, String> {
    if !crate::auth::has_session() {
        return Ok(UpcomingMeetingsResult::SignInRequired);
    }

    let client = reqwest::Client::builder()
        .timeout(REQUEST_TIMEOUT)
        .build()
        .map_err(|e| format!("Failed to create HTTP client: {e}"))?;
    let url = upcoming_url(crate::channel::server_url());
    let request = crate::auth::with_session(client.get(&url));

    let response = request.send().await.map_err(|e| {
        log::warn!("get_upcoming_meetings: failed to reach {url}: {e}");
        format!("Couldn't reach the Scribe server: {e}")
    })?;
    let status = response.status();
    let body = response.text().await.unwrap_or_default();
    if crate::auth::handle_sign_in_required(&app, status, &body) {
        return Ok(UpcomingMeetingsResult::SignInRequired);
    }
    if !status.is_success() {
        log::warn!("get_upcoming_meetings: {status}: {body}");
        return Err(format!("The Scribe server answered {status}"));
    }
    parse_response(&body)
}

/// Both windows refresh their meetings when the Google connection changes.
pub const CONNECTION_CHANGED_EVENT: &str = "calendar-connection-changed";

/// The person's Google connection as the server reports it.
#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct CalendarConnection {
    pub enabled: bool,
    pub connected: bool,
    pub status: Option<String>,
    pub email: Option<String>,
    pub issue: Option<String>,
}

#[derive(Debug, Deserialize)]
struct StartResponse {
    url: String,
}

/// Reaches the frontend as `{ code, message? }`.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(tag = "code", rename_all = "snake_case")]
pub enum CalendarConnectError {
    NoAccount,
    ConnectDisabled,
    SignInRequired,
    /// The server answered, but with an error: not a connection problem.
    ServerError { message: String },
    Network { message: String },
}

fn connection_url(server_url: &str) -> String {
    format!("{}/desktop/connections/google", server_url.trim_end_matches('/'))
}

fn http_client() -> Result<reqwest::Client, CalendarConnectError> {
    reqwest::Client::builder()
        .timeout(REQUEST_TIMEOUT)
        .build()
        .map_err(|e| CalendarConnectError::Network { message: e.to_string() })
}

/// Maps a failed answer to the error the frontend shows; signs out on `sign_in_required`.
fn failure<R: Runtime>(app: &AppHandle<R>, status: reqwest::StatusCode, body: &str) -> CalendarConnectError {
    if crate::auth::handle_sign_in_required(app, status, body) {
        return CalendarConnectError::SignInRequired;
    }
    classify_failure(status, body)
}

fn classify_failure(status: reqwest::StatusCode, body: &str) -> CalendarConnectError {
    match crate::auth::error_code(body).as_deref() {
        Some("no_account") => CalendarConnectError::NoAccount,
        Some("connect_disabled") => CalendarConnectError::ConnectDisabled,
        // A server from before calendar connect has no such route.
        _ if status == reqwest::StatusCode::NOT_FOUND => CalendarConnectError::ConnectDisabled,
        _ => CalendarConnectError::ServerError { message: format!("The Scribe server answered {status}") },
    }
}

async fn send<R: Runtime>(
    app: &AppHandle<R>,
    request: reqwest::RequestBuilder,
) -> Result<String, CalendarConnectError> {
    if !crate::auth::has_session() {
        return Err(CalendarConnectError::SignInRequired);
    }
    let response = crate::auth::with_session(request)
        .send()
        .await
        .map_err(|e| CalendarConnectError::Network { message: e.to_string() })?;
    let status = response.status();
    let body = response.text().await.unwrap_or_default();
    if status.is_success() {
        Ok(body)
    } else {
        Err(failure(app, status, &body))
    }
}

#[tauri::command]
pub async fn calendar_connection_status<R: Runtime>(
    app: AppHandle<R>,
) -> Result<CalendarConnection, CalendarConnectError> {
    let client = http_client()?;
    let body = send(&app, client.get(connection_url(crate::channel::server_url()))).await?;
    serde_json::from_str(&body).map_err(|e| CalendarConnectError::Network { message: e.to_string() })
}

/// Asks the server for a consent link and opens it; the browser finishes the rest.
pub async fn start_connect<R: Runtime>(app: &AppHandle<R>) -> Result<(), CalendarConnectError> {
    let client = http_client()?;
    let url = format!("{}/start", connection_url(crate::channel::server_url()));
    let body = send(app, client.post(url)).await?;
    let start: StartResponse =
        serde_json::from_str(&body).map_err(|e| CalendarConnectError::Network { message: e.to_string() })?;
    if !crate::tray_panel::is_joinable_url(&start.url) {
        return Err(CalendarConnectError::Network { message: "The server sent an unexpected link".into() });
    }
    #[allow(deprecated)]
    app.shell()
        .open(&start.url, None)
        .map_err(|e| CalendarConnectError::Network { message: e.to_string() })
}

#[tauri::command]
pub async fn calendar_connect<R: Runtime>(app: AppHandle<R>) -> Result<(), CalendarConnectError> {
    start_connect(&app).await
}

#[tauri::command]
pub async fn calendar_disconnect<R: Runtime>(app: AppHandle<R>) -> Result<(), CalendarConnectError> {
    let client = http_client()?;
    send(&app, client.delete(connection_url(crate::channel::server_url()))).await?;
    let _ = app.emit(CONNECTION_CHANGED_EVENT, ());
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_server_without_the_route_reads_as_connect_unavailable() {
        assert_eq!(
            classify_failure(reqwest::StatusCode::NOT_FOUND, r#"{"detail":"Not Found"}"#),
            CalendarConnectError::ConnectDisabled
        );
    }

    #[test]
    fn a_server_error_is_not_reported_as_a_connection_problem() {
        assert!(matches!(
            classify_failure(reqwest::StatusCode::INTERNAL_SERVER_ERROR, ""),
            CalendarConnectError::ServerError { .. }
        ));
        assert_eq!(
            classify_failure(reqwest::StatusCode::CONFLICT, r#"{"detail":{"code":"no_account"}}"#),
            CalendarConnectError::NoAccount
        );
    }

    #[test]
    fn reads_the_connection_view() {
        let parsed: CalendarConnection = serde_json::from_str(
            r#"{"enabled": true, "connected": true, "status": "connected", "email": "jules@wusoolcapital.com", "issue": null}"#,
        )
        .unwrap();
        assert!(parsed.connected);
        assert_eq!(parsed.email.as_deref(), Some("jules@wusoolcapital.com"));
    }

    #[test]
    fn connect_errors_reach_the_frontend_as_codes() {
        assert_eq!(
            serde_json::to_value(CalendarConnectError::NoAccount).unwrap(),
            serde_json::json!({"code": "no_account"})
        );
        assert_eq!(
            serde_json::to_value(CalendarConnectError::Network { message: "offline".into() }).unwrap(),
            serde_json::json!({"code": "network", "message": "offline"})
        );
    }

    #[test]
    fn builds_the_connection_url_without_a_double_slash() {
        assert_eq!(
            connection_url("https://dev.example.com/"),
            "https://dev.example.com/desktop/connections/google"
        );
    }

    const CONNECTED: &str = r#"{
        "connected": true,
        "meetings": [{
            "id": "seed-standup",
            "title": "Product standup",
            "start": "2026-12-03T13:00:00Z",
            "end": "2026-12-03T13:20:00Z",
            "is_all_day": false,
            "location": null,
            "join_url": "https://meet.google.com/abc-defg-hij",
            "provider": "google_meet",
            "organizer": {"name": "Layla Haddad", "email": "layla@example.com"},
            "attendees": [{"name": null, "email": "you@example.com", "response": "accepted", "is_self": true}],
            "description": "Daily check-in.",
            "event_type": "focus_time",
            "self_response": "accepted"
        }]
    }"#;

    #[test]
    fn reads_connected_meetings_and_hands_them_on_in_camel_case() {
        let result = parse_response(CONNECTED).unwrap();
        let json = serde_json::to_value(&result).unwrap();
        assert_eq!(json["status"], "connected");
        let meeting = &json["meetings"][0];
        assert_eq!(meeting["joinUrl"], "https://meet.google.com/abc-defg-hij");
        assert_eq!(meeting["isAllDay"], false);
        assert_eq!(meeting["attendees"][0]["isSelf"], true);
        assert!(meeting.get("join_url").is_none());
        assert_eq!(meeting["eventType"], "focus_time");
        assert_eq!(meeting["selfResponse"], "accepted");
    }

    #[test]
    fn a_server_without_event_kinds_reads_as_a_plain_event() {
        let older = CONNECTED
            .replace("\n            \"event_type\": \"focus_time\",", "")
            .replace(",\n            \"self_response\": \"accepted\"", "");
        let json = serde_json::to_value(parse_response(&older).unwrap()).unwrap();
        assert_eq!(json["meetings"][0]["eventType"], "default");
        assert!(json["meetings"][0]["selfResponse"].is_null());
    }

    #[test]
    fn not_connected_ignores_the_empty_list() {
        let result = parse_response(r#"{"connected": false, "meetings": []}"#).unwrap();
        assert_eq!(result, UpcomingMeetingsResult::NotConnected);
        assert_eq!(serde_json::to_value(&result).unwrap()["status"], "not_connected");
    }

    #[test]
    fn sign_in_required_reaches_the_frontend_as_its_own_status() {
        let json = serde_json::to_value(UpcomingMeetingsResult::SignInRequired).unwrap();
        assert_eq!(json, serde_json::json!({"status": "sign_in_required"}));
    }

    #[test]
    fn rejects_an_unexpected_shape() {
        assert!(parse_response(r#"{"meetings": "nope"}"#).is_err());
    }

    #[test]
    fn builds_the_url_without_a_double_slash() {
        assert_eq!(upcoming_url("https://dev.example.com/"), "https://dev.example.com/desktop/calendar/upcoming?include_all=true");
    }
}

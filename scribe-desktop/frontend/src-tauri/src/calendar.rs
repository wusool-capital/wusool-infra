// Uses the Scribe Push URL and key, so the calendar follows whichever server Scribe pushes to.

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Runtime};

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
    format!("{}/desktop/calendar/upcoming", server_url.trim_end_matches('/'))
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
    let config = crate::push::load_push_config(&app);
    // Without a server there is nowhere to read a calendar from.
    if config.server_url.trim().is_empty() {
        return Ok(UpcomingMeetingsResult::NotConnected);
    }

    let client = reqwest::Client::builder()
        .timeout(REQUEST_TIMEOUT)
        .build()
        .map_err(|e| format!("Failed to create HTTP client: {e}"))?;
    let url = upcoming_url(&config.server_url);
    let mut request = client.get(&url);
    if !config.api_key.trim().is_empty() {
        request = request.header("Authorization", format!("Bearer {}", config.api_key));
    }
    request = crate::auth::with_session(request);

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

#[cfg(test)]
mod tests {
    use super::*;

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
            "description": "Daily check-in."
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
        assert_eq!(upcoming_url("https://dev.example.com/"), "https://dev.example.com/desktop/calendar/upcoming");
    }
}

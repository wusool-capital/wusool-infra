// The system browser handles Google; a loopback listener brings the result back without a URL scheme.

use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use chrono::{DateTime, Utc};
use rand::Rng;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, Runtime};
use tauri_plugin_shell::ShellExt;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

pub const SESSION_HEADER: &str = "X-Scribe-Session";
pub const AUTH_CHANGED_EVENT: &str = "auth-changed";

const SIGN_IN_TIMEOUT: Duration = Duration::from_secs(5 * 60);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(15);
const REFRESH_EVERY: Duration = Duration::from_secs(24 * 60 * 60);
const SESSION_FILE: &str = "session.json";
// Lives in the app's own data folder, so the dev and prod apps never share a session.
static SESSION_PATH: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();

/// What a desktop call returns when nobody is signed in; the frontend shows "Sign in to continue".
pub const SIGN_IN_REQUIRED: &str = "sign_in_required";

/// Points the session file at this app's data folder; call once at startup.
pub fn init<R: Runtime>(app: &AppHandle<R>) {
    match app.path().app_data_dir() {
        Ok(dir) => {
            let _ = SESSION_PATH.set(dir.join(SESSION_FILE));
        }
        Err(e) => log::error!("auth: no app data folder, sign-in cannot be remembered: {e}"),
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct AuthUser {
    pub name: Option<String>,
    pub email: String,
}

/// `issued_at` is our own clock, so the half-life check ignores any server clock skew.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
struct StoredSession {
    session: String,
    expires_at: DateTime<Utc>,
    issued_at: DateTime<Utc>,
    user: AuthUser,
}

impl StoredSession {
    fn is_expired(&self, now: DateTime<Utc>) -> bool {
        now >= self.expires_at
    }

    fn past_half_life(&self, now: DateTime<Utc>) -> bool {
        now >= self.issued_at + (self.expires_at - self.issued_at) / 2
    }
}

#[derive(Debug, Deserialize)]
struct SessionResponse {
    session: String,
    expires_at: DateTime<Utc>,
    user: AuthUser,
}

impl SessionResponse {
    fn into_stored(self, now: DateTime<Utc>) -> StoredSession {
        StoredSession { session: self.session, expires_at: self.expires_at, issued_at: now, user: self.user }
    }
}

#[derive(Debug, Deserialize)]
struct ErrorDetail {
    code: String,
}

#[derive(Debug, Deserialize)]
struct ErrorBody {
    detail: ErrorDetail,
}

pub(crate) fn error_code(body: &str) -> Option<String> {
    serde_json::from_str::<ErrorBody>(body).ok().map(|b| b.detail.code)
}

/// Reaches the frontend as `{ code, message? }`.
#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(tag = "code", rename_all = "snake_case")]
pub enum AuthError {
    NotMember,
    GoogleFailed,
    Expired,
    Timeout,
    InvalidCode,
    Network { message: String },
    Storage { message: String },
}

pub(crate) trait SessionStore {
    fn load(&self) -> Result<Option<String>, String>;
    fn save(&self, value: &str) -> Result<(), String>;
    fn clear(&self) -> Result<(), String>;
}

/// Owner-only file, readable by any program running as you.
/// The Keychain prompts after each update without Developer ID.
struct FileStore {
    path: Option<PathBuf>,
}

impl FileStore {
    fn current() -> Self {
        Self { path: SESSION_PATH.get().cloned() }
    }

    fn path(&self) -> Result<&Path, String> {
        self.path.as_deref().ok_or_else(|| "the app data folder is not set up".to_string())
    }
}

impl SessionStore for FileStore {
    fn load(&self) -> Result<Option<String>, String> {
        match fs::read_to_string(self.path()?) {
            Ok(value) => Ok(Some(value)),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(e.to_string()),
        }
    }

    fn save(&self, value: &str) -> Result<(), String> {
        let path = self.path()?;
        if let Some(dir) = path.parent() {
            fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        }
        // Each save stages its own file, so overlapping saves never share a half-written one.
        let staged = path.with_extension(format!("{:016x}.tmp", rand::thread_rng().gen::<u64>()));
        let result = write_private(&staged, value).and_then(|()| fs::rename(&staged, path).map_err(|e| e.to_string()));
        if result.is_err() {
            let _ = fs::remove_file(&staged);
        }
        result
    }

    fn clear(&self) -> Result<(), String> {
        match fs::remove_file(self.path()?) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }
}

fn write_private(path: &Path, value: &str) -> Result<(), String> {
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(path).map_err(|e| e.to_string())?;
    std::io::Write::write_all(&mut file, value.as_bytes()).map_err(|e| e.to_string())?;
    file.sync_all().map_err(|e| e.to_string())
}

fn load_session(store: &dyn SessionStore) -> Option<StoredSession> {
    let raw = store.load().ok().flatten()?;
    serde_json::from_str(&raw).ok()
}

fn save_session(store: &dyn SessionStore, session: &StoredSession) -> Result<(), AuthError> {
    let raw = serde_json::to_string(session).map_err(|e| AuthError::Storage { message: e.to_string() })?;
    store.save(&raw).map_err(|message| AuthError::Storage { message })
}

/// The live session token, if any; an expired one is never sent.
fn is_same_session(current: Option<&StoredSession>, token: &str) -> bool {
    current.is_some_and(|c| c.session == token)
}

fn current_token(store: &dyn SessionStore, now: DateTime<Utc>) -> Option<String> {
    load_session(store).filter(|s| !s.is_expired(now)).map(|s| s.session)
}

/// True when a live session is stored; desktop calls need one.
pub fn has_session() -> bool {
    current_token(&FileStore::current(), Utc::now()).is_some()
}

/// Adds the person's session to a request to the Scribe server, when signed in.
pub fn with_session(request: reqwest::RequestBuilder) -> reqwest::RequestBuilder {
    match current_token(&FileStore::current(), Utc::now()) {
        Some(token) => request.header(SESSION_HEADER, token),
        None => request,
    }
}

/// True when the server says the session is no longer valid; the stored one is then dropped.
pub fn handle_sign_in_required<R: Runtime>(
    app: &AppHandle<R>,
    status: reqwest::StatusCode,
    body: &str,
) -> bool {
    if status != reqwest::StatusCode::UNAUTHORIZED || error_code(body).as_deref() != Some("sign_in_required") {
        return false;
    }
    sign_out(app, &FileStore::current());
    true
}

fn sign_out<R: Runtime>(app: &AppHandle<R>, store: &dyn SessionStore) {
    if let Err(e) = store.clear() {
        log::warn!("auth: failed to clear the stored session: {e}");
    }
    let _ = app.emit(AUTH_CHANGED_EVENT, Option::<AuthUser>::None);
}

fn pkce_verifier() -> String {
    const CHARSET: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~";
    let mut rng = rand::thread_rng();
    (0..64).map(|_| CHARSET[rng.gen_range(0..CHARSET.len())] as char).collect()
}

fn pkce_challenge(verifier: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(verifier.as_bytes()))
}

fn random_state() -> String {
    let bytes: [u8; 32] = rand::thread_rng().gen();
    URL_SAFE_NO_PAD.encode(bytes)
}

#[derive(Debug, PartialEq)]
enum Callback {
    /// Not the callback (a favicon, say); answer 404 and keep waiting.
    Other,
    Code(String),
    Failed(AuthError),
}

/// Reads one request line such as `GET /callback?code=..&state=.. HTTP/1.1`.
fn parse_callback(request_line: &str, expected_state: &str) -> Callback {
    let mut parts = request_line.split_whitespace();
    let (Some("GET"), Some(target)) = (parts.next(), parts.next()) else {
        return Callback::Other;
    };
    let Ok(url) = url::Url::parse(&format!("http://127.0.0.1{target}")) else {
        return Callback::Other;
    };
    if url.path() != "/callback" {
        return Callback::Other;
    }
    let query = |key: &str| url.query_pairs().find(|(k, _)| k == key).map(|(_, v)| v.into_owned());
    // A stray request (a prefetch, another process) must not end the real sign-in.
    if query("state").as_deref() != Some(expected_state) {
        return Callback::Other;
    }
    if let Some(error) = query("error") {
        return Callback::Failed(match error.as_str() {
            "not_member" => AuthError::NotMember,
            "expired" => AuthError::Expired,
            _ => AuthError::GoogleFailed,
        });
    }
    match query("code") {
        Some(code) if !code.is_empty() => Callback::Code(code),
        _ => Callback::Failed(AuthError::GoogleFailed),
    }
}

fn result_page(ok: bool) -> String {
    let (title, body) = if ok {
        ("Signed in to WusoolScribe", "You can close this tab and go back to Scribe.")
    } else {
        ("Sign-in didn't finish", "Go back to Scribe to see what happened and try again.")
    };
    format!(
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{title}</title></head>\
         <body style=\"font-family:-apple-system,sans-serif;max-width:28rem;margin:20vh auto;padding:0 1.5rem\">\
         <h1 style=\"font-size:1.25rem\">{title}</h1><p style=\"color:#555\">{body}</p></body></html>"
    )
}

async fn respond(stream: &mut tokio::net::TcpStream, status: &str, body: &str) {
    let response = format!(
        "HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes()).await;
    let _ = stream.shutdown().await;
}

async fn wait_for_callback(listener: TcpListener, state: &str) -> Result<String, AuthError> {
    loop {
        let (mut stream, _) = listener
            .accept()
            .await
            .map_err(|e| AuthError::Network { message: e.to_string() })?;
        let mut buffer = vec![0u8; 8192];
        let read = stream.read(&mut buffer).await.unwrap_or(0);
        let request = String::from_utf8_lossy(&buffer[..read]);
        let first_line = request.lines().next().unwrap_or_default();
        match parse_callback(first_line, state) {
            Callback::Other => respond(&mut stream, "404 Not Found", "").await,
            Callback::Code(code) => {
                respond(&mut stream, "200 OK", &result_page(true)).await;
                return Ok(code);
            }
            Callback::Failed(error) => {
                respond(&mut stream, "200 OK", &result_page(false)).await;
                return Err(error);
            }
        }
    }
}

fn server_url() -> String {
    crate::channel::server_url().to_string()
}

fn http_client() -> Result<reqwest::Client, AuthError> {
    reqwest::Client::builder()
        .timeout(REQUEST_TIMEOUT)
        .build()
        .map_err(|e| AuthError::Network { message: e.to_string() })
}

async fn exchange_code(server: &str, code: &str, verifier: &str) -> Result<SessionResponse, AuthError> {
    let response = http_client()?
        .post(format!("{server}/desktop/auth/token"))
        .json(&serde_json::json!({ "code": code, "code_verifier": verifier }))
        .send()
        .await
        .map_err(|e| AuthError::Network { message: e.to_string() })?;
    let status = response.status();
    let body = response.text().await.unwrap_or_default();
    if status.is_success() {
        return serde_json::from_str(&body).map_err(|e| AuthError::Network { message: e.to_string() });
    }
    Err(match error_code(&body).as_deref() {
        Some("invalid_code") => AuthError::InvalidCode,
        _ => AuthError::Network { message: format!("The Scribe server answered {status}") },
    })
}

#[tauri::command]
pub async fn auth_sign_in<R: Runtime>(app: AppHandle<R>) -> Result<AuthUser, AuthError> {
    let server = server_url();
    let listener = TcpListener::bind("127.0.0.1:0")
        .await
        .map_err(|e| AuthError::Network { message: e.to_string() })?;
    let port = listener.local_addr().map_err(|e| AuthError::Network { message: e.to_string() })?.port();

    let verifier = pkce_verifier();
    let state = random_state();
    let mut start = url::Url::parse(&format!("{server}/desktop/auth/google/start"))
        .map_err(|e| AuthError::Network { message: e.to_string() })?;
    start
        .query_pairs_mut()
        .append_pair("port", &port.to_string())
        .append_pair("state", &state)
        .append_pair("code_challenge", &pkce_challenge(&verifier));

    #[allow(deprecated)]
    app.shell()
        .open(start.as_str(), None)
        .map_err(|e| AuthError::Network { message: e.to_string() })?;

    let code = tokio::time::timeout(SIGN_IN_TIMEOUT, wait_for_callback(listener, &state))
        .await
        .map_err(|_| AuthError::Timeout)??;
    let stored = exchange_code(&server, &code, &verifier).await?.into_stored(Utc::now());
    save_session(&FileStore::current(), &stored)?;
    let _ = app.emit(AUTH_CHANGED_EVENT, Some(stored.user.clone()));
    log::info!("auth: signed in");
    Ok(stored.user)
}

#[tauri::command]
pub fn auth_status() -> Option<AuthUser> {
    load_session(&FileStore::current()).filter(|s| !s.is_expired(Utc::now())).map(|s| s.user)
}

#[tauri::command]
pub fn auth_sign_out<R: Runtime>(app: AppHandle<R>) {
    sign_out(&app, &FileStore::current());
}

/// Renews the session once it is past half its life, so daily use never hits the 30-day end.
#[tauri::command]
pub async fn auth_refresh_if_needed<R: Runtime>(app: AppHandle<R>) -> Option<AuthUser> {
    let store = FileStore::current();
    let session = load_session(&store)?;
    let now = Utc::now();
    if session.is_expired(now) {
        sign_out(&app, &store);
        return None;
    }
    if !session.past_half_life(now) {
        return Some(session.user);
    }
    let server = server_url();
    let Ok(client) = http_client() else { return Some(session.user) };
    let response = client
        .post(format!("{server}/desktop/auth/refresh"))
        .header(SESSION_HEADER, &session.session)
        .send()
        .await;
    // Offline or a server error: keep the current session and try again later.
    let Ok(response) = response else { return Some(session.user) };
    let status = response.status();
    let body = response.text().await.unwrap_or_default();
    if handle_sign_in_required(&app, status, &body) {
        return None;
    }
    let Ok(renewed) = serde_json::from_str::<SessionResponse>(&body) else { return Some(session.user) };
    // The server renews only past half-life; an unchanged token keeps its original issue time.
    if renewed.session == session.session {
        return Some(session.user);
    }
    // A sign-out or new sign-in while this request was in flight must not be overwritten.
    let current = load_session(&store);
    if !is_same_session(current.as_ref(), &session.session) {
        return current.map(|c| c.user);
    }
    let stored = renewed.into_stored(now);
    if let Err(e) = save_session(&store, &stored) {
        log::warn!("auth: failed to save the renewed session: {e:?}");
    }
    let _ = app.emit(AUTH_CHANGED_EVENT, Some(stored.user.clone()));
    Some(stored.user)
}

/// Checks the session at launch and then daily for as long as Scribe runs.
pub fn spawn_refresh_loop<R: Runtime>(app: AppHandle<R>) {
    tauri::async_runtime::spawn(async move {
        loop {
            auth_refresh_if_needed(app.clone()).await;
            tokio::time::sleep(REFRESH_EVERY).await;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[derive(Default)]
    struct MemoryStore(RefCell<Option<String>>);

    impl SessionStore for MemoryStore {
        fn load(&self) -> Result<Option<String>, String> {
            Ok(self.0.borrow().clone())
        }
        fn save(&self, value: &str) -> Result<(), String> {
            *self.0.borrow_mut() = Some(value.to_string());
            Ok(())
        }
        fn clear(&self) -> Result<(), String> {
            *self.0.borrow_mut() = None;
            Ok(())
        }
    }

    fn session(issued: DateTime<Utc>, days: i64) -> StoredSession {
        StoredSession {
            session: "token".into(),
            expires_at: issued + chrono::Duration::days(days),
            issued_at: issued,
            user: AuthUser { name: Some("Layla Haddad".into()), email: "layla@example.com".into() },
        }
    }

    #[test]
    fn pkce_challenge_matches_rfc_7636_example() {
        assert_eq!(
            pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        );
    }

    #[test]
    fn verifier_is_long_and_url_safe() {
        let verifier = pkce_verifier();
        assert_eq!(verifier.len(), 64);
        assert!(verifier.chars().all(|c| c.is_ascii_alphanumeric() || "-._~".contains(c)));
    }

    #[test]
    fn callback_with_matching_state_yields_the_code() {
        assert_eq!(
            parse_callback("GET /callback?code=abc123&state=s1 HTTP/1.1", "s1"),
            Callback::Code("abc123".into())
        );
    }

    #[test]
    fn callback_with_another_state_is_ignored_not_accepted() {
        assert_eq!(
            parse_callback("GET /callback?code=abc123&state=evil HTTP/1.1", "s1"),
            Callback::Other
        );
        assert_eq!(
            parse_callback("GET /callback?code=abc123 HTTP/1.1", "s1"),
            Callback::Other
        );
    }

    #[test]
    fn callback_errors_map_to_their_codes() {
        assert_eq!(
            parse_callback("GET /callback?error=not_member&state=s1 HTTP/1.1", "s1"),
            Callback::Failed(AuthError::NotMember)
        );
        assert_eq!(
            parse_callback("GET /callback?error=expired&state=s1 HTTP/1.1", "s1"),
            Callback::Failed(AuthError::Expired)
        );
        assert_eq!(
            parse_callback("GET /callback?error=something&state=s1 HTTP/1.1", "s1"),
            Callback::Failed(AuthError::GoogleFailed)
        );
    }

    #[test]
    fn other_requests_are_ignored() {
        assert_eq!(parse_callback("GET /favicon.ico HTTP/1.1", "s1"), Callback::Other);
        assert_eq!(parse_callback("POST /callback?code=x&state=s1 HTTP/1.1", "s1"), Callback::Other);
        assert_eq!(parse_callback("", "s1"), Callback::Other);
    }

    #[test]
    fn stored_session_round_trips_and_clears() {
        let store = MemoryStore::default();
        let now = Utc::now();
        save_session(&store, &session(now, 30)).unwrap();
        assert_eq!(load_session(&store), Some(session(now, 30)));
        assert_eq!(current_token(&store, now).as_deref(), Some("token"));
        store.clear().unwrap();
        assert_eq!(load_session(&store), None);
    }

    #[test]
    fn expired_session_is_never_sent() {
        let store = MemoryStore::default();
        let issued = Utc::now() - chrono::Duration::days(31);
        save_session(&store, &session(issued, 30)).unwrap();
        assert_eq!(current_token(&store, Utc::now()), None);
    }

    #[test]
    fn refresh_waits_for_half_life() {
        let issued = Utc::now();
        let s = session(issued, 30);
        assert!(!s.past_half_life(issued + chrono::Duration::days(14)));
        assert!(s.past_half_life(issued + chrono::Duration::days(15)));
    }

    #[test]
    fn only_sign_in_required_counts_as_signed_out() {
        assert_eq!(error_code(r#"{"detail":{"code":"sign_in_required"}}"#).as_deref(), Some("sign_in_required"));
        assert_eq!(error_code(r#"{"detail":"Invalid desktop API key"}"#), None);
    }

    #[test]
    fn auth_errors_reach_the_frontend_as_codes() {
        assert_eq!(serde_json::to_value(AuthError::NotMember).unwrap(), serde_json::json!({"code": "not_member"}));
        assert_eq!(
            serde_json::to_value(AuthError::Network { message: "x".into() }).unwrap(),
            serde_json::json!({"code": "network", "message": "x"})
        );
    }

    fn file_store(dir: &tempfile::TempDir) -> FileStore {
        FileStore { path: Some(dir.path().join("nested").join(SESSION_FILE)) }
    }

    #[test]
    fn file_store_saves_loads_overwrites_and_clears() {
        let dir = tempfile::tempdir().unwrap();
        let store = file_store(&dir);
        assert_eq!(store.load().unwrap(), None);

        store.save("first").unwrap();
        store.save("second").unwrap();
        assert_eq!(store.load().unwrap().as_deref(), Some("second"));

        store.clear().unwrap();
        store.clear().unwrap();
        assert_eq!(store.load().unwrap(), None);
    }

    #[cfg(unix)]
    #[test]
    fn file_store_is_readable_only_by_its_owner_and_leaves_no_temp_file() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let store = file_store(&dir);
        store.save("secret").unwrap();
        store.save("secret again").unwrap();

        let path = store.path().unwrap().to_path_buf();
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(fs::read_dir(path.parent().unwrap()).unwrap().count(), 1);
    }

    #[test]
    fn overlapping_saves_never_leave_a_mixed_session() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("nested").join(SESSION_FILE);
        let values: Vec<String> = (0..8).map(|i| format!("{{\"session\":\"{i}\"}}").repeat(500)).collect();
        let handles: Vec<_> = values
            .iter()
            .cloned()
            .map(|value| {
                let store = FileStore { path: Some(path.clone()) };
                std::thread::spawn(move || store.save(&value))
            })
            .collect();
        for handle in handles {
            handle.join().unwrap().unwrap();
        }

        let saved = fs::read_to_string(&path).unwrap();
        assert!(values.contains(&saved));
        assert_eq!(fs::read_dir(path.parent().unwrap()).unwrap().count(), 1);
    }

    #[test]
    fn a_renewal_is_dropped_when_the_stored_session_changed_meanwhile() {
        let stored = |token: &str| StoredSession {
            session: token.into(),
            expires_at: Utc::now(),
            issued_at: Utc::now(),
            user: AuthUser { name: None, email: "a@example.com".into() },
        };
        assert!(is_same_session(Some(&stored("one")), "one"));
        assert!(!is_same_session(Some(&stored("two")), "one"));
        assert!(!is_same_session(None, "one"));
    }

    #[test]
    fn dev_and_prod_apps_use_different_bundle_ids_and_so_different_session_files() {
        let identifier = |config: &str| {
            serde_json::from_str::<serde_json::Value>(config).unwrap()["identifier"].as_str().unwrap().to_string()
        };
        let prod = identifier(include_str!("../tauri.conf.json"));
        let dev = identifier(include_str!("../tauri.dev.conf.json"));
        assert_ne!(prod, dev);
        assert!(dev.ends_with(".dev"));
    }

    #[test]
    fn file_store_without_a_data_folder_says_so_instead_of_panicking() {
        let store = FileStore { path: None };
        assert!(store.load().is_err());
        assert!(store.save("x").is_err());
    }

    #[test]
    fn no_scribe_server_call_sends_the_old_shared_key() {
        // Built from parts so this test doesn't match itself.
        let needle = format!("{}{}", "Bear", "er {}");
        // Every module that talks to the Scribe server; api.rs is the legacy local-backend client.
        let src = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("src");
        let files = ["push/mod.rs", "calendar.rs", "feedback/mod.rs", "auth.rs", "tray_panel.rs"];
        let hits: Vec<&str> = files
            .into_iter()
            .filter(|f| std::fs::read_to_string(src.join(f)).unwrap().contains(&needle))
            .collect();
        assert!(hits.is_empty(), "these files still send a Bearer key: {hits:?}");
    }
}

// The release channel and its Scribe server are fixed at build time (see build.rs).

use serde::Serialize;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Channel {
    Dev,
    Prod,
}

pub fn channel() -> Channel {
    if env!("SCRIBE_CHANNEL") == "prod" {
        Channel::Prod
    } else {
        Channel::Dev
    }
}

/// The Scribe server this build talks to, without a trailing slash.
pub fn server_url() -> &'static str {
    env!("SCRIBE_SERVER_URL")
}

#[derive(Debug, Serialize)]
pub struct AppChannel {
    pub channel: Channel,
    pub server_url: &'static str,
}

#[tauri::command]
pub fn app_channel() -> AppChannel {
    AppChannel { channel: channel(), server_url: server_url() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_baked_url_has_no_trailing_slash() {
        assert!(!server_url().is_empty());
        assert!(!server_url().ends_with('/'));
    }
}

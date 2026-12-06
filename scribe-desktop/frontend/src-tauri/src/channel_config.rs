// Shared by build.rs and the app, so the URL a channel gets is decided in one place.

pub const PROD_SERVER_URL: &str = "https://toolkit-3-69-122-231.sslip.io";
pub const DEV_SERVER_URL: &str = "https://63-184-6-136.sslip.io";

/// `dev` unless `prod` is named; anything else is a mistake worth failing the build on.
pub fn resolve_channel(raw: Option<&str>) -> Result<&'static str, String> {
    match raw {
        Some("prod") => Ok("prod"),
        Some("dev") | None => Ok("dev"),
        Some(other) => Err(format!("SCRIBE_CHANNEL must be dev or prod, not {other}")),
    }
}

/// An explicit override (a local server) wins over the channel's own server.
pub fn resolve_server_url(channel: &str, override_url: Option<&str>) -> String {
    let url = match override_url.map(str::trim).filter(|u| !u.is_empty()) {
        Some(url) => url,
        None if channel == "prod" => PROD_SERVER_URL,
        None => DEV_SERVER_URL,
    };
    url.trim_end_matches('/').to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_channel_gets_its_own_server() {
        assert_eq!(resolve_server_url("prod", None), PROD_SERVER_URL);
        assert_eq!(resolve_server_url("dev", None), DEV_SERVER_URL);
    }

    #[test]
    fn an_override_wins_and_loses_its_trailing_slash() {
        assert_eq!(resolve_server_url("prod", Some("http://localhost:8080/")), "http://localhost:8080");
        assert_eq!(resolve_server_url("dev", Some("  ")), DEV_SERVER_URL);
    }

    #[test]
    fn channel_defaults_to_dev_and_refuses_typos() {
        assert_eq!(resolve_channel(None), Ok("dev"));
        assert_eq!(resolve_channel(Some("prod")), Ok("prod"));
        assert!(resolve_channel(Some("production")).is_err());
    }
}

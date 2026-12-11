//! The last check before a link reaches the operating system. The page applies the same rules
//! (src/lib/links.ts); this repeats them so a compromised or buggy page still can't hand the OS a
//! `file:`, `javascript:` or custom-scheme link, or one that hides its real host behind a username.

const DEFAULT_APP_BASE: &str = "https://gravitre.app";

/// True for hosts where plain http is allowed: a local development server only.
fn is_local(host: &str) -> bool {
    host == "localhost" || host == "127.0.0.1"
}

/// The scheme, host (without port) and the rest of an http(s) URL; None for anything else.
fn split(url: &str) -> Option<(&str, &str, &str)> {
    let (scheme, rest) = if let Some(rest) = url.strip_prefix("https://") {
        ("https", rest)
    } else if let Some(rest) = url.strip_prefix("http://") {
        ("http", rest)
    } else {
        return None;
    };
    let end = rest.find(|c| c == '/' || c == '?' || c == '#').unwrap_or(rest.len());
    let authority = &rest[..end];
    // A username or password is how a link disguises the host it really opens.
    if authority.is_empty() || authority.contains('@') || authority.contains('\\') {
        return None;
    }
    let host = match authority.rsplit_once(':') {
        Some((host, port)) if !port.is_empty() && port.chars().all(|c| c.is_ascii_digit()) => host,
        Some(_) => return None,
        None => authority,
    };
    if host.is_empty() {
        return None;
    }
    Some((scheme, host, &rest[end..]))
}

/// An absolute URL the OS may open, or None.
fn allowed_absolute(url: &str) -> Option<String> {
    if url.chars().any(|c| c.is_control() || c.is_whitespace()) {
        return None;
    }
    let (scheme, host, _) = split(url)?;
    if scheme == "http" && !is_local(&host.to_ascii_lowercase()) {
        return None;
    }
    Some(url.to_string())
}

/// The web app's origin: GRAVITRE_APP_BASE when it is itself safe, otherwise gravitre.app.
pub fn app_base(configured: Option<&str>) -> String {
    configured
        .and_then(|value| allowed_absolute(value.trim().trim_end_matches('/')))
        .unwrap_or_else(|| DEFAULT_APP_BASE.to_string())
}

/// Resolves what the page asked to open: a path ("/runs/1") on the web app, or an absolute
/// https link. Returns None, opening nothing, for anything else.
pub fn resolve(base: &str, target: &str) -> Option<String> {
    let target = target.trim();
    if target.starts_with('/') && !target.starts_with("//") {
        return allowed_absolute(&format!("{}{}", base.trim_end_matches('/'), target));
    }
    allowed_absolute(target)
}

#[cfg(test)]
mod tests {
    use super::*;

    const BASE: &str = "https://gravitre.app";

    #[test]
    fn opens_paths_on_the_web_app() {
        assert_eq!(resolve(BASE, "/runs/1?ws=org_a").as_deref(), Some("https://gravitre.app/runs/1?ws=org_a"));
    }

    #[test]
    fn opens_https_links() {
        assert_eq!(resolve(BASE, "https://app.hubspot.com/x").as_deref(), Some("https://app.hubspot.com/x"));
        assert_eq!(resolve(BASE, "http://localhost:3000/home").as_deref(), Some("http://localhost:3000/home"));
    }

    /// FRONT-006: the page builds Settings › Clients as an absolute URL on the session's own web
    /// origin, tagged with the workspace and environment. The OS must get it byte for byte: a
    /// dropped `ws` or `env` would open the web page for whatever workspace the browser has.
    #[test]
    fn keeps_the_workspace_tag_on_a_session_origin_link() {
        let clients = "https://staging.gravitre.app/settings/clients?ws=org_msp_a&env=staging";
        assert_eq!(resolve(BASE, clients).as_deref(), Some(clients));
        let local = "http://localhost:3000/settings/clients?ws=org_msp_a&env=production";
        assert_eq!(resolve(BASE, local).as_deref(), Some(local));
    }

    #[test]
    fn refuses_everything_else() {
        for target in [
            "javascript:alert(1)",
            "file:///etc/passwd",
            "data:text/html,x",
            "gravitre://auth?access_token=x",
            "mailto:someone@example.com",
            "http://example.com/",
            "https://user:pass@example.com/",
            "https://gravitre.app@evil.example/",
            "//evil.example/",
            "https://",
            "https://:443/",
            "https://example.com:abc/",
            "https://exa mple.com/",
            "https://example.com/\u{0}",
            "https:\\\\evil.example",
            "",
        ] {
            assert_eq!(resolve(BASE, target), None, "{target}");
        }
    }

    #[test]
    fn never_trusts_an_unsafe_configured_base() {
        assert_eq!(app_base(Some("javascript:alert(1)")), "https://gravitre.app");
        assert_eq!(app_base(Some("http://evil.example")), "https://gravitre.app");
        assert_eq!(app_base(Some("http://localhost:3000/")), "http://localhost:3000");
        assert_eq!(app_base(None), "https://gravitre.app");
    }
}

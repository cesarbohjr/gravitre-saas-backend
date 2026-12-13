//! Driving mode's socket to Voice (FRONT-007 D1). Voice's contract puts the bearer token in an
//! Authorization header, and a web view's WebSocket can't set headers. Putting the token in the
//! query instead would let it end up in proxy and server logs. So the phone opens the socket here and
//! sends the header itself. Behind the gate: nothing in the app opens it yet.
//!
//! This code runs outside the page's CSP, so it checks the target itself before the token goes
//! anywhere:
//! - `wss` only, to the one Voice origin approved for this app identity and build: the production
//!   app (app.gravitre.mobile) only Gravitre's production API, the QA app (app.gravitre.mobile.qa)
//!   only the QA API origin it was built with, and any other identity nothing. These are the same
//!   origins as the page's build profile (`PRODUCTION_PROFILE` / `VITE_GRAVITRE_QA_API_BASE`). A
//!   wildcard such as *.up.railway.app would reach any Railway app, not only Gravitre's, so none is
//!   accepted. A debug build also allows `ws://localhost`, like `devCsp`.
//! - Every check happens before the token is read: an unsupported destination gets no connection
//!   and no credential.
//! - Only Voice's socket path, with no credentials or token in the URL.
//! - A token that is a single header value (no line breaks).
//!
//! Text frames only, in and out: it never records, stores or replays anything. A closed socket
//! can't be written to again, and at most two sockets are open at once (a reconnect overlaps briefly).

use std::collections::HashMap;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex};

use futures_util::{SinkExt, StreamExt};
use serde::Serialize;
use tauri::ipc::Channel;
use tauri::Url;
use tokio::sync::mpsc;
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::http::HeaderValue;
use tokio_tungstenite::tungstenite::protocol::frame::coding::CloseCode;
use tokio_tungstenite::tungstenite::protocol::CloseFrame;
use tokio_tungstenite::tungstenite::Message;

const VOICE_PATH: &str = "/api/voice/pipecat/ws";
const MAX_OPEN: usize = 2;

/// Gravitre's production API: the production app's only Voice origin (`PRODUCTION_PROFILE.apiBase`).
pub const PRODUCTION_VOICE_HOST: &str = "gravitre-saas-backend-production.up.railway.app";
const PRODUCTION_ID: &str = "app.gravitre.mobile";
const QA_ID: &str = "app.gravitre.mobile.qa";
/// Origins a QA build must never be pointed at (the page's profile refuses them too).
const PRODUCTION_HOSTS: [&str; 3] = [PRODUCTION_VOICE_HOST, "gravitre.app", "www.gravitre.app"];

/// The host of a QA API origin, if it is a plain https origin that isn't production.
fn qa_host(raw: &str) -> Option<String> {
    let url = Url::parse(raw.trim()).ok()?;
    let host = url.host_str()?.to_ascii_lowercase();
    let plain = url.scheme() == "https"
        && url.username().is_empty()
        && url.password().is_none()
        && url.port().is_none()
        && matches!(url.path(), "" | "/")
        && url.query().is_none()
        && url.fragment().is_none();
    (plain && !PRODUCTION_HOSTS.contains(&host.as_str())).then_some(host)
}

/// The one Voice host this app identity may open, or none.
pub fn approved_voice_host(identifier: &str, qa_api_base: Option<&str>) -> Option<String> {
    match identifier {
        PRODUCTION_ID => Some(PRODUCTION_VOICE_HOST.to_string()),
        QA_ID => qa_api_base.and_then(qa_host),
        _ => None,
    }
}

/// This build's QA API origin, from the same build variable the page's profile reads.
pub const BUILD_QA_API_BASE: Option<&str> = option_env!("VITE_GRAVITRE_QA_API_BASE");

/// The URL the socket may be opened to, or why not.
pub fn voice_socket_target(
    raw: &str,
    approved: Option<&str>,
    allow_localhost: bool,
) -> Result<Url, String> {
    let url = Url::parse(raw).map_err(|_| "not a URL".to_string())?;
    let host = url.host_str().unwrap_or("").to_ascii_lowercase();
    let local = allow_localhost && (host == "localhost" || host == "127.0.0.1");
    match url.scheme() {
        "wss" => {}
        "ws" if local => {}
        _ => return Err("only wss to Gravitre".into()),
    }
    let pinned = approved.is_some_and(|a| a == host) && url.port().is_none();
    if !(pinned || local) {
        return Err("not this build's Voice origin".into());
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err("credentials in the URL".into());
    }
    if url.path() != VOICE_PATH {
        return Err("not Voice's socket".into());
    }
    if url.fragment().is_some() {
        return Err("fragment in the URL".into());
    }
    if url.query_pairs().any(|(k, _)| {
        matches!(
            k.to_ascii_lowercase().as_str(),
            "access_token" | "token" | "authorization"
        )
    }) {
        return Err("token in the URL".into());
    }
    Ok(url)
}

/// The header value for a token, or why not.
pub fn bearer(token: &str) -> Result<HeaderValue, String> {
    if token.is_empty() || token.chars().any(|c| c.is_control() || c == ' ') {
        return Err("not a token".into());
    }
    HeaderValue::from_str(&format!("Bearer {token}")).map_err(|_| "not a token".into())
}

#[derive(Clone, Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum SocketEvent {
    Open,
    Message { text: String },
    Close { code: u16, reason: String },
}

enum Out {
    Text(String),
    Close(u16),
}

type Open = Arc<Mutex<HashMap<u32, mpsc::UnboundedSender<Out>>>>;

#[derive(Default)]
pub struct VoiceSockets {
    next: AtomicU32,
    open: Open,
}

#[tauri::command]
pub async fn voice_socket_open<R: tauri::Runtime>(
    app: tauri::AppHandle<R>,
    state: tauri::State<'_, VoiceSockets>,
    url: String,
    token: String,
    on_event: Channel<SocketEvent>,
) -> Result<u32, String> {
    let approved = approved_voice_host(&app.config().identifier, BUILD_QA_API_BASE);
    let target = voice_socket_target(&url, approved.as_deref(), cfg!(debug_assertions))?;
    let auth = bearer(&token)?;
    let (tx, rx) = mpsc::unbounded_channel();
    let id = {
        let mut open = state.open.lock().map_err(|_| "busy")?;
        if open.len() >= MAX_OPEN {
            return Err("too many sockets".into());
        }
        let id = state.next.fetch_add(1, Ordering::Relaxed) + 1;
        open.insert(id, tx);
        id
    };
    let mut request = target
        .as_str()
        .into_client_request()
        .map_err(|e| e.to_string())?;
    request.headers_mut().insert("Authorization", auth);
    let open = state.open.clone();
    let remove = move || {
        if let Ok(mut m) = open.lock() {
            m.remove(&id);
        }
    };
    tauri::async_runtime::spawn(run(request, rx, on_event, remove));
    Ok(id)
}

async fn run(
    request: tokio_tungstenite::tungstenite::handshake::client::Request,
    mut rx: mpsc::UnboundedReceiver<Out>,
    events: Channel<SocketEvent>,
    remove: impl FnOnce(),
) {
    let ws = match tokio_tungstenite::connect_async(request).await {
        Ok((ws, _)) => ws,
        Err(_) => {
            // No detail about the request goes back to the page (it held the token).
            let _ = events.send(SocketEvent::Close {
                code: 1006,
                reason: String::new(),
            });
            remove();
            return;
        }
    };
    let _ = events.send(SocketEvent::Open);
    let (mut sink, mut stream) = ws.split();
    let (code, reason) = loop {
        tokio::select! {
            out = rx.recv() => match out {
                Some(Out::Text(t)) => {
                    if sink.send(Message::Text(t.into())).await.is_err() { break (1006, String::new()); }
                }
                closing => {
                    // The page's code when it is one a client may send; a normal close otherwise.
                    let code = match closing {
                        Some(Out::Close(c)) if c == 1000 || (3000..=4999).contains(&c) => c,
                        _ => 1000,
                    };
                    let _ = sink.send(Message::Close(Some(CloseFrame { code: CloseCode::from(code), reason: "".into() }))).await;
                    break (code, String::new());
                }
            },
            msg = stream.next() => match msg {
                Some(Ok(Message::Text(t))) => { let _ = events.send(SocketEvent::Message { text: t.to_string() }); }
                Some(Ok(Message::Close(frame))) => {
                    let (c, r) = frame.map(|f| (u16::from(f.code), f.reason.to_string())).unwrap_or((1005, String::new()));
                    break (c, r);
                }
                Some(Ok(_)) => {}
                Some(Err(_)) | None => break (1006, String::new()),
            },
        }
    };
    let _ = events.send(SocketEvent::Close { code, reason });
    remove();
}

#[tauri::command]
pub fn voice_socket_send(
    state: tauri::State<'_, VoiceSockets>,
    id: u32,
    text: String,
) -> Result<(), String> {
    let open = state.open.lock().map_err(|_| "busy")?;
    let tx = open.get(&id).ok_or("closed")?;
    tx.send(Out::Text(text)).map_err(|_| "closed".to_string())
}

#[tauri::command]
pub fn voice_socket_close(
    state: tauri::State<'_, VoiceSockets>,
    id: u32,
    code: u16,
) -> Result<(), String> {
    let mut open = state.open.lock().map_err(|_| "busy")?;
    if let Some(tx) = open.remove(&id) {
        let _ = tx.send(Out::Close(code));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const PROD: Option<&str> = Some(PRODUCTION_VOICE_HOST);

    #[test]
    fn production_opens_only_its_own_voice_origin_over_wss() {
        for ok in [
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws?org_id=o&conversation_id=c",
            "wss://GRAVITRE-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
        ] {
            assert!(voice_socket_target(ok, PROD, false).is_ok(), "{ok}");
        }
        for bad in [
            // Hosts the old wildcard rule accepted: not this build's approved Voice origin.
            "wss://someone-else.up.railway.app/api/voice/pipecat/ws",
            "wss://evil-gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "wss://x.gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-staging.up.railway.app/api/voice/pipecat/ws",
            "wss://api.gravitre.app/api/voice/pipecat/ws",
            "wss://gravitre.app/api/voice/pipecat/ws",
            "wss://www.gravitre.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app:8443/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app.evil.example/api/voice/pipecat/ws",
            "wss://evil.example/api/voice/pipecat/ws",
            "ws://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "https://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app/api/other",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws/../x",
            "wss://u:p@gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws?access_token=t",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws?Token=t",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws#x",
            "ws://localhost:8000/api/voice/pipecat/ws",
            "not a url",
        ] {
            assert!(voice_socket_target(bad, PROD, false).is_err(), "{bad}");
        }
    }

    #[test]
    fn each_app_identity_has_exactly_its_own_voice_origin() {
        assert_eq!(
            approved_voice_host("app.gravitre.mobile", None).as_deref(),
            Some(PRODUCTION_VOICE_HOST)
        );
        // The production app ignores a QA origin, even if one leaked into its build.
        assert_eq!(
            approved_voice_host("app.gravitre.mobile", Some("https://qa-api.gravitre.test"))
                .as_deref(),
            Some(PRODUCTION_VOICE_HOST)
        );
        assert_eq!(
            approved_voice_host(
                "app.gravitre.mobile.qa",
                Some("https://qa-api.gravitre.test/")
            )
            .as_deref(),
            Some("qa-api.gravitre.test")
        );
        for qa_bad in [
            None,
            Some(""),
            Some("http://qa-api.gravitre.test"),
            Some("https://gravitre-saas-backend-production.up.railway.app"),
            Some("https://gravitre.app"),
            Some("https://www.gravitre.app"),
            Some("https://u:p@qa-api.gravitre.test"),
            Some("https://qa-api.gravitre.test:8443"),
            Some("https://qa-api.gravitre.test/api"),
            Some("not a url"),
        ] {
            assert_eq!(
                approved_voice_host("app.gravitre.mobile.qa", qa_bad),
                None,
                "{qa_bad:?}"
            );
        }
        assert_eq!(
            approved_voice_host(
                "app.gravitre.mobile.dev",
                Some("https://qa-api.gravitre.test")
            ),
            None
        );
        assert_eq!(approved_voice_host("", None), None);

        let qa = approved_voice_host(
            "app.gravitre.mobile.qa",
            Some("https://qa-api.gravitre.test"),
        );
        assert!(voice_socket_target(
            "wss://qa-api.gravitre.test/api/voice/pipecat/ws",
            qa.as_deref(),
            false
        )
        .is_ok());
        assert!(voice_socket_target(
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            qa.as_deref(),
            false
        )
        .is_err());
        // No approved origin: nothing opens, whatever the URL.
        assert!(voice_socket_target(
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws",
            None,
            false
        )
        .is_err());
    }

    #[test]
    fn localhost_only_in_debug() {
        assert!(
            voice_socket_target("ws://localhost:8000/api/voice/pipecat/ws", PROD, true).is_ok()
        );
        assert!(
            voice_socket_target("ws://localhost:8000/api/voice/pipecat/ws", None, true).is_ok()
        );
        assert!(voice_socket_target("ws://evil.example/api/voice/pipecat/ws", PROD, true).is_err());
        assert!(
            voice_socket_target("ws://localhost:8000/api/voice/pipecat/ws", PROD, false).is_err()
        );
    }

    async fn next(rx: &mut mpsc::UnboundedReceiver<String>) -> String {
        tokio::time::timeout(std::time::Duration::from_secs(5), rx.recv())
            .await
            .unwrap()
            .unwrap()
    }

    /// The socket against a local server: the token arrives as a header (never in the URL), text
    /// frames go both ways, and the page's close reaches the server as a normal close.
    #[tokio::test(flavor = "multi_thread")]
    async fn sends_the_token_as_a_header_and_relays_text_frames() {
        use tokio_tungstenite::tungstenite::handshake::server::{Request, Response};
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let (seen_tx, mut seen_rx) = mpsc::unbounded_channel::<String>();
        tokio::spawn(async move {
            let (tcp, _) = listener.accept().await.unwrap();
            let seen = seen_tx.clone();
            let mut ws =
                tokio_tungstenite::accept_hdr_async(tcp, move |req: &Request, res: Response| {
                    let auth = req
                        .headers()
                        .get("authorization")
                        .map(|v| v.to_str().unwrap().to_string())
                        .unwrap_or_default();
                    seen.send(format!("auth={auth} uri={}", req.uri())).unwrap();
                    Ok(res)
                })
                .await
                .unwrap();
            ws.send(Message::Text(r#"{"type":"session.ready"}"#.into()))
                .await
                .unwrap();
            while let Some(Ok(m)) = ws.next().await {
                match m {
                    Message::Text(t) => seen_tx.send(format!("text={t}")).unwrap(),
                    Message::Close(f) => {
                        seen_tx
                            .send(format!(
                                "close={}",
                                f.map(|f| u16::from(f.code)).unwrap_or(0)
                            ))
                            .unwrap();
                        break;
                    }
                    _ => {}
                }
            }
        });

        let url = format!("ws://localhost:{port}/api/voice/pipecat/ws?org_id=org-a");
        let target = voice_socket_target(&url, None, true).unwrap();
        let mut request = target.as_str().into_client_request().unwrap();
        request
            .headers_mut()
            .insert("Authorization", bearer("tok-1").unwrap());
        let (ev_tx, mut ev_rx) = mpsc::unbounded_channel::<String>();
        let events: Channel<SocketEvent> = Channel::new(move |body| {
            if let tauri::ipc::InvokeResponseBody::Json(j) = body {
                ev_tx.send(j).unwrap();
            }
            Ok(())
        });
        let (tx, rx) = mpsc::unbounded_channel();
        let removed = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let flag = removed.clone();
        let task = tokio::spawn(run(request, rx, events, move || {
            flag.store(true, Ordering::SeqCst)
        }));

        assert_eq!(
            next(&mut seen_rx).await,
            "auth=Bearer tok-1 uri=/api/voice/pipecat/ws?org_id=org-a"
        );
        assert_eq!(next(&mut ev_rx).await, r#"{"kind":"open"}"#);
        assert_eq!(
            next(&mut ev_rx).await,
            r#"{"kind":"message","text":"{\"type\":\"session.ready\"}"}"#
        );
        tx.send(Out::Text(r#"{"type":"audio"}"#.into())).unwrap();
        assert_eq!(next(&mut seen_rx).await, r#"text={"type":"audio"}"#);
        tx.send(Out::Close(1000)).unwrap();
        assert_eq!(next(&mut seen_rx).await, "close=1000");
        task.await.unwrap();
        assert!(removed.load(Ordering::SeqCst));
        let close = next(&mut ev_rx).await;
        assert!(
            close.starts_with(r#"{"kind":"close","code":1000"#),
            "{close}"
        );
    }

    /// A server that refuses or isn't there: the page hears a 1006 close with no detail, and the
    /// entry is removed so nothing can be written to it.
    #[tokio::test(flavor = "multi_thread")]
    async fn a_failed_connection_reports_only_a_close() {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let request = format!("ws://localhost:{port}/api/voice/pipecat/ws")
            .into_client_request()
            .unwrap();
        let (ev_tx, mut ev_rx) = mpsc::unbounded_channel::<String>();
        let events: Channel<SocketEvent> = Channel::new(move |body| {
            if let tauri::ipc::InvokeResponseBody::Json(j) = body {
                ev_tx.send(j).unwrap();
            }
            Ok(())
        });
        let (_tx, rx) = mpsc::unbounded_channel();
        let removed = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let flag = removed.clone();
        run(request, rx, events, move || {
            flag.store(true, Ordering::SeqCst)
        })
        .await;
        assert_eq!(
            ev_rx.recv().await.unwrap(),
            r#"{"kind":"close","code":1006,"reason":""}"#
        );
        assert!(removed.load(Ordering::SeqCst));
    }

    #[test]
    fn the_token_is_one_header_value() {
        assert_eq!(bearer("abc.def-1").unwrap(), "Bearer abc.def-1");
        for bad in ["", "a b", "a\r\nX-Evil: 1", "a\n", "a\u{0}"] {
            assert!(bearer(bad).is_err(), "{bad:?}");
        }
    }
}

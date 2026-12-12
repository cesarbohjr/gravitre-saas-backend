//! Driving mode's socket to Voice (FRONT-007 D1). Voice's contract puts the bearer token in an
//! Authorization header, and a web view's WebSocket can't set headers. Putting the token in the
//! query instead would let it end up in proxy and server logs. So the phone opens the socket here and
//! sends the header itself. Behind the gate: nothing in the app opens it yet.
//!
//! This code runs outside the page's CSP, so it checks the target itself before the token goes
//! anywhere:
//! - `wss` only, to the same hosts the CSP allows (gravitre.app, *.gravitre.app, *.up.railway.app).
//!   A debug build also allows `ws://localhost`, like `devCsp`.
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

/// The URL the socket may be opened to, or why not.
pub fn voice_socket_target(raw: &str, allow_localhost: bool) -> Result<Url, String> {
    let url = Url::parse(raw).map_err(|_| "not a URL".to_string())?;
    let host = url.host_str().unwrap_or("").to_ascii_lowercase();
    let local = host == "localhost" || host == "127.0.0.1";
    match url.scheme() {
        "wss" => {}
        "ws" if allow_localhost && local => {}
        _ => return Err("only wss to Gravitre".into()),
    }
    let gravitre = host == "gravitre.app"
        || host.ends_with(".gravitre.app")
        || (host.ends_with(".up.railway.app") && host.len() > ".up.railway.app".len());
    if !(gravitre || (allow_localhost && local)) {
        return Err("not a Gravitre host".into());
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
pub async fn voice_socket_open(
    state: tauri::State<'_, VoiceSockets>,
    url: String,
    token: String,
    on_event: Channel<SocketEvent>,
) -> Result<u32, String> {
    let target = voice_socket_target(&url, cfg!(debug_assertions))?;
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

    #[test]
    fn opens_only_voice_on_gravitre_over_wss() {
        for ok in [
            "wss://api.gravitre.app/api/voice/pipecat/ws?org_id=org-a",
            "wss://gravitre.app/api/voice/pipecat/ws",
            "wss://gravitre-saas-backend-production.up.railway.app/api/voice/pipecat/ws?org_id=o&conversation_id=c",
        ] {
            assert!(voice_socket_target(ok, false).is_ok(), "{ok}");
        }
        for bad in [
            "ws://api.gravitre.app/api/voice/pipecat/ws",
            "wss://evil.example/api/voice/pipecat/ws",
            "wss://gravitre.app.evil.example/api/voice/pipecat/ws",
            "wss://evilgravitre.app/api/voice/pipecat/ws",
            "wss://.up.railway.app/api/voice/pipecat/ws",
            "wss://api.gravitre.app/api/other",
            "wss://api.gravitre.app/api/voice/pipecat/ws/../x",
            "wss://u:p@api.gravitre.app/api/voice/pipecat/ws",
            "wss://api.gravitre.app/api/voice/pipecat/ws?access_token=t",
            "wss://api.gravitre.app/api/voice/pipecat/ws?Token=t",
            "wss://api.gravitre.app/api/voice/pipecat/ws#x",
            "https://api.gravitre.app/api/voice/pipecat/ws",
            "ws://localhost:8000/api/voice/pipecat/ws",
            "not a url",
        ] {
            assert!(voice_socket_target(bad, false).is_err(), "{bad}");
        }
        assert!(voice_socket_target("ws://localhost:8000/api/voice/pipecat/ws", true).is_ok());
        assert!(voice_socket_target("ws://evil.example/api/voice/pipecat/ws", true).is_err());
    }

    async fn next(rx: &mut mpsc::UnboundedReceiver<String>) -> String {
        tokio::time::timeout(std::time::Duration::from_secs(5), rx.recv()).await.unwrap().unwrap()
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
            let mut ws = tokio_tungstenite::accept_hdr_async(tcp, move |req: &Request, res: Response| {
                let auth = req.headers().get("authorization").map(|v| v.to_str().unwrap().to_string()).unwrap_or_default();
                seen.send(format!("auth={auth} uri={}", req.uri())).unwrap();
                Ok(res)
            })
            .await
            .unwrap();
            ws.send(Message::Text(r#"{"type":"session.ready"}"#.into())).await.unwrap();
            while let Some(Ok(m)) = ws.next().await {
                match m {
                    Message::Text(t) => seen_tx.send(format!("text={t}")).unwrap(),
                    Message::Close(f) => {
                        seen_tx.send(format!("close={}", f.map(|f| u16::from(f.code)).unwrap_or(0))).unwrap();
                        break;
                    }
                    _ => {}
                }
            }
        });

        let url = format!("ws://localhost:{port}/api/voice/pipecat/ws?org_id=org-a");
        let target = voice_socket_target(&url, true).unwrap();
        let mut request = target.as_str().into_client_request().unwrap();
        request.headers_mut().insert("Authorization", bearer("tok-1").unwrap());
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
        let task = tokio::spawn(run(request, rx, events, move || flag.store(true, Ordering::SeqCst)));

        assert_eq!(next(&mut seen_rx).await, "auth=Bearer tok-1 uri=/api/voice/pipecat/ws?org_id=org-a");
        assert_eq!(next(&mut ev_rx).await, r#"{"kind":"open"}"#);
        assert_eq!(next(&mut ev_rx).await, r#"{"kind":"message","text":"{\"type\":\"session.ready\"}"}"#);
        tx.send(Out::Text(r#"{"type":"audio"}"#.into())).unwrap();
        assert_eq!(next(&mut seen_rx).await, r#"text={"type":"audio"}"#);
        tx.send(Out::Close(1000)).unwrap();
        assert_eq!(next(&mut seen_rx).await, "close=1000");
        task.await.unwrap();
        assert!(removed.load(Ordering::SeqCst));
        let close = next(&mut ev_rx).await;
        assert!(close.starts_with(r#"{"kind":"close","code":1000"#), "{close}");
    }

    /// A server that refuses or isn't there: the page hears a 1006 close with no detail, and the
    /// entry is removed so nothing can be written to it.
    #[tokio::test(flavor = "multi_thread")]
    async fn a_failed_connection_reports_only_a_close() {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);
        let request = format!("ws://localhost:{port}/api/voice/pipecat/ws").into_client_request().unwrap();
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
        run(request, rx, events, move || flag.store(true, Ordering::SeqCst)).await;
        assert_eq!(ev_rx.recv().await.unwrap(), r#"{"kind":"close","code":1006,"reason":""}"#);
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

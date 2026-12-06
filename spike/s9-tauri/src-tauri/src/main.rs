// S9: the Tauri shell as the network client of the core (docs/spike-plan.md).
// Connects over TLS, accepts only the host certificate with the pinned SHA-256 fingerprint,
// reads an SSE stream and passes each event to the frontend over a Tauri channel.

use std::sync::Arc;

use futures_util::StreamExt;
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::crypto::CryptoProvider;
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::{DigitallySignedStruct, SignatureScheme};
use serde::Serialize;
use sha2::{Digest, Sha256};
use tauri::ipc::Channel;

/// Accepts exactly one certificate: the one whose SHA-256 fingerprint was pinned at pairing.
#[derive(Debug)]
struct PinnedCert {
    fingerprint: [u8; 32],
    provider: Arc<CryptoProvider>,
}

impl ServerCertVerifier for PinnedCert {
    fn verify_server_cert(
        &self,
        end_entity: &CertificateDer<'_>,
        _intermediates: &[CertificateDer<'_>],
        _server_name: &ServerName<'_>,
        _ocsp: &[u8],
        _now: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        let fingerprint: [u8; 32] = Sha256::digest(end_entity.as_ref()).into();
        if fingerprint == self.fingerprint {
            Ok(ServerCertVerified::assertion())
        } else {
            Err(rustls::Error::General("host certificate does not match the pinned fingerprint".into()))
        }
    }

    fn verify_tls12_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls12_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn verify_tls13_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls13_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.provider.signature_verification_algorithms.supported_schemes()
    }
}

fn client(fingerprint_hex: &str) -> Result<reqwest::Client, String> {
    let bytes = hex::decode(fingerprint_hex).map_err(|e| e.to_string())?;
    let fingerprint: [u8; 32] = bytes.try_into().map_err(|_| "fingerprint must be 32 bytes".to_string())?;
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let config = rustls::ClientConfig::builder_with_provider(provider.clone())
        .with_safe_default_protocol_versions()
        .map_err(|e| e.to_string())?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(PinnedCert { fingerprint, provider }))
        .with_no_client_auth();
    reqwest::Client::builder().use_preconfigured_tls(config).build().map_err(|e| e.to_string())
}

#[derive(Clone, Serialize)]
struct Event {
    id: Option<String>,
    event: Option<String>,
    data: String,
}

fn parse_event(block: &str) -> Option<Event> {
    let mut ev = Event { id: None, event: None, data: String::new() };
    for line in block.lines() {
        if let Some(v) = line.strip_prefix("id:") {
            ev.id = Some(v.trim().to_string());
        } else if let Some(v) = line.strip_prefix("event:") {
            ev.event = Some(v.trim().to_string());
        } else if let Some(v) = line.strip_prefix("data:") {
            if !ev.data.is_empty() {
                ev.data.push('\n');
            }
            ev.data.push_str(v.strip_prefix(' ').unwrap_or(v));
        }
    }
    (ev.id.is_some() || !ev.data.is_empty()).then_some(ev)
}

/// Streams the events of `url` to the frontend; returns the number of events.
#[tauri::command]
async fn stream_events(url: String, fingerprint: String, on_event: Channel<Event>) -> Result<u32, String> {
    let response = client(&fingerprint)?
        .get(&url)
        .header("Accept", "text/event-stream")
        .send()
        .await
        .map_err(|e| format!("{e:?}"))?;
    let mut stream = response.bytes_stream();
    let mut buf: Vec<u8> = Vec::new();
    let mut count = 0;
    while let Some(chunk) = stream.next().await {
        buf.extend(chunk.map_err(|e| e.to_string())?.iter().filter(|&&b| b != b'\r'));
        while let Some(pos) = buf.windows(2).position(|w| w == b"\n\n") {
            let block: Vec<u8> = buf.drain(..pos + 2).collect();
            if let Some(ev) = parse_event(&String::from_utf8_lossy(&block)) {
                on_event.send(ev).map_err(|e| e.to_string())?;
                count += 1;
            }
        }
    }
    Ok(count)
}

#[derive(Serialize)]
struct AutotestConfig {
    url: String,
    fingerprint: String,
}

/// Set by S9_URL and S9_FP: the frontend then runs the checks by itself and reports.
#[tauri::command]
fn autotest_config() -> Option<AutotestConfig> {
    Some(AutotestConfig { url: std::env::var("S9_URL").ok()?, fingerprint: std::env::var("S9_FP").ok()? })
}

#[tauri::command]
fn report(app: tauri::AppHandle, result: String) {
    println!("S9RESULT {result}");
    app.exit(0);
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![stream_events, autotest_config, report])
        .run(tauri::generate_context!())
        .expect("error while running the app");
}

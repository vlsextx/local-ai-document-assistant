"""S9: minimal core stand-in: HTTPS with a self-signed certificate and an SSE stream.

Usage: uv run python s9_server.py [--port 9443]
Creates tmp/s9/cert.pem and key.pem on first start, writes the certificate's SHA-256
fingerprint to tmp/s9/fingerprint.txt, and serves GET /sessions/demo/events?after=N.
"""

import argparse
import asyncio
import datetime
import hashlib
import ipaddress
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent

OUT = Path(__file__).resolve().parent.parent / "tmp" / "s9"
KINDS = ["reasoning_delta"] * 5 + ["tool_call", "tool_result"] + ["answer_delta"] * 12 + ["done"]

app = FastAPI()


@app.get("/sessions/demo/events", response_class=EventSourceResponse)
async def events(after: int = 0) -> AsyncIterator[ServerSentEvent]:
    for seq, kind in enumerate(KINDS, start=1):
        if seq <= after:
            continue
        await asyncio.sleep(0.05)
        yield ServerSentEvent(id=str(seq), event=kind, data={"seq": seq, "kind": kind, "text": f"part {seq}"})


def make_cert() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "spike host")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False)
            .sign(key, hashes.SHA256()))
    (OUT / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                    serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
    (OUT / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fp = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    (OUT / "fingerprint.txt").write_text(fp, encoding="ascii")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9443)
    a = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if not (OUT / "cert.pem").exists():
        make_cert()
    print("fingerprint:", (OUT / "fingerprint.txt").read_text(encoding="ascii"), flush=True)
    uvicorn.run(app, host="127.0.0.1", port=a.port, ssl_certfile=str(OUT / "cert.pem"),
                ssl_keyfile=str(OUT / "key.pem"), log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())

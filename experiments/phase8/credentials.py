"""Issue short-lived identities for loopback tests inside a private temporary directory."""

import hashlib
import ssl
import subprocess
from pathlib import Path


def fingerprint(directory: Path, name: str) -> str:
    pem = (directory / f"{name}.crt").read_text()
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def issue(directory: Path):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("ca", "server", "publisher", "viewer", "other"):
        command = [
            "openssl", "req", "-x509", "-quiet", "-config", "/dev/null", "-days", "1",
            "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-noenc",
            "-subj", f"/CN={name}", "-keyout", f"{name}.key", "-out", f"{name}.crt",
        ]
        if name == "ca":
            command.extend([
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign",
            ])
        else:
            purpose = "serverAuth" if name == "server" else "clientAuth"
            command.extend([
                "-CA", "ca.crt", "-CAkey", "ca.key",
                "-addext", "basicConstraints=critical,CA:FALSE",
                "-addext", "keyUsage=critical,digitalSignature",
                "-addext", f"extendedKeyUsage={purpose}",
            ])
            if name == "server":
                command.extend(["-addext", "subjectAltName=IP:127.0.0.1"])
        subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL, check=True, timeout=10)
    (directory / "grants.txt").write_text(
        f"1 /live publish {fingerprint(directory, 'publisher')}\n"
        f"1 /live view {fingerprint(directory, 'viewer')}\n"
    )


def flags(directory: Path) -> list[str]:
    directory = directory.resolve()
    return [
        "--listen", "127.0.0.1",
        "--tls-cert", str(directory / "server.crt"),
        "--tls-key", str(directory / "server.key"),
        "--client-ca", str(directory / "ca.crt"),
        "--grants", str(directory / "grants.txt"),
    ]


def client_context(directory: Path, name: str | None) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(directory / "ca.crt")
    if name is not None:
        context.load_cert_chain(directory / f"{name}.crt", directory / f"{name}.key")
    return context

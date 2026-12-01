import socket
import ssl
import subprocess
import threading

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import SSLError

from app.bedrock_transport import observe_connections, tls_details


@pytest.mark.parametrize("certificate", [False, True])
def test_real_sdk_preserves_handshake_phase_and_certificate_verification(tmp_path, certificate):
    context = None
    if certificate:
        key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=localhost",
        ], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(5)
    failures = []

    def serve():
        try:
            connection, _ = server.accept()
            with connection:
                if context:
                    try:
                        with context.wrap_socket(connection, server_side=True):
                            failures.append("An untrusted certificate was accepted")
                    except ssl.SSLError:
                        pass  # The client must reject this certificate.
                else:
                    assert connection.recv(65536)  # TLS ClientHello, not a model HTTP request.
                    connection.shutdown(socket.SHUT_WR)
        except Exception as exc:
            failures.append(str(exc))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = observe_connections(boto3.client(
        "bedrock-runtime", region_name="us-east-1",
        endpoint_url=f"https://127.0.0.1:{server.getsockname()[1]}",
        aws_access_key_id="testing", aws_secret_access_key="testing",
        config=Config(connect_timeout=2, read_timeout=2, proxies={}, retries={"max_attempts": 0}),
    ))
    try:
        with pytest.raises(SSLError) as caught:
            client.converse(modelId="amazon.nova-micro-v1:0",
                            messages=[{"role": "user", "content": [{"text": "Test"}]}])
        details = tls_details(caught.value)
        assert details["transport_phase"] == "tls_handshake"
        assert details["certificate_error"] is certificate
        assert details["transport_retryable"] is not certificate
        assert details["transport_reason"]
    finally:
        client.close()
        thread.join(timeout=5)
        server.close()
    assert not thread.is_alive() and not failures


def test_unclassified_tls_failure_does_not_leak_endpoint_credentials():
    error = SSLError(endpoint_url="https://bedrock.test", error=(
        "unknown failure https://username:password@proxy.test/path?secret=value\nextra"
    ))
    details = tls_details(error)
    assert details["transport_phase"] == "unknown" and not details["transport_retryable"]
    assert "password" not in details["transport_reason"]
    assert "secret" not in details["transport_reason"] and "\n" not in details["transport_reason"]

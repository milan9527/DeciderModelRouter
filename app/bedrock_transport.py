"""Identify TLS failures before HTTP submission without weakening verification."""

import re
import ssl

from botocore.awsrequest import AWSHTTPSConnection, AWSHTTPSConnectionPool
from botocore.exceptions import SSLError


class ObservedHTTPSConnection(AWSHTTPSConnection):
    def connect(self):
        try:
            return super().connect()
        except Exception as exc:
            # connect() establishes TCP, any proxy tunnel, and TLS before the
            # model HTTP request is sent. A later send/read failure is unmarked.
            exc._gateway_connect_failed = True
            raise


class ObservedHTTPSConnectionPool(AWSHTTPSConnectionPool):
    ConnectionCls = ObservedHTTPSConnection


def observe_connections(client):
    # Per-client pool mapping, installed before first use. The SDK and urllib3
    # are pinned; a real HTTPS regression covers this internal integration.
    client._endpoint.http_session._pool_classes_by_scheme["https"] = ObservedHTTPSConnectionPool
    return client


def exception_chain(error):
    pending, seen = [error], set()
    while pending and len(seen) < 32:
        item = pending.pop()
        if not isinstance(item, BaseException) or id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        pending.extend([item.__cause__, item.__context__, getattr(item, "kwargs", {}).get("error")])
        pending.extend(arg for arg in item.args if isinstance(arg, BaseException))


def tls_details(error):
    if not isinstance(error, SSLError):
        return {}
    chain = list(exception_chain(error))
    native = next((item for item in chain if isinstance(item, ssl.SSLError)), None)
    inner = native or getattr(error, "kwargs", {}).get("error")
    reason = str(getattr(native, "reason", None) or inner or "TLS error without underlying details")
    # Do not expose endpoint/proxy credentials or multiline data via errors/logs.
    reason = re.sub(r"https?://[^\s'\"]+", "[endpoint]", reason)
    reason = re.sub(r"[\x00-\x1f\x7f]", " ", reason)[:400]
    certificate = any(isinstance(item, ssl.SSLCertVerificationError) for item in chain) or any(
        marker in reason.upper() for marker in ("CERTIFICATE_VERIFY_FAILED", "HOSTNAME MISMATCH", "CERTIFICATE VERIFY")
    )
    handshake = any(getattr(item, "_gateway_connect_failed", False) for item in chain)
    eof = any(isinstance(item, ssl.SSLEOFError) for item in chain) or any(
        marker in reason.upper() for marker in ("UNEXPECTED_EOF_WHILE_READING", "EOF OCCURRED IN VIOLATION OF PROTOCOL")
    )
    return {
        "transport_error_type": "SSLError",
        "transport_reason": reason,
        "transport_phase": "tls_handshake" if handshake else "unknown",
        "transport_retryable": bool(handshake and eof and not certificate),
        "certificate_error": certificate,
    }


def tls_message(details):
    if details["certificate_error"]:
        description = "TLS证书校验失败，请检查证书链、域名和系统时间。"
    elif details["transport_retryable"]:
        description = "TLS握手被提前关闭，尚未发送模型请求。"
    else:
        description = "TLS连接失败，无法确认模型请求是否已送达。"
    return description + " 原因：" + details["transport_reason"]

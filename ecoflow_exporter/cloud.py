"""EcoFlow login and broker discovery over verified HTTPS."""
from __future__ import annotations

import base64
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .config import Config


class CloudError(RuntimeError):
    def __init__(self, stage: str, code: str = "unknown", auth: bool = False):
        # A server can return arbitrary text in "code", including credentials.
        if stage not in ("login", "certification"):
            stage = "unknown"
        if code not in ("tls_certificate", "tls", "dns", "timeout", "network", "oversize",
                        "invalid_json", "invalid_shape", "missing_credentials", "invalid_credentials",
                        "invalid_broker", "invalid_port", "missing_mqtt_credentials", "missing_code",
                        "api_rejected") and not re.fullmatch(r"http_[1-5][0-9]{2}", str(code)):
            code = "unknown"
        self.stage, self.code, self.auth = stage, code, auth
        super().__init__(f"stage={stage} code={code}")


def transport_error_code(exc: BaseException) -> str:
    """Classify transport failures without exposing URL, broker or credentials."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "tls_certificate"
    if isinstance(reason, ssl.SSLError):
        return "tls"
    if isinstance(reason, socket.gaierror):
        return "dns"
    if isinstance(reason, TimeoutError):
        return "timeout"
    return "network"


class CloudAPI:
    def __init__(self, config: Config):
        self.config = config
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, hdrs, newurl):
                return None
        self.opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def request(self, stage: str, path: str, *, data=None, token=None, query=None):
        url = f"https://{self.config.api_host}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Accept": "application/json", "lang": "zh_CN"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers)
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(2_000_001)
        except urllib.error.HTTPError as exc:
            raise CloudError(stage, f"http_{exc.code}", exc.code in {401, 403}) from None
        except OSError as exc:
            raise CloudError(stage, transport_error_code(exc)) from None
        if len(raw) > 2_000_000:
            raise CloudError(stage, "oversize")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise CloudError(stage, "invalid_json") from None
        if not isinstance(result, dict):
            raise CloudError(stage, "invalid_shape")
        if str(result.get("code")) != "0":
            raise CloudError(stage, "api_rejected" if "code" in result else "missing_code", auth="code" in result)
        return result.get("data")

    def login(self) -> tuple[str, str]:
        cfg = self.config
        payload = {"password": base64.b64encode(cfg.password.encode()).decode(),
                   "scene": "IOT_APP", "appVersion": "1.0.0", "userType": "ECOFLOW",
                   "oauth": {"bundleId": "com.ef.EcoFlow"}}
        payload["phone" if cfg.api_host == "api-cn.ecoflow.com" else "email"] = cfg.account
        data = self.request("login", "/auth/login", data=payload)
        try:
            token, uid = data["token"], str(data["user"]["userId"])
        except (KeyError, TypeError):
            raise CloudError("login", "missing_credentials", auth=True) from None
        if not isinstance(token, str) or not token or not uid.isascii() or not uid.isdigit():
            raise CloudError("login", "invalid_credentials", auth=True)
        return token, uid

    def certification(self, token: str, uid: str) -> tuple[str, int, str, str]:
        data = self.request("certification", "/iot-auth/app/certification", token=token, query={"userId": uid})
        if not isinstance(data, dict):
            raise CloudError("certification", "invalid_shape")
        host = str(data.get("url", "")).lower().rstrip(".")
        if "://" in host:
            url = urllib.parse.urlsplit(host)
            if url.scheme not in {"mqtts", "ssl", "tls"} or url.username or url.path not in {"", "/"} or url.query or url.fragment:
                raise CloudError("certification", "invalid_broker")
            host = url.hostname or ""
        if not host.endswith(".ecoflow.com") or not re.fullmatch(r"[a-z0-9.-]+", host):
            raise CloudError("certification", "invalid_broker")
        try:
            port = int(data.get("port", 8883))
        except (TypeError, ValueError):
            raise CloudError("certification", "invalid_port") from None
        username, password = data.get("certificateAccount"), data.get("certificatePassword")
        if not 1 <= port <= 65535 or port in {80, 1883}:
            raise CloudError("certification", "invalid_port")
        if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
            raise CloudError("certification", "missing_mqtt_credentials")
        return host, port, username, password

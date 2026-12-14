"""Bounded local smoke test of the actual /probe HTTP response."""
import argparse
import base64
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from prometheus_client.parser import text_string_to_metric_families

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from exporter import Config, ServerConfig, SessionPool, http_server


class SmokeError(RuntimeError):
    """Only controlled error codes may be printed or saved."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def basic_token(config):
    raw = f"{config.account}:{config.password}"
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def configure_ca():
    """Use the Mac launcher's root bundle for HTTPS and MQTT, unless overridden."""
    if "SSL_CERT_FILE" in os.environ:
        ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
        return
    if sys.platform != "darwin":
        return
    bundle = ROOT / ".agents/certs/mac-system-roots.pem"
    if not bundle.is_file():
        roots = subprocess.check_output(
            ["/usr/bin/security", "find-certificate", "-a", "-p",
             "/System/Library/Keychains/SystemRootCertificates.keychain"],
            stderr=subprocess.DEVNULL, timeout=15)
        bundle.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=bundle.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(roots)
        try:
            ssl.create_default_context(cafile=str(temporary))
            temporary.replace(bundle)
        finally:
            temporary.unlink(missing_ok=True)
    else:
        ssl.create_default_context(cafile=str(bundle))
    os.environ["SSL_CERT_FILE"] = str(bundle)


def parse_scrape(body, config):
    """Validate one response before persisting anything, including during warm-up."""
    # vmagent attaches the sn target label after scraping. Raw exporter output
    # and the local test artifacts must still omit the serial number.
    for secret in (config.account, config.password, config.sn, basic_token(config)):
        escaped = secret.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        if any(value.encode() in body for value in (secret, escaped, urllib.parse.quote_plus(secret))):
            raise SmokeError("credential_in_metrics")

    samples = {}
    for family in text_string_to_metric_families(body.decode()):
        for sample in family.samples:
            key = sample.name, tuple(sorted(sample.labels.items()))
            if key in samples:
                raise SmokeError("duplicate_sample")
            samples[key] = sample.value

    def value(name, *, optional=False, **labels):
        key = name, tuple(sorted({"device": config.device_name, **labels}.items()))
        if key not in samples and not optional:
            raise SmokeError("missing_" + name)
        return samples.get(key)

    def flag(name, **labels):
        number = value(name, **labels)
        if number not in (0, 1):
            raise SmokeError("invalid_" + name)
        return bool(number)

    ready = flag("probe_success")
    connected = flag("ecoflow_mqtt_connected")
    subscribed = flag("ecoflow_mqtt_subscribed")
    login_ok = flag("ecoflow_login_success")
    unavailable, stale = [], []
    for metric in ("battery_soc_percent", "ac_connected"):
        available = flag("ecoflow_metric_available", metric=metric)
        reading = value("ecoflow_" + metric, optional=True)
        if available != (reading is not None):
            raise SmokeError("inconsistent_" + metric)
        age = value("ecoflow_metric_age_seconds", optional=not available, metric=metric)
        if available:
            valid = 0 <= reading <= 100 if metric == "battery_soc_percent" else reading in (0, 1)
            if not valid or not 0 <= age <= config.stale_seconds or not (connected and subscribed):
                raise SmokeError("invalid_" + metric)
        else:
            unavailable.append(metric)
            if connected and subscribed and age is not None and age > config.stale_seconds:
                stale.append(metric)
    if ready != (not unavailable):
        raise SmokeError("inconsistent_probe_success")

    counters = {
        "ac_outages": value("ecoflow_ac_outages_total"),
        "ac_restores": value("ecoflow_ac_restores_total"),
        "messages": value("ecoflow_mqtt_messages_total"),
        "decoded_live": value("ecoflow_live_messages_total"),
        "cached": value("ecoflow_cached_messages_total"),
        "decode_errors": value("ecoflow_decode_errors_total"),
        "reads_no_data": value("ecoflow_read_requests_total", reason="no_data"),
        "reads_stale": value("ecoflow_read_requests_total", reason="stale_data"),
        "read_errors": value("ecoflow_read_errors_total"),
        "reconnects": value("ecoflow_mqtt_reconnects_total"),
        "auth_errors": value("ecoflow_auth_errors_total"),
        "login_attempts": value("ecoflow_login_attempts_total"),
        "cert_refreshes": value("ecoflow_certificate_refreshes_total"),
        "connection_attempts": value("ecoflow_mqtt_connection_attempts_total"),
    }
    if any(not float(n).is_integer() or n < 0 for n in counters.values()):
        raise SmokeError("invalid_counter")
    return {"ready": ready, "unavailable": unavailable, "stale": stale,
            "connected": connected, "subscribed": subscribed,
            "login_ok": login_ok, "counters": {k: int(v) for k, v in counters.items()}}


def check_probes(config, output_dir, *, duration=145, interval=10, check_recovery=False):
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    query = urllib.parse.urlencode({"sn": config.sn, "device_name": config.device_name})
    request = urllib.request.Request(f"http://127.0.0.1:{config.port}/probe?{query}")
    request.add_unredirected_header("Authorization", "Basic " + basic_token(config))
    started = time.monotonic()
    summary = {"probe_live_passed": False, "port": config.port, "http_scrapes": 0,
               "ready_scrapes": 0, "stale_observed": [], "recovery_observed": False,
               "credentials_in_metrics": None, "docker_runtime_tested": False}
    reads_at_last_ready = errors_at_last_ready = 0
    pending_stale = False
    try:
        while time.monotonic() - started < duration:
            with local.open(request, timeout=3) as response:
                if response.status != 200:
                    raise SmokeError("unexpected_http_status")
                body = response.read()
            summary["http_scrapes"] += 1
            snap = parse_scrape(body, config)
            summary.update(ready_at_end=snap["ready"], counters=snap["counters"],
                           unavailable_at_end=snap["unavailable"],
                           credentials_in_metrics=False, login_ok=snap["login_ok"],
                           mqtt_connected=snap["connected"], mqtt_subscribed=snap["subscribed"])
            if snap["ready"]:
                stale_reads = snap["counters"]["reads_stale"]
                read_errors = snap["counters"]["read_errors"]
                # A failed enqueue also increments the attempt counter.
                if pending_stale and stale_reads - reads_at_last_ready > read_errors - errors_at_last_ready:
                    summary["recovery_observed"] = True
                pending_stale = False
                reads_at_last_ready = stale_reads
                errors_at_last_ready = read_errors
                summary["ready_scrapes"] += 1
            elif summary["ready_scrapes"] and snap["stale"]:
                pending_stale = True
                summary["stale_observed"] = sorted(set(summary["stale_observed"] + snap["stale"]))
            if not (snap["connected"] and snap["subscribed"]):
                pending_stale = False
            if check_recovery and summary["recovery_observed"]:
                break
            if summary["http_scrapes"] % max(1, round(30 / interval)) == 0:
                print(json.dumps({"elapsed_seconds": round(time.monotonic() - started), **snap}), flush=True)
            time.sleep(interval)
        if not summary["http_scrapes"]:
            raise SmokeError("no_scrapes")
        (output_dir / "metrics.prom").write_bytes(body)
        summary["probe_live_passed"] = (snap["ready"] and snap["login_ok"] and
                                        snap["counters"]["login_attempts"] == 1 and
                                        snap["counters"]["decoded_live"] > 0 and
                                        (not check_recovery or summary["recovery_observed"]))
    except SmokeError as exc:
        summary["error"] = str(exc)
        if str(exc) == "credential_in_metrics":
            summary["credentials_in_metrics"] = True
    except urllib.error.HTTPError as exc:
        summary["error"] = f"http_{exc.code}"
    except Exception as exc:
        # Parser and HTTP exceptions can contain an unredacted response or URL.
        summary["error"] = type(exc).__name__
    summary["duration_seconds"] = round(time.monotonic() - started)
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), flush=True)
    return 0 if summary["probe_live_passed"] and "error" not in summary else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-recovery", action="store_true",
                        help="Wait up to six minutes for a fresh, stale, fresh cycle with a stale GET.")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "probe/ecoflow-wifi-cloud-probe"))
    from credential_store import get_password
    from profile_store import load_profile

    configure_ca()
    profile = load_profile()
    if not profile:
        print("No saved local profile; live test skipped.")
        return 2
    password = get_password(profile["phone"])
    if not password:
        print("No saved Keychain password; live test skipped.")
        return 2
    settings = ServerConfig(listen="127.0.0.1")
    config = Config.from_env({"ECOFLOW_ACCOUNT": profile["phone"], "ECOFLOW_PASSWORD": password,
                              "ECOFLOW_SN": profile["sn"], "EXPORTER_LISTEN": settings.listen,
                              "EXPORTER_PORT": settings.port})
    output_dir = ROOT / ".agents/validation" / ("recovery" if args.check_recovery else "live")
    output_dir.mkdir(parents=True, exist_ok=True)
    pool = SessionPool(settings)
    with http_server(pool, settings.listen, settings.port) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            pool.start()
            print("Bounded native /probe test started on loopback.", flush=True)
            if args.check_recovery:
                return check_probes(config, output_dir, duration=360, interval=1, check_recovery=True)
            return check_probes(config, output_dir)
        finally:
            server.shutdown()
            pool.stop()
            thread.join(timeout=2)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Live test setup failed ({type(exc).__name__}).", file=sys.stderr)
        raise SystemExit(2) from None

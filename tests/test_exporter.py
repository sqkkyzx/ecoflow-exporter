import base64
import http.client
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
from unittest.mock import Mock, patch

from prometheus_client.parser import text_string_to_metric_families

from ecoflow_exporter.mqtt_session import SessionResult
from exporter import (CloudAPI, CloudError, Collector, Config, ConfigError, ServerConfig,
                      SessionPool, config_fingerprint, http_server)
from ecoflow_exporter.metrics import render_metrics
from ecoflow_exporter.recovery import ReadRecovery, missing_or_stale
from vendor import ef_river3_pb2 as pb


def packet(**values):
    display = pb.River3DisplayPropertyUpload(**values)
    message = pb.River3HeaderMessage()
    h = message.header.add(cmd_func=254, cmd_id=21)
    h.pdata = display.SerializeToString()
    return message.SerializeToString()


class ConfigTests(unittest.TestCase):
    def env(self):
        return {"ECOFLOW_ACCOUNT": "+86 13800000000", "ECOFLOW_PASSWORD": " password $ ' ", "ECOFLOW_SN": "r655test1234"}

    def test_environment_and_repr(self):
        config = Config.from_env(self.env())
        self.assertEqual(config.account, "13800000000")
        self.assertEqual(config.password, " password $ ' ")
        self.assertEqual(config.sn, "R655TEST1234")
        self.assertEqual(config.port, 9098)
        for secret in (config.account, config.password, config.sn):
            self.assertNotIn(secret, repr(config))

    def test_secret_file_preserves_password_and_excludes_conflicting_env(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "password"
            path.write_text(" password\n")
            env = self.env()
            del env["ECOFLOW_PASSWORD"]
            env["ECOFLOW_PASSWORD_FILE"] = str(path)
            self.assertEqual(Config.from_env(env).password, " password\n")
            env["ECOFLOW_PASSWORD"] = "conflict"
            with self.assertRaises(ConfigError):
                Config.from_env(env)

    def test_invalid_settings_fail_without_echoing_secrets(self):
        for key, value in [("EXPORTER_PORT", "invalid"), ("ECOFLOW_API_HOST", "evil.example"),
                           ("ECOFLOW_ACCOUNT", "PRIVATE_INVALID_ACCOUNT"), ("ECOFLOW_SN", "PRIVATE-INVALID-SN")]:
            with self.subTest(key=key), self.assertRaises(ConfigError) as error:
                Config.from_env({**self.env(), key: value})
            self.assertNotIn(value, str(error.exception))

    def test_tls_environment_switch_and_compatibility(self):
        switch = "EXPORTER_TLS_ENABLED"
        cert, key = "EXPORTER_TLS_CERT_FILE", "EXPORTER_TLS_KEY_FILE"
        paths = {cert: "custom.crt", key: "custom.key"}

        def pair(env):
            settings = ServerConfig.from_env(env)
            return settings.tls_cert_file, settings.tls_key_file

        self.assertEqual(pair({}), ("", ""))
        self.assertEqual(pair(paths), ("custom.crt", "custom.key"))
        for value in ("true", "TrUe", "1"):
            self.assertEqual(pair({switch: value}), ("/run/exporter-tls/tls.crt", "/run/exporter-tls/tls.key"))
            self.assertEqual(pair({switch: value, **paths}), ("custom.crt", "custom.key"))
        for value in ("false", "FaLsE", "0"):
            self.assertEqual(pair({switch: value, **paths}), ("", ""))
        for env in ({switch: "true", cert: "custom.crt"}, {switch: "1", key: "custom.key"},
                    {switch: ""}, {switch: "yes"}, {switch: "2"}):
            with self.subTest(env=env), self.assertRaises(ConfigError):
                pair(env)

    def test_legacy_query_is_disabled_by_default_and_requires_a_valid_boolean(self):
        key = "EXPORTER_ALLOW_LEGACY_QUERY"
        self.assertIs(ServerConfig.from_env({}).allow_legacy_query, False)
        for value, expected in (("true", True), ("TrUe", True), ("1", True),
                                ("false", False), ("FaLsE", False), ("0", False)):
            with self.subTest(value=value):
                self.assertIs(ServerConfig.from_env({key: value}).allow_legacy_query, expected)
        for value in ("", "yes", "2", "PRIVATE_INVALID_VALUE"):
            with self.subTest(value=value), self.assertRaises(ConfigError) as error:
                ServerConfig.from_env({key: value})
            self.assertNotIn("PRIVATE_INVALID_VALUE", str(error.exception))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.collector = Collector(Config("13800000000", "PRIVATE_PASSWORD", "R655TEST1234"), clock=lambda: self.now[0])
        self.collector.connected = self.collector.subscribed = True

    def test_live_zero_values_become_ready_and_cache_cannot_refresh_them(self):
        raw = packet(cms_batt_soc=0, pow_get_ac_in=0, plug_in_info_ac_charger_flag=0)
        self.collector.receive(raw)
        self.assertTrue(self.collector.ready())
        timestamp = self.collector.values["cms_batt_soc"]["timestamp"]
        self.now[0] += 121
        self.collector.receive(raw, reply=True)
        self.collector.receive(raw, retained=True)
        self.assertEqual(self.collector.values["cms_batt_soc"]["timestamp"], timestamp)
        self.assertFalse(self.collector.ready())
        raw_metrics = render_metrics(self.collector.snapshot()).decode()
        self.assertNotIn('ecoflow_ac_connected{device="river3"}', raw_metrics)
        self.assertIn('ecoflow_metric_available{device="river3",metric="ac_connected"} 0.0', raw_metrics)

    def test_disconnect_invalidates_old_session_values(self):
        self.collector.receive(packet(cms_batt_soc=79, plug_in_info_ac_charger_flag=1))
        last = self.collector.last_live_timestamp
        self.collector._reset_connection()
        self.assertFalse(self.collector.ready())
        self.assertFalse(self.collector.values)
        self.assertEqual(self.collector.last_live_timestamp, last)
        self.collector.connected = self.collector.subscribed = True
        self.assertFalse(self.collector.ready())

    def test_malformed_payload_is_counted_without_escaping_collector(self):
        self.collector.receive(b"\xff\xff\xff")
        self.assertEqual(self.collector.counters["decode_errors"], 1)
        self.assertFalse(self.collector.values)

    def test_missing_ac_flag_is_recovered_even_when_soc_and_power_are_fresh(self):
        self.collector.receive(packet(cms_batt_soc=79, pow_get_ac_in=103))
        self.assertFalse(self.collector.ready())
        self.assertEqual(missing_or_stale(self.collector.recovery_snapshot()), "no_data")
        self.collector.receive(packet(plug_in_info_ac_charger_flag=1))
        self.assertIsNone(missing_or_stale(self.collector.recovery_snapshot()))

    def test_clock_rollback_hides_future_values_and_triggers_recovery(self):
        self.collector.receive(packet(cms_batt_soc=79, plug_in_info_ac_charger_flag=1))
        self.now[0] -= 60
        self.assertFalse(self.collector.ready())
        self.assertEqual(missing_or_stale(self.collector.recovery_snapshot()), "stale_data")
        self.assertNotIn('ecoflow_ac_connected{device="river3"}', render_metrics(self.collector.snapshot()).decode())

    def test_invalid_core_readings_trigger_throttled_recovery_until_valid_zero(self):
        recovery = ReadRecovery(30)
        for elapsed, soc, flag, expected in [(0, 200, 1, "no_data"), (29, 60, 2, None),
                                              (30, 60, 2, "no_data"), (61, 0, 0, None)]:
            with self.subTest(elapsed=elapsed):
                self.now[0] = 1000 + elapsed
                self.collector.receive(packet(cms_batt_soc=soc, plug_in_info_ac_charger_flag=flag,
                                              pow_get_ac_in=12))
                self.assertEqual(self.collector.ready(), elapsed == 61)
                self.assertEqual(recovery.request_reason(elapsed, self.collector.recovery_snapshot()), expected)

    def test_invalid_newer_soc_cannot_hide_valid_or_stale_fallback(self):
        self.collector.receive(packet(bms_batt_soc=0))
        for elapsed, expected in [(120, None), (120.01, "stale_data")]:
            self.now[0] = 1000 + elapsed
            self.collector.receive(packet(cms_batt_soc=200, plug_in_info_ac_charger_flag=1))
            self.assertEqual(missing_or_stale(self.collector.recovery_snapshot()), expected)
            self.assertEqual(self.collector.ready(), expected is None)
            body = render_metrics(self.collector.snapshot())
            self.assertEqual(b'ecoflow_battery_soc_percent{device="river3"} 0.0' in body, expected is None)

    def test_per_probe_success_does_not_resample_at_stale_boundary(self):
        self.collector.receive(packet(cms_batt_soc=55, plug_in_info_ac_charger_flag=0))
        pool = SessionPool(ServerConfig())
        with patch.object(pool, "get", return_value=self.collector), \
                patch.object(self.collector, "clock", side_effect=[1120, 1120.01]):
            for expected in (1, 0):
                body = render_metrics(pool.snapshot(self.collector.config)).decode()
                self.assertIn(f'probe_success{{device="river3"}} {expected}.0', body)
                self.assertIn(f'ecoflow_metric_available{{device="river3",metric="ac_connected"}} {expected}.0', body)

    def test_disconnect_and_new_data_after_capture_only_affect_next_probe(self):
        original = self.collector.snapshot
        def capture_then_change():
            captured = original()
            if captured["connected"]:
                self.collector._reset_connection()
            else:
                self.collector.connected = self.collector.subscribed = True
                self.collector.receive(packet(cms_batt_soc=30, plug_in_info_ac_charger_flag=1))
            return captured

        self.collector.receive(packet(cms_batt_soc=55, plug_in_info_ac_charger_flag=0))
        pool = SessionPool(ServerConfig())
        with patch.object(pool, "get", return_value=self.collector), \
                patch.object(self.collector, "snapshot", side_effect=capture_then_change):
            for flag in (0, None, 1):
                snap = pool.snapshot(self.collector.config)
                self.assertEqual(snap["probe_success"], flag is not None)
                self.assertEqual(snap["values"].get("plug_in_info_ac_charger_flag", {}).get("value"), flag)


class AuthTests(unittest.TestCase):
    def config(self):
        return Config("13800000000", " PRIVATE_PASSWORD ", "R655TEST1234")

    def test_login_distinguishes_transport_and_auth_without_exception_details(self):
        api = CloudAPI(self.config())
        secret = "PRIVATE_PASSWORD"
        for error, code, auth in [
            (urllib.error.URLError(ssl.SSLCertVerificationError(secret)), "tls_certificate", False),
            (ssl.SSLError(secret), "tls", False),
            (urllib.error.URLError(socket.gaierror(secret)), "dns", False),
            (TimeoutError(secret), "timeout", False),
            (urllib.error.URLError(OSError(secret)), "network", False),
            (urllib.error.HTTPError(secret, 401, secret, {}, None), "http_401", True),
            (urllib.error.HTTPError(secret, 403, secret, {}, None), "http_403", True),
            (urllib.error.HTTPError(secret, 429, secret, {}, None), "http_429", False),
        ]:
            with self.subTest(code=code), patch.object(api.opener, "open", side_effect=error):
                with self.assertRaises(CloudError) as caught:
                    api.login()
                self.assertEqual((caught.exception.stage, caught.exception.code, caught.exception.auth),
                                 ("login", code, auth))
                self.assertNotIn(secret, str(caught.exception))

    def test_mqtt_certificate_failure_is_redacted_and_does_not_force_relogin(self):
        client = Mock()
        client.connect.side_effect = ssl.SSLCertVerificationError("PRIVATE_PASSWORD")
        collector = Collector(self.config(), mqtt_factory=Mock(return_value=client))
        with self.assertLogs("ecoflow_exporter", level="WARNING") as logs:
            result = collector.account._session("123", ("mqtt.ecoflow.com", 8883, "USER", "SECRET"))
        self.assertEqual(result, SessionResult("connect_failed"))
        self.assertIn("code=tls_certificate", logs.output[0])
        self.assertNotIn("PRIVATE_PASSWORD", str(logs.output))
        client.disconnect.assert_called_once()

    def test_login_phone_and_password_contract(self):
        api = CloudAPI(self.config())
        with patch.object(api, "request", return_value={"token": "TOKEN", "user": {"userId": "123"}}) as request:
            self.assertEqual(api.login(), ("TOKEN", "123"))
            payload = request.call_args.kwargs["data"]
        self.assertEqual(payload["phone"], "13800000000")
        self.assertNotIn("email", payload)
        self.assertEqual(base64.b64decode(payload["password"]), b" PRIVATE_PASSWORD ")

    def test_certification_host_is_validated(self):
        api = CloudAPI(self.config())
        for host in ("mqtt.ecoflow.com.evil.example", "http://mqtt.ecoflow.com", "127.0.0.1"):
            with patch.object(api, "request", return_value={"url": host, "port": 8883,
                             "certificateAccount": "USER", "certificatePassword": "SECRET"}):
                with self.assertRaises(CloudError) as error:
                    api.certification("TOKEN", "123")
                self.assertNotIn("SECRET", str(error.exception))


class HTTPTests(unittest.TestCase):
    def test_health_and_readiness_use_the_same_pool_as_authenticated_probes(self):
        class OfflineAPI:
            calls = 0
            failed = threading.Event()

            def login(self):
                self.calls += 1
                self.failed.set()
                raise CloudError("login", "network")

        api = OfflineAPI()
        pool = SessionPool(ServerConfig(), api_factory=lambda config: api)
        server = http_server(pool, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(pool.stop)
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def get(path):
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                headers = {"Authorization": ProbeSessionTests.basic()} if path.startswith("/probe") else {}
                client.request("GET", path, headers=headers)
                response = client.getresponse()
                return response.status, response.read()
            finally:
                client.close()

        self.assertEqual(get("/readyz")[0], 503)
        for _ in range(3):
            status, body = get("/probe?sn=R655TEST1234")
            self.assertEqual(status, 200)
            self.assertIn(b'probe_success{device="river3"} 0.0', body)
            self.assertTrue(list(text_string_to_metric_families(body.decode())))
        self.assertTrue(api.failed.wait(2))
        self.assertEqual(api.calls, 1)
        self.assertEqual(get("/healthz")[0], 200)
        self.assertEqual(get("/readyz")[0], 503)
        self.assertEqual(get("/probe?sn=R654TEST5678")[0], 200)
        first, second = [entry.collector for entry in pool.sessions.values()]
        stats = pb.River3DisplayStatisticsRecordList()
        stats.list_info.add(statistics_object=pb.STATISTICS_OBJECT_AC_OUT_ENERGY, statistics_content=321)
        with first.lock:
            first.connected = first.subscribed = True
            first.receive(packet(cms_batt_soc=80, plug_in_info_ac_charger_flag=1, display_statistics_sum=stats))
        self.assertEqual(get("/readyz")[0], 200)
        first_body = get("/probe?sn=R655TEST1234")[1]
        second_body = get("/probe?sn=R654TEST5678")[1]
        for response, model in ((first_body, "RIVER 3 UPS"), (second_body, "RIVER 3")):
            info, = [s for f in text_string_to_metric_families(response.decode())
                     for s in f.samples if s.name == "ecoflow_device_info"]
            self.assertEqual(info.value, 1)
            self.assertEqual(info.labels, dict(device="river3", model=model, series="RIVER 3",
                                               identification="sn_prefix"))
        self.assertIn(b'probe_success{device="river3"} 1.0', first_body)
        self.assertIn(b'probe_success{device="river3"} 0.0', second_body)
        self.assertIn(b"# TYPE ecoflow_ac_output_energy_wh gauge", first_body)
        self.assertIn(b'ecoflow_ac_output_energy_wh{device="river3"} 321.0\n', first_body)
        self.assertNotIn(b"ecoflow_ac_output_energy_wh{", second_body)
        pool_body = get("/metrics")[1]
        self.assertEqual(api.calls, 1)
        self.assertIn(b"ecoflow_exporter_sessions 2\n", pool_body)
        self.assertIn(b"ecoflow_exporter_account_sessions 1\n", pool_body)
        self.assertIn(b"ecoflow_exporter_mqtt_connections 0\n", pool_body)
        self.assertNotIn(b"probe_success", pool_body)
        self.assertNotIn(b"ecoflow_device_info", pool_body)
        self.assertNotIn(b"ecoflow_ac_output_energy_wh", pool_body)
        first._reset_connection()
        self.assertEqual(get("/readyz")[0], 503)
        with second.lock:
            second.connected = second.subscribed = True
            second.receive(packet(cms_batt_soc=0, plug_in_info_ac_charger_flag=0))
        self.assertEqual(get("/readyz")[0], 200)
        pool.stop_event.set()
        self.assertEqual(get("/readyz")[0], 503)
        self.assertEqual(get("/healthz")[0], 503)


class ProbeSessionTests(unittest.TestCase):
    class FakeCollector:
        created = []

        def __init__(self, config):
            self.config = config
            self.started = self.stopped = 0
            self.created.append(self)

        def start(self):
            self.started += 1

        def stop(self):
            self.stopped += 1

        request_stop = stop

        def ready(self):
            return False

        def snapshot(self):
            return {"device": self.config.device_name, "connected": False, "subscribed": False,
                    "login_ok": False, "now": 1000, "stale_seconds": 120,
                    "last_live_timestamp": None, "values": {}, "counters": {}}

    def setUp(self):
        self.FakeCollector.created = []
        self.now = [1000.0]
        settings = ServerConfig(session_ttl_seconds=60, max_sessions=4)
        self.pool = SessionPool(settings, collector_factory=self.FakeCollector, clock=lambda: self.now[0])

    def config(self, password="PASSWORD", sn="R655TEST1234", name="river3"):
        return Config.from_probe({"account": "+86 13800000000", "password": password,
                                  "sn": sn, "device_name": name}, self.pool.settings)

    def test_same_configuration_reuses_collector_and_refreshes_lease(self):
        config = self.config()
        self.pool.snapshot(config)
        self.now[0] += 30
        self.pool.snapshot(self.config(name="ups"))
        self.assertEqual(len(self.FakeCollector.created), 1)
        self.assertEqual(self.FakeCollector.created[0].started, 1)
        self.assertEqual(self.FakeCollector.created[0].config.device_name, "river3")

    def test_changed_secret_or_sn_gets_a_distinct_collector(self):
        self.pool.snapshot(self.config())
        self.pool.snapshot(self.config(password="OTHER"))
        self.pool.snapshot(self.config(sn="R654TEST5678"))
        self.assertEqual(len(self.FakeCollector.created), 3)

    def test_simultaneous_first_scrapes_create_only_one_session(self):
        config = self.config()
        barrier = threading.Barrier(12)
        results = []
        def request():
            barrier.wait()
            results.append(self.pool.get(config))
        workers = [threading.Thread(target=request) for _ in range(12)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=2)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual(len(results), len(workers))
        self.assertEqual(len(self.FakeCollector.created), 1)
        self.assertTrue(all(item is self.FakeCollector.created[0] for item in results))

    def test_fingerprint_is_not_a_plaintext_credential_and_ignores_display_name(self):
        first = self.config(name="ups-one")
        second = self.config(name="ups-two")
        fingerprint = config_fingerprint(first)
        self.assertEqual(fingerprint, config_fingerprint(second))
        for secret in (first.account, first.password, first.sn):
            self.assertNotIn(secret, fingerprint)

    def test_idle_session_is_stopped_and_recreated(self):
        config = self.config()
        self.pool.snapshot(config)
        self.now[0] += 61
        self.assertEqual(self.pool.reap(), 1)
        self.assertEqual(self.FakeCollector.created[0].stopped, 1)
        self.pool.snapshot(config)
        self.assertEqual(len(self.FakeCollector.created), 2)

    @staticmethod
    def basic(credentials="13800000000:PRIVATE_PASSWORD"):
        return "Basic " + base64.b64encode(credentials.encode("utf-8")).decode("ascii")

    def serve_probe(self, pool):
        server = http_server(pool, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(pool.stop)
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def fetch(*authorizations, params=None):
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                query = "?" + urllib.parse.urlencode(params) if params else ""
                client.putrequest("GET", "/probe" + query)
                for value in authorizations:
                    client.putheader("Authorization", value)
                client.endheaders()
                response = client.getresponse()
                body = response.read()
                received = response.headers.as_bytes() + body
                for secret in ("13800000000", "ops@example.invalid", "R655TEST1234", "R654TEST5678", "PRIVATE_PASSWORD"):
                    self.assertNotIn(secret.encode().lower(), received.lower())
                for auth in authorizations:
                    token = auth.partition(" ")[2]
                    if token:
                        self.assertNotIn(token.encode(), received)
                if response.status == 401:
                    self.assertRegex(response.getheader("WWW-Authenticate", ""), r"^Basic(?: |$)")
                return response.status, body
            finally:
                client.close()

        return fetch

    def test_probe_http_reuses_session_and_does_not_return_credentials(self):
        fetch = self.serve_probe(self.pool)
        password = " PRIVATE_PASSWORD:密碼 :|+%&=?# "
        auth = self.basic(f"+86 13800000000:{password}")
        for name in ("ups", "river3"):
            status, body = fetch(auth, params={"sn": "r655test1234", "device_name": name,
                                               "api_host": "api-cn.ecoflow.com"})
            self.assertEqual(status, 200)
            self.assertIn(f'probe_success{{device="{name}"}} 0.0'.encode(), body)
        self.assertEqual(len(self.FakeCollector.created), 1)
        config = self.FakeCollector.created[0].config
        self.assertEqual((config.account, config.sn, config.password), ("13800000000", "R655TEST1234", password))

    def test_probe_one_account_isolates_devices_and_reuses_each_session(self):
        fetch = self.serve_probe(self.pool)
        auth = self.basic()
        devices = ("R655TEST1234", "R654TEST5678")
        for sn in devices * 2:
            self.assertEqual(fetch(auth, params={"sn": sn})[0], 200)
        self.assertEqual([c.config.sn for c in self.FakeCollector.created], list(devices))

    def test_probe_accepts_email_with_nondefault_api_host(self):
        fetch = self.serve_probe(self.pool)
        auth = self.basic("ops@example.invalid:PRIVATE_PASSWORD")
        status, _ = fetch(auth, params={"sn": "R655TEST1234", "api_host": "api.ecoflow.com"})
        self.assertEqual(status, 200)
        config = self.FakeCollector.created[0].config
        self.assertEqual((config.account, config.api_host), ("ops@example.invalid", "api.ecoflow.com"))

    def test_probe_missing_malformed_and_duplicate_authorization_are_challenged(self):
        fetch = self.serve_probe(self.pool)
        auth = self.basic()
        cases = {
            "missing": (),
            "empty": ("",),
            "no token": ("Basic",),
            "wrong scheme": ("Bearer PRIVATE_PASSWORD",),
            "invalid base64": (auth + "!",),
            "invalid utf8": ("Basic " + base64.b64encode(b"13800000000:\xff").decode(),),
            "missing colon": (self.basic("13800000000"),),
            "old account and sn": (self.basic("13800000000|R655TEST1234:PRIVATE_PASSWORD"),),
            "multiple pipes": (self.basic("13800000000|R655TEST1234|extra:PRIVATE_PASSWORD"),),
            "empty account": (self.basic(":PRIVATE_PASSWORD"),),
            "empty password": (self.basic("13800000000:"),),
            "control character": (self.basic("13800000000:p\r\nwd"),),
            "control in account": (self.basic("13800000000\t:PRIVATE_PASSWORD"),),
            "delete": (self.basic("13800000000:p\x7fwd"),),
            "oversized header": ("Basic " + "A" * 8192,),
            "duplicate": (auth, auth),
        }
        for case, headers in cases.items():
            with self.subTest(case=case):
                self.assertEqual(fetch(*headers)[0], 401)
                self.assertEqual(fetch(*headers, params={"sn": "R655TEST1234"})[0], 401)
        self.assertEqual(self.FakeCollector.created, [])

    def test_probe_invalid_target_and_unknown_query_do_not_start_collectors(self):
        fetch = self.serve_probe(self.pool)
        auth = self.basic()
        sn = "R655TEST1234"
        for header, params in (
            (self.basic("invalid:PRIVATE_PASSWORD"), {"sn": sn}),
            (self.basic("138:00000000:PRIVATE_PASSWORD"), {"sn": sn}),
            (auth, None),
            (auth, {"sn": ""}),
            (auth, {"sn": "bad-sn"}),
            (auth, [("sn", sn), ("sn", sn)]),
            (auth, {"sn": sn, "api_host": "invalid.example"}),
            (auth, {"sn": sn, "unknown": "value"}),
            (auth, {"sn": sn, "device_name": "ups-R655Test1234"}),
            (auth, {"sn": sn, "device_name": "ups-138 0000 0000"}),
            (auth, {"sn": sn, "device_name": "ups-PRIVATE_PASSWORD"}),
            (auth, [("sn", sn), ("device_name", "ups"), ("device_name", "other")]),
        ):
            with self.subTest(params=params):
                self.assertEqual(fetch(header, params=params)[0], 400)
        self.assertEqual(self.FakeCollector.created, [])

    def test_probe_query_credentials_require_opt_in_and_cannot_mix_with_basic(self):
        credentials = {"account": "13800000000", "password": "PRIVATE_PASSWORD"}
        target = {"sn": "R655TEST1234"}
        default = self.serve_probe(self.pool)
        legacy = self.serve_probe(SessionPool(ServerConfig(allow_legacy_query=True),
                                              collector_factory=self.FakeCollector))
        self.assertEqual(default(params={**target, **credentials})[0], 400)
        self.assertEqual(legacy()[0], 401)
        self.assertEqual(legacy(params=target)[0], 401)
        self.assertEqual(legacy(params=credentials)[0], 400)
        for fetch in (default, legacy):
            self.assertEqual(fetch(self.basic(), params={**target, **credentials})[0], 400)
            for key, value in credentials.items():
                self.assertEqual(fetch(params={**target, key: value})[0], 400)
                self.assertEqual(fetch(self.basic(), params={**target, key: value})[0], 400)
        self.assertEqual(self.FakeCollector.created, [])
        self.assertEqual(legacy(params={**target, **credentials})[0], 200)
        self.assertEqual(legacy(self.basic(), params=target)[0], 200)
        self.assertEqual(len(self.FakeCollector.created), 1)


class RecoveryTests(unittest.TestCase):
    def run_supervisor(self, outcomes):
        class FakeAPI:
            logins = 0
            certs = 0
            def login(self):
                self.logins += 1
                return "TOKEN", "123"
            def certification(self, token, uid):
                self.certs += 1
                return "mqtt.ecoflow.com", 8883, "USER", "PASSWORD"
        class BoundedStop:
            stopped = False
            def __init__(self): self.waits = []
            def is_set(self): return self.stopped
            def wait(self, delay):
                self.waits.append(delay)
                self.stopped = len(self.waits) >= len(outcomes)
                return self.stopped
        api = FakeAPI()
        collector = Collector(Config("13800000000", "PASSWORD", "R655TEST1234"), api=api, monotonic=lambda: 1000)
        collector.account.stop_event = BoundedStop()
        with patch.object(collector.account, "_session", side_effect=outcomes):
            collector.account.run()
        return collector, api

    def test_network_reconnect_reuses_login_and_certification_with_backoff(self):
        collector, api = self.run_supervisor([SessionResult() for _ in range(3)])
        self.assertEqual((api.logins, api.certs), (1, 1))
        waits = collector.account.stop_event.waits
        self.assertTrue(waits[0] < waits[1] < waits[2])
        self.assertEqual(collector.counters["reconnects"], 2)

    def test_mqtt_authorization_rejection_refreshes_cert_without_repeating_password_login(self):
        collector, api = self.run_supervisor([SessionResult("connect_rejected", auth=True), SessionResult()])
        self.assertEqual((api.logins, api.certs), (1, 2))
        self.assertEqual(collector.account.stop_event.waits[0], 300)
        self.assertEqual(collector.counters["auth_errors"], 1)

    def test_mqtt_session_requests_only_when_missing_or_stale_and_only_uses_get(self):
        class Reason:
            is_failure = False
            value = 0
        class Clock:
            now = 1000.0
        clock = Clock()
        created, published = threading.Event(), threading.Event()
        clients = []
        class FakeClient:
            def __init__(self, **kwargs):
                self.kwargs, self.sent = kwargs, []
                clients.append(self)
                created.set()
            def username_pw_set(self, *args): pass
            def tls_set_context(self, *args): pass
            def max_inflight_messages_set(self, limit): pass
            def max_queued_messages_set(self, limit): pass
            def connect(self, *args, **kwargs): pass
            def loop(self, timeout):
                if not hasattr(self, "started"):
                    self.started = True
                    self.on_connect(self, None, None, Reason(), None)
                    self.on_subscribe(self, None, 1, [Reason(), Reason()], None)
                else:
                    time.sleep(timeout)
                return 0
            def subscribe(self, topics): return 0, 1
            def publish(self, topic, payload, qos, retain):
                self.sent.append((topic, payload, qos, retain))
                published.set()
                return Mock(rc=0, is_published=lambda: True)
            def disconnect(self): self.on_disconnect(self, None, None, Reason(), None)
        collector = Collector(Config("13800000000", "PASSWORD", "R655TEST1234"),
                              clock=lambda: clock.now, monotonic=lambda: clock.now, mqtt_factory=FakeClient)
        worker = threading.Thread(target=collector.account._session, args=("123", ("mqtt.ecoflow.com", 8883, "U", "P")), daemon=True)
        worker.start()
        try:
            self.assertTrue(created.wait(2))
            self.assertTrue(published.wait(2))
            collector.receive(packet(cms_batt_soc=80, pow_get_ac_in=100, plug_in_info_ac_charger_flag=1))
            clock.now += 60
            time.sleep(0.6)
            self.assertEqual(len(clients[0].sent), 1)
            published.clear()
            clock.now += 121
            self.assertTrue(published.wait(2))
            self.assertEqual(len(clients[0].sent), 2)
            self.assertEqual(collector.counters["reads_no_data"], 1)
            self.assertEqual(collector.counters["reads_stale"], 1)
            for topic, payload, qos, retain in clients[0].sent:
                self.assertTrue(topic.endswith("/thing/property/get"))
                self.assertEqual((qos, retain), (1, False))
                header = pb.River3HeaderMessage.FromString(payload).header[0]
                self.assertFalse(header.HasField("pdata"))
                self.assertFalse(header.HasField("cmd_func"))
        finally:
            collector.account.stop_event.set()
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()

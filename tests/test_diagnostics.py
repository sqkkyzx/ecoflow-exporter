"""Offline diagnostics through the real supervisor, callbacks and /probe exposition."""
import json
from pathlib import Path
import platform
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from prometheus_client.parser import text_string_to_metric_families

from ecoflow_exporter import build_info
from ecoflow_exporter.cloud import CloudAPI, CloudError
from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import Config, ServerConfig
from ecoflow_exporter.metrics import render_metrics
from ecoflow_exporter.sessions import SessionPool


def samples(body):
    return [sample for family in text_string_to_metric_families(body.decode()) for sample in family.samples]


def reason(code):
    return SimpleNamespace(is_failure=code >= 128, value=code)


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.config = Config("FAKE_ACCOUNT", "FAKE_PASSWORD", "R655TEST1234", "ups")
        self.api = Mock()
        self.api.login.return_value = ("FAKE_TOKEN", "1234567890")
        self.api.certification.return_value = ("broker.example.invalid", 8883, "FAKE_USER", "FAKE_SECRET")
        self.client = Mock()
        self.client.subscribe.return_value = (0, 1)
        self.collector = Collector(self.config, api=self.api, clock=lambda: self.now,
                                   mqtt_factory=lambda **kw: self.client)
        self.pool = SessionPool(ServerConfig(), collector_factory=lambda cfg: self.collector)
        self.collector.start = Mock()
        self.addCleanup(self.pool.stop)

    def value(self, name, **labels):
        snapshot = self.pool.snapshot(self.config)
        rows = [s.value for s in samples(render_metrics(snapshot)) if s.name == "ecoflow_" + name
                and s.labels == dict(device="ups", **labels)]
        self.assertLessEqual(len(rows), 1)
        return rows[0] if rows else None

    def state(self, expected):
        snap = self.pool.snapshot(self.config)
        self.assertEqual(snap["probe_success"], expected == "ready")
        states = [(s.labels["state"], s.value) for s in samples(render_metrics(snap))
                  if s.name == "ecoflow_collection_state"]
        self.assertEqual(states, [(expected, 1)])

    def live(self, **fields):
        self.collector.receive(json.dumps({"params": fields}).encode())

    def run_attempts(self, count=1):
        # Fake callbacks finish synchronously. Bound the outer loop at retry waits.
        stop = self.collector.account.stop_event
        def wait(delay):
            if stop.wait.call_count >= count:
                stop.set()
            return stop.is_set()
        with patch.object(stop, "wait", side_effect=wait) as waits, \
                self.assertLogs("ecoflow_exporter", level="WARNING") as logs:
            self.collector.account.run()
        self.assertEqual(waits.call_count, count)
        text = "\n".join(logs.output) + render_metrics(self.pool.snapshot(self.config)).decode()
        for secret in (self.config.account, self.config.password, self.config.sn, "FAKE_TOKEN", "1234567890",
                       "FAKE_USER", "FAKE_SECRET", "broker.example.invalid", "/app/"):
            self.assertNotIn(secret, text)
        return text

    def connect(self, code=0):
        self.client.on_connect(self.client, None, None, reason(code), None)

    def subscribe(self, *codes):
        self.client.on_subscribe(self.client, None, 1, [reason(n) for n in codes], None)

    def disconnect(self):
        self.client.on_disconnect(self.client, None, None, reason(128), None)

    def test_waiting_silent_incomplete_ready_and_expired_at_one_instant(self):
        self.state("starting")
        c = self.collector
        c.subscribed_at = self.now
        c.connected = c.subscribed = True
        self.now += 120
        self.state("waiting_data")
        self.now += 0.1
        c.receive(b'{"params":{"cmsBattSoc":75}}', retained=True)
        self.state("no_data")
        self.live(bms_batt_soc=0)
        self.state("incomplete_data")
        self.assertIsNone(self.value("last_success_timestamp_seconds"))
        self.live(plug_in_info_ac_charger_flag=0)
        self.state("ready")
        last = self.now
        self.now += 30
        self.live(pow_get_ac_in=12)
        self.live(cms_batt_soc=201)
        c.receive(b'{"params":{"cmsBattSoc":75}}', reply=True)
        c.receive(b'{"operateType":"latestQuotas","data":{"quotaMap":{"cmsBattSoc":30}}}')
        self.assertEqual(self.value("last_success_timestamp_seconds"), last)
        self.now = last + 120
        self.state("ready")
        self.now += 0.1
        self.live(cms_batt_soc=40)
        self.state("stale_data")
        self.assertEqual(self.value("last_success_timestamp_seconds"), last)
        c._reset_connection()
        self.state("disconnected")
        self.assertEqual(self.value("last_success_timestamp_seconds"), last)
        self.now = last - 1
        self.assertIsNone(self.value("last_success_timestamp_seconds"))

    def test_cloud_failure_streak_survives_scrapes_and_clears_on_valid_core_update(self):
        self.api.login.side_effect = CloudError("login", "FAKE_PASSWORD", auth=True)
        self.run_attempts(2)
        self.state("login_failed")
        self.assertEqual(self.value("last_failure_timestamp_seconds", reason="login_failed"), self.now)
        self.assertEqual(self.value("consecutive_failures"), 2)
        self.assertEqual(self.value("mqtt_reconnects_total"), 0)
        self.assertEqual(self.api.login.call_count, 2)
        self.api.certification.assert_not_called()
        self.now += 5
        c = self.collector
        c.connected = c.subscribed = True
        self.live(cms_batt_soc=81)
        self.assertEqual(self.value("consecutive_failures"), 2)
        self.live(plug_in_info_ac_charger_flag=1)
        self.state("ready")
        self.assertEqual(self.value("consecutive_failures"), 0)
        self.assertEqual(self.value("last_success_timestamp_seconds"), 1005)
        self.assertEqual(self.value("last_failure_timestamp_seconds", reason="login_failed"), 1000)

    def test_certification_and_login_are_distinct_and_opaque_codes_are_not_logged(self):
        self.api.certification.side_effect = CloudError("certification", "timeout")
        self.run_attempts()
        self.state("certification_failed")
        self.assertEqual(self.value("login_success"), 1)
        self.assertEqual(self.value("mqtt_connection_attempts_total"), 0)
        api = CloudAPI(self.config)
        with patch.object(api.opener, "open") as opener:
            opener.return_value.__enter__.return_value.read.return_value = b'{"code":"FAKE_PASSWORD"}'
            with self.assertRaises(CloudError) as error:
                api.login()
        self.assertEqual(error.exception.code, "api_rejected")
        self.assertNotIn("FAKE_PASSWORD", str(error.exception))

    def test_connect_rejection_retains_code_without_changing_retry(self):
        self.client.loop.side_effect = lambda timeout: self.connect(135)
        self.client.disconnect.side_effect = self.disconnect
        self.run_attempts(2)
        self.state("connect_rejected")
        self.assertEqual(self.value("mqtt_last_rejection_code", operation="connect"), 135)
        self.assertEqual(self.value("mqtt_reconnects_by_reason_total", reason="connect_rejected"), 1)
        self.assertEqual(self.value("mqtt_reconnects_total"), 1)
        self.assertEqual(self.api.login.call_count, 1)
        self.assertEqual(self.api.certification.call_count, 2)
        self.client.subscribe.assert_not_called()
        self.client.publish.assert_not_called()

    def test_first_rejected_snapshot_is_complete_before_supervisor_resumes(self):
        seen = []
        def callback(timeout):
            if self.client.loop.call_count == 1:
                self.connect(135)
            else:
                self.connect()
                self.subscribe(128, 1)
            seen.append(self.collector.snapshot())
            self.disconnect()
            seen.append(self.collector.snapshot())
        self.client.loop.side_effect = callback
        self.client.disconnect.side_effect = self.disconnect
        self.run_attempts(2)
        for index, snapshot in enumerate(seen):
            expected = "connect_rejected" if index < 2 else "subscription_rejected"
            self.assertEqual(snapshot["phase"], expected)
            self.assertEqual(snapshot["last_failure"], expected)
            self.assertEqual(snapshot["last_failure_timestamp"], self.now)
            self.assertEqual(snapshot["rejections"], {"connect": 135} if index < 2 else {"property": 128})
            self.assertEqual(snapshot["consecutive_failures"], index // 2 + 1)
            self.assertEqual(snapshot["counters"]["auth_errors"], index // 2 + 1)
        self.assertEqual(self.value("consecutive_failures"), 2)

    def test_suback_reports_failed_operation_only_and_does_not_leak_topic(self):
        def reject(timeout):
            self.connect()
            self.subscribe(1, 128)
            self.disconnect()
        self.client.loop.side_effect = reject
        self.client.disconnect.side_effect = self.disconnect
        log = self.run_attempts()
        self.assertIn("operation=get_reply code=128", log)
        self.state("subscription_rejected")
        self.assertIsNone(self.value("mqtt_last_rejection_code", operation="property"))
        self.assertEqual(self.value("mqtt_last_rejection_code", operation="get_reply"), 128)
        self.client.publish.assert_not_called()

    def test_multiple_failures_preserve_cause_of_next_mqtt_retry(self):
        self.api.certification.side_effect = [self.api.certification.return_value,
                                              CloudError("certification", "network"),
                                              self.api.certification.return_value]
        def callback(timeout):
            self.connect()
            if self.client.loop.call_count == 1:
                self.subscribe(128, 128)
            else:
                self.subscribe(1, 1)
                self.live(cms_batt_soc=74, plug_in_info_ac_charger_flag=1)
            self.disconnect()
        self.client.loop.side_effect = callback
        self.run_attempts(4)
        self.state("disconnected")
        self.assertEqual(self.value("mqtt_reconnects_total"), 2)
        for operation in ("property", "get_reply"):
            self.assertEqual(self.value("mqtt_last_rejection_code", operation=operation), 128)
        for cause in ("subscription_rejected", "disconnected"):
            self.assertEqual(self.value("mqtt_reconnects_by_reason_total", reason=cause), 1)
        self.assertEqual(self.value("consecutive_failures"), 1)
        self.assertEqual(self.value("last_success_timestamp_seconds"), self.now)
        self.assertIsNone(self.value("ac_connected"))

    def test_transport_error_and_timeout_causes(self):
        self.client.connect.side_effect = [socket.gaierror("FAKE_USER"), TimeoutError("FAKE_PASSWORD"), None]
        self.collector.account.monotonic = lambda: self.now
        def no_connack(timeout):
            self.now += 31
            return 0
        self.client.loop.side_effect = no_connack
        self.run_attempts(3)
        self.state("connect_timeout")
        self.assertEqual(self.value("mqtt_reconnects_by_reason_total", reason="connect_failed"), 1)
        self.assertEqual(self.value("mqtt_reconnects_by_reason_total", reason="connect_timeout"), 1)
        self.assertEqual(self.value("consecutive_failures"), 3)
        self.assertEqual(self.api.login.call_count, 1)
        self.assertEqual(self.api.certification.call_count, 1)

    def test_disconnect_before_suback_is_neither_a_login_failure_nor_a_rejection(self):
        def callback(timeout):
            self.connect()
            self.disconnect()
        self.client.loop.side_effect = callback
        self.run_attempts()
        self.state("subscription_failed")
        self.assertEqual(self.value("auth_errors_total"), 0)
        self.assertIsNone(self.value("mqtt_last_rejection_code", operation="property"))

    def test_early_property_before_suback_keeps_actual_receipt_time(self):
        c = self.collector
        c._record_failure("connect_failed")
        seen = []
        def callback(timeout):
            self.connect()
            self.live(cms_batt_soc=0, plug_in_info_ac_charger_flag=0)
            seen.append(c.snapshot())
            self.now += 7
            self.subscribe(1, 1)
            seen.append(c.snapshot())
            self.disconnect()
        self.client.loop.side_effect = callback
        self.run_attempts()
        before, after = seen
        self.assertIsNone(before["last_success_timestamp"])
        self.assertEqual(before["consecutive_failures"], 1)
        self.assertEqual(after["subscribed_at"], 1007)
        self.assertEqual(after["last_success_timestamp"], 1000)
        self.assertEqual(after["consecutive_failures"], 0)
        self.assertEqual(after["counters"]["ac_outages"], 0)

    def test_malformed_broker_metadata_is_attributed_to_certification(self):
        self.api.certification.side_effect = ValueError("FAKE_SECRET")
        self.run_attempts()
        self.state("certification_failed")
        self.assertEqual(self.value("mqtt_connection_attempts_total"), 0)

    def test_new_label_values_are_bounded_and_never_take_raw_error_strings(self):
        snapshot = self.collector.snapshot()
        snapshot.update(phase="FAKE_PASSWORD", last_failure="FAKE_USER", last_failure_timestamp=992,
                        rejections={"FAKE_TOKEN": 128, "connect": "FAKE_USER", "property": 999},
                        reconnects_by_reason={"FAKE_SECRET": 1})
        body = render_metrics(snapshot)
        self.assertNotIn(b"FAKE_", body)
        self.assertNotIn(b"ecoflow_mqtt_last_rejection_code", body)

    def test_build_info_is_pool_only_and_revision_is_checked(self):
        with patch.object(Path, "read_text", return_value="FAKE_PASSWORD\n"):
            self.assertEqual(build_info._revision(), "unknown")
        with patch.object(Path, "read_text", return_value="a" * 40 + "\n"):
            self.assertEqual(build_info._revision(), "a" * 40)
        with patch.object(build_info, "REVISION", "a" * 40):
            info, = [s for s in samples(self.pool.metrics()) if s.name == "ecoflow_exporter_build_info"]
        self.assertEqual(info.value, 1)
        self.assertEqual(info.labels, dict(version=build_info.VERSION, revision="a" * 40,
                                           python_version=platform.python_version()))
        self.assertFalse(self.pool.sessions)
        self.assertNotIn(b"build_info", render_metrics(self.pool.snapshot(self.config)))

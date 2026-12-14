"""Deterministic clock and broker failures for the shared account worker."""
from dataclasses import replace
from itertools import count
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from ecoflow_exporter.cloud import CloudError
from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import Config
from ecoflow_exporter.metrics import collection_state
from ecoflow_exporter.mqtt_session import Backoff, MQTTConnection, SessionResult


def reason(code):
    return SimpleNamespace(is_failure=code >= 128, value=code)


class AccountRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.api = Mock()
        self.api.login.return_value = ("FAKE_TOKEN", "123")
        self.cfg = Config("FAKE_ACCOUNT", "FAKE_PASSWORD", "R655TEST0001", mqtt_credential_ttl_seconds=90)
        self.one = Collector(self.cfg, api=self.api, clock=self.clock, monotonic=self.clock)
        self.account = self.one.account
        self.two = self.add_device("R655TEST0002")
        self.client = Mock()
        self.mids = count(1)
        self.client.subscribe.side_effect = lambda topics: (0, next(self.mids))
        self.client.unsubscribe.return_value = (0, 99)
        self.client.publish.return_value.rc = 0
        self.account.last_cert = self.now
        self.account.mqtt_factory = Mock(return_value=self.client)
        self.connect()
        self.logs = self.enterContext(self.assertLogs("ecoflow_exporter", level="INFO"))

    def tearDown(self):
        for secret in ("FAKE_", "R655TEST", "/app/", "broker.example.invalid"):
            self.assertNotIn(secret, "\n".join(self.logs.output))

    def clock(self):
        return self.now

    def add_device(self, sn):
        return Collector(replace(self.cfg, sn=sn), account=self.account, clock=self.clock, monotonic=self.clock)

    def connect(self):
        self.conn = MQTTConnection(self.account, self.client, "123")
        self.conn.on_connect(self.client, None, None, reason(0), None)

    def suback(self, mid, *codes):
        self.conn.on_subscribe(self.client, None, mid, [reason(code) for code in codes], None)

    def message(self, device, soc=60, flag=1, *, topic=None, retained=False):
        payload = ('{"params":{"cms_batt_soc":%d,"plug_in_info_ac_charger_flag":%d}}' % (soc, flag)).encode()
        msg = SimpleNamespace(topic=topic or f"/app/device/property/{device.config.sn}", payload=payload, retain=retained)
        self.conn.on_message(self.client, None, msg)

    def advance(self, elapsed):
        self.now += elapsed
        self.conn._tick(self.now)

    def test_out_of_order_rejection_retries_only_denied_device(self):
        self.suback(2, 1, 1)
        self.message(self.two, 0, 0)
        self.message(self.one)
        self.suback(1, 1, 128)
        self.assertTrue(self.two.ready())
        self.assertFalse(self.one.ready())
        self.assertEqual(self.one.values, {})
        self.assertEqual(self.one.rejections, {"get_reply": 128})
        self.assertEqual(self.two.rejections, {})
        self.suback(1, 1, 1)  # Duplicate ACK.
        self.message(self.one)
        self.assertFalse(self.one.subscribed)
        self.assertFalse(self.one.values)
        self.advance(299)
        self.assertEqual(self.client.subscribe.call_count, 2)
        self.message(self.two)
        self.advance(1)
        self.assertEqual(self.client.subscribe.call_count, 3)
        self.assertEqual(self.client.subscribe.call_args, self.client.subscribe.call_args_list[0])
        self.suback(3, 1, 1)
        self.message(self.one, 43)
        for device in (self.one, self.two):
            self.assertTrue(device.ready())
            self.assertEqual(device.consecutive_failures, 0)
            self.assertEqual(device.counters["reconnects"], 0)
        self.assertFalse(self.conn.result.recorded)
        self.assertEqual(self.two.counters["auth_errors"], 0)
        self.assertEqual(self.one.counters["auth_errors"], 1)

    def test_timeout_late_and_malformed_ack_local_enqueue_error_then_recovery(self):
        self.suback(1, 1, 1)
        self.message(self.one)
        self.message(self.two)
        self.advance(30)
        self.assertEqual(collection_state(self.two.snapshot()), "subscription_timeout")
        self.assertFalse(self.two.values)
        self.suback(2, 1, 1)
        self.assertFalse(self.two.subscribed)
        self.advance(6)
        self.suback(3, 1)  # Both subscriptions must be acknowledged.
        self.assertEqual(self.two.phase, "subscription_failed")
        self.client.subscribe.side_effect = [OSError("FAKE_SECRET"), (0, 4)]
        self.advance(12)
        self.assertEqual(self.two.consecutive_failures, 3)
        self.advance(24)
        self.suback(4, 1, 1)
        self.message(self.two)
        self.assertTrue(self.one.ready() and self.two.ready())
        self.assertEqual(self.one.consecutive_failures, 0)
        self.assertEqual(self.two.counters["auth_errors"], 0)
        self.client.publish.assert_not_called()

    def test_retired_pending_mid_cannot_acknowledge_a_new_lease(self):
        self.suback(1, 1, 1)
        self.two.request_stop()
        new = self.add_device(self.two.config.sn)
        self.advance(1)
        self.message(self.two)  # In-flight report from the old lease, before UNSUBACK.
        self.conn.on_unsubscribe(self.client, None, 99, [], None)
        self.suback(2, 1, 1)
        self.assertFalse(new.subscribed)
        self.suback(3, 1, 1)
        self.assertTrue(new.subscribed)
        self.assertFalse(new.values)
        self.message(new, 42)
        self.assertTrue(new.ready())
        self.assertFalse(self.two.subscribed)
        self.assertEqual(self.client.unsubscribe.call_count, 1)

    def test_exact_topics_retained_reply_and_decode_errors_never_cross_devices(self):
        self.suback(1, 1, 1)
        self.suback(2, 1, 1)
        self.message(self.one, topic=f"/app/device/property/{self.one.config.sn}/extra")
        self.message(self.one, topic=f"/app/456/{self.one.config.sn}/thing/property/get_reply")
        self.message(self.one, retained=True)
        self.message(self.one, topic=f"/app/123/{self.one.config.sn}/thing/property/get_reply")
        with patch.object(self.one.decoder, "decode", side_effect=ValueError("FAKE_USER")):
            self.message(self.one)
        self.message(self.two, 0, 0)
        self.assertEqual(self.one.counters["messages"], 3)
        self.assertEqual(self.one.counters["cached"], 2)
        self.assertEqual(self.one.counters["decode_errors"], 1)
        self.assertFalse(self.one.values)
        self.assertTrue(self.two.ready())
        self.assertEqual(self.two.counters["messages"], 1)

    def test_shared_disconnect_breaks_ac_pairing_and_preserves_individual_read_cooldowns(self):
        self.suback(1, 1, 1)
        self.suback(2, 1, 1)
        self.message(self.one)
        self.message(self.one, flag=0)
        self.client.publish.side_effect = OSError("FAKE_SECRET")
        self.advance(1)
        self.assertEqual(self.two.counters["read_errors"], 1)
        self.assertEqual(self.one.counters["reads_no_data"], 0)
        self.conn.on_disconnect(self.client, None, None, reason(128), None)
        for device in (self.one, self.two):
            self.assertFalse(device.values)
            self.assertFalse(device.connected or device.subscribed)
        old = self.conn
        self.connect()
        self.suback(3, 1, 1)
        self.suback(4, 1, 1)
        old.on_disconnect(self.client, None, None, reason(128), None)
        self.client.publish.side_effect = None
        self.advance(1)
        self.assertEqual(self.one.counters["reads_no_data"], 1)
        self.assertEqual(self.two.counters["reads_no_data"], 1)
        self.message(self.one)
        self.advance(29)
        self.assertEqual(self.two.counters["reads_no_data"], 2)
        self.assertEqual(self.one.ac_events.outages, 1)
        self.assertEqual(self.one.ac_events.restores, 0)
        self.assertEqual(self.two.ac_events.outages, 0)
        self.assertTrue(self.one.ready())

    def test_all_explicit_denials_refresh_after_cooldown_but_a_late_joiner_can_succeed(self):
        self.suback(1, 1, 128)
        self.suback(2, 128, 1)
        self.advance(299)
        self.assertFalse(self.conn.result.recorded)
        third = self.add_device("R655TEST0003")
        self.advance(1)
        self.suback(3, 1, 1)
        self.message(third)
        self.assertTrue(third.ready())
        self.assertFalse(self.conn.result.recorded)
        self.suback(4, 1, 128)
        self.suback(5, 128, 1)
        third.request_stop()
        self.advance(1)
        self.assertTrue(self.conn.result.recorded and self.conn.result.auth)
        self.assertEqual(self.conn.result.failure, "subscription_rejected")
        for device in (self.one, self.two):
            self.assertEqual(device.consecutive_failures, 2)
            self.assertEqual(device.counters["auth_errors"], 2)

    def test_partial_denial_cooldown_survives_transport_loss(self):
        self.suback(1, 128, 1)
        self.suback(2, 1, 1)
        self.conn.on_disconnect(self.client, None, None, reason(128), None)
        self.now += 5
        self.connect()
        self.assertEqual(self.client.subscribe.call_count, 3)
        self.assertEqual(self.client.subscribe.call_args, self.client.subscribe.call_args_list[1])
        self.suback(3, 1, 1)
        self.message(self.two)
        self.assertTrue(self.two.ready())
        self.assertEqual(self.one.phase, "subscription_rejected")
        self.advance(294)
        self.assertEqual(self.client.subscribe.call_count, 3)
        self.advance(1)
        self.assertEqual(self.client.subscribe.call_count, 4)
        self.suback(4, 1, 1)
        self.assertTrue(self.one.subscribed)

    def test_missing_puback_does_not_accumulate_requests_or_starve_other_devices(self):
        self.suback(1, 1, 1)
        self.suback(2, 1, 1)
        pending = Mock(rc=0)
        pending.is_published.return_value = False
        self.client.publish.return_value = pending
        for _ in range(25):
            self.message(self.two)
            self.advance(30)
        self.assertEqual(self.one.counters["reads_no_data"], 1)
        self.assertEqual(self.two.counters["reads_stale"], 0)
        self.advance(121)
        self.assertEqual(self.two.counters["reads_stale"], 1)
        pending.is_published.return_value = True
        self.advance(1)
        self.assertEqual(self.one.counters["reads_no_data"], 2)
        self.assertEqual(self.two.counters["reads_stale"], 1)

    def test_stability_requires_a_full_minute_with_a_subscription(self):
        self.suback(1, 1, 1)
        self.advance(59)
        self.conn.on_disconnect(self.client, None, None, reason(128), None)
        self.assertFalse(self.conn.result.stable)
        self.connect()
        self.suback(3, 1, 1)
        self.advance(60)
        self.conn.on_disconnect(self.client, None, None, reason(128), None)
        self.assertTrue(self.conn.result.stable)


class CredentialTests(unittest.TestCase):
    def supervise(self, *, ttl=90, waits, outcomes, certs=None):
        now = 0
        config = Config("FAKE_ACCOUNT", "FAKE_PASSWORD", "R655TEST0001", mqtt_credential_ttl_seconds=ttl)
        self.api = Mock()
        self.api.login.side_effect = [("TOKEN1", "1"), ("TOKEN2", "2")]
        self.api.certification.side_effect = certs or ["first", "second", "third"]
        self.device = Collector(config, api=self.api, monotonic=lambda: now)
        self.peer = Collector(replace(config, sn="R655TEST0002"), account=self.device.account)
        account = self.device.account
        self.delays = []

        def wait(delay):
            nonlocal now
            self.delays.append(delay)
            now += waits[len(self.delays) - 1]
            if len(self.delays) == len(waits):
                account.stop_event.set()

        with patch.object(account.stop_event, "wait", side_effect=wait), \
                patch.object(account, "_session", side_effect=outcomes) as connect, \
                self.assertLogs("ecoflow_exporter", level="INFO"):
            account.run()
        self.attempts = connect.call_args_list
        for device in (self.device, self.peer):
            self.assertEqual(device.counters["reconnects"], sum(device.reconnects_by_reason.values()))
            self.assertEqual(device.counters["connection_attempts"], len(self.attempts))

    def test_refresh_before_reconnect_only_at_age_limit_with_same_token(self):
        for ttl, last in ((90, "second"), (0, "first")):
            with self.subTest(ttl=ttl):
                self.supervise(ttl=ttl, waits=[89, 1, 0], outcomes=[SessionResult() for _ in range(3)])
                self.assertEqual(self.attempts, [call("1", "first"), call("1", "first"), call("1", last)])
                self.assertEqual(self.api.login.call_count, 1)
                self.assertEqual(self.api.certification.call_count, 2 if ttl else 1)

    def test_rate_limit_does_not_discard_token_or_original_reconnect_reason(self):
        self.supervise(waits=[300, 300, 0], outcomes=[SessionResult("connect_rejected", auth=True), SessionResult()],
                       certs=["old", CloudError("certification", "http_429"), "fresh"])
        self.assertEqual(self.api.login.call_count, 1)
        self.assertEqual(self.api.certification.call_args_list, [call("TOKEN1", "1")] * 3)
        self.assertEqual(self.attempts, [call("1", "old"), call("1", "fresh")])
        self.assertEqual(self.delays[:2], [300, 300])
        self.assertEqual(self.peer.reconnects_by_reason, {"connect_rejected": 1})
        self.assertEqual(self.peer.counters["auth_errors"], 1)

    def test_expired_login_during_refresh_reauthenticates_once_for_both(self):
        self.supervise(ttl=0, waits=[300, 300, 0], outcomes=[SessionResult("connect_rejected", auth=True), SessionResult()],
                       certs=["old", CloudError("certification", "http_401", auth=True), "fresh"])
        self.assertEqual(self.api.login.call_count, 2)
        self.assertEqual(self.api.certification.call_args_list[-1], call("TOKEN2", "2"))
        self.assertEqual(self.attempts, [call("1", "old"), call("2", "fresh")])
        for device in (self.device, self.peer):
            self.assertEqual(device.counters["login_attempts"], 2)
            self.assertEqual(device.counters["cert_refreshes"], 3)
            self.assertEqual(device.counters["auth_errors"], 2)
            self.assertTrue(device.login_ok)

    def test_flapping_connection_does_not_reset_backoff_and_jitter_respects_bounds(self):
        self.supervise(waits=[0] * 4, outcomes=[SessionResult("disconnected", stable=stable)
                                               for stable in (False, False, True, False)])
        first, second, reset, next_delay = self.delays
        self.assertTrue(first < second and reset < next_delay)
        self.assertLessEqual(reset, 6)
        retry = Backoff(Config("fake", "unused", "R655TEST0001", reconnect_max_seconds=9))
        self.assertTrue(all(5 <= retry.next_delay() <= 9 for _ in range(100)))

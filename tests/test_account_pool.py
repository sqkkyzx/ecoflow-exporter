"""Account sharing through the production pool with offline cloud and MQTT clients."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from ecoflow_exporter.cloud import CloudError
from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import Config, ServerConfig
from ecoflow_exporter.sessions import SessionPool, SessionPoolFull, SessionPoolStopped


def broker(**kwargs):
    """Acknowledge queued subscriptions on the next network loop."""
    client = Mock()
    ok = SimpleNamespace(is_failure=False, value=1)
    client.subscribe.side_effect = lambda topics: (0, client.subscribe.call_count)
    client.publish.return_value.rc = 0
    acknowledged = 0

    def loop(timeout):
        nonlocal acknowledged
        if client.loop.call_count == 1:
            client.on_connect(client, None, None, ok, None)
        while acknowledged < client.subscribe.call_count:
            acknowledged += 1
            client.on_subscribe(client, None, acknowledged, [ok, ok], None)
        time.sleep(0.005)
        return 0

    client.loop.side_effect = loop
    return client


class AccountPoolTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.target = Config("office@example.invalid", "FAKE_PASSWORD", "R655TEST0001", "one", "api.ecoflow.com")
        self.api = Mock()
        self.api.login.return_value = ("FAKE_TOKEN", "9876543210")
        self.api.certification.return_value = ("mqtt.example.invalid", 8883, "FAKE_USER", "FAKE_SECRET")
        self.api_factory = Mock(return_value=self.api)
        self.mqtt_factory = Mock(side_effect=broker)
        self.pool = SessionPool(ServerConfig(max_sessions=4, session_ttl_seconds=30),
                                api_factory=self.api_factory, mqtt_factory=self.mqtt_factory, clock=lambda: self.now)
        self.addCleanup(self.pool.stop, timeout=2)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("Timed out waiting for account worker")
            time.sleep(0.005)

    def counts(self, devices, accounts, connections):
        body = self.pool.metrics().decode()
        for name, value in (("sessions", devices), ("account_sessions", accounts), ("mqtt_connections", connections)):
            self.assertIn(f"ecoflow_exporter_{name} {value}\n", body)
        for secret in (self.target.account, self.target.password, self.target.api_host, "R655TEST", "FAKE_",
                       "9876543210", "mqtt.example.invalid", *self.pool.accounts, *self.pool.sessions):
            self.assertNotIn(secret, body)

    def block_login(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def login():
            release.wait(5)
            return self.api.login.return_value

        self.api.login.side_effect = login
        return release

    def test_concurrent_first_scrapes_share_one_inflight_login_and_one_connection(self):
        release = self.block_login()
        start = threading.Barrier(12, timeout=3)

        def scrape(index):
            start.wait()
            return self.pool.get(replace(self.target, sn=f"R655TEST{index % 3:04d}", device_name=f"alias-{index}"))

        with ThreadPoolExecutor(max_workers=12) as executor:
            devices = list(executor.map(scrape, range(12)))
        self.wait_for(lambda: self.api.login.called)
        self.assertEqual(len(set(devices)), 3)
        self.assertEqual((self.pool.created_total, self.pool.reused_total), (3, 9))
        self.assertTrue(all(d.snapshot()["phase"] == "login" for d in devices))
        self.counts(3, 1, 0)
        self.api.certification.assert_not_called()
        release.set()
        self.wait_for(lambda: all(d.snapshot()["subscribed"] for d in devices))
        self.counts(3, 1, 1)
        late = self.pool.get(replace(self.target, sn="R655TEST0003"))
        state = late.snapshot()
        self.assertTrue(state["login_ok"] and state["connected"])
        for key in ("login_attempts", "cert_refreshes", "connection_attempts", "reconnects"):
            self.assertEqual(state["counters"][key], 0)
        self.wait_for(lambda: late.snapshot()["subscribed"])
        self.counts(4, 1, 1)
        self.api_factory.assert_called_once()
        self.assertFalse(late.account.config.sn or late.account.config.device_name)
        self.api.login.assert_called_once_with()
        self.api.certification.assert_called_once_with("FAKE_TOKEN", "9876543210")
        self.mqtt_factory.assert_called_once()

    def test_same_sn_under_distinct_credentials_and_hosts_never_shares_state(self):
        logs = self.enterContext(self.assertLogs("ecoflow_exporter", level="WARNING"))
        original = self.pool.get(self.target)
        self.wait_for(lambda: original.snapshot()["subscribed"])
        original.receive(b'{"params":{"cms_batt_soc":0,"plug_in_info_ac_charger_flag":0}}')
        self.assertTrue(original.ready())
        user = self.pool.get(replace(self.target, account="other@example.invalid"))
        region = self.pool.get(replace(self.target, api_host="api-e.ecoflow.com"))
        self.wait_for(lambda: user.snapshot()["subscribed"] and region.snapshot()["subscribed"])
        denied = Mock()
        denied.login.side_effect = CloudError("login", "http_401", auth=True)
        self.api_factory.return_value = denied
        changed = self.pool.get(replace(self.target, password=self.target.password + " "))
        self.wait_for(lambda: changed.snapshot()["phase"] == "login_failed")
        self.assertFalse(changed.snapshot()["login_ok"])
        denied.certification.assert_not_called()
        self.assertEqual(self.api_factory.call_count, 4)
        self.assertEqual(self.mqtt_factory.call_count, 3)
        self.counts(4, 4, 3)
        self.assertTrue(self.pool.snapshot(self.target)["probe_success"])
        for device in (user, region, changed):
            self.assertFalse(device.ready())
            self.assertFalse(device.snapshot()["values"])
        self.pool.stop(timeout=2)
        self.counts(0, 0, 0)
        self.assertNotIn(self.target.password, "".join(logs.output))
        for device in (original, user, region, changed):
            self.assertFalse(device.account.thread.is_alive())
        with self.assertRaises(SessionPoolStopped):
            self.pool.get(self.target)

    def test_device_capacity_and_expiry_while_login_is_pending(self):
        release = self.block_login()
        devices = [self.pool.get(replace(self.target, sn=f"R655TEST{i}")) for i in range(4)]
        self.wait_for(lambda: self.api.login.called)
        with self.assertRaises(SessionPoolFull):
            self.pool.get(replace(self.target, password="FAKE_OTHER"))
        self.counts(4, 1, 0)
        self.api_factory.assert_called_once()
        self.now = 29
        self.assertIs(self.pool.get(devices[0].config), devices[0])
        self.now = 30
        self.assertEqual(self.pool.reap(), 3)
        self.counts(1, 1, 0)
        self.assertFalse(devices[0].account.stop_event.is_set())
        self.now = 59
        self.assertEqual(self.pool.reap(), 1)
        self.counts(0, 0, 0)
        release.set()
        self.pool.stop(timeout=2)
        self.api.certification.assert_not_called()
        self.mqtt_factory.assert_not_called()
        self.assertFalse(devices[0].account.thread.is_alive())

    def test_failed_first_start_or_late_attach_rolls_back_only_that_device(self):
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("start failure")):
            with self.assertRaisesRegex(RuntimeError, "start failure"):
                self.pool.get(self.target)
        self.counts(0, 0, 0)
        original = self.pool.get(self.target)
        self.wait_for(lambda: original.snapshot()["subscribed"])
        second = replace(self.target, sn="R655TEST0002")
        with patch.object(Collector, "start", side_effect=RuntimeError("join failure")):
            with self.assertRaisesRegex(RuntimeError, "join failure"):
                self.pool.get(second)
        self.counts(1, 1, 1)
        self.assertEqual(original.account.members(), (original,))
        retry = self.pool.get(second)
        self.wait_for(lambda: retry.snapshot()["subscribed"])
        self.counts(2, 1, 1)
        self.assertEqual(self.pool.created_total, 2)
        self.api.login.assert_called_once_with()
        self.mqtt_factory.assert_called_once()

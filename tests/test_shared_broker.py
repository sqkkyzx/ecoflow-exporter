"""Loopback TLS, real Paho, two synthetic devices. Only the HTTPS API is mocked."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import os
from pathlib import Path
import select
import shutil
import socket
import ssl
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from ecoflow_exporter.config import Config, ServerConfig
from ecoflow_exporter.metrics import render_metrics
from scripts.generate_tls import generate
from ecoflow_exporter.sessions import SessionPool
from vendor import ef_river3_pb2 as pb


def topic(name):
    raw = name.encode()
    return len(raw).to_bytes(2, "big") + raw


@unittest.skipUnless(shutil.which("openssl"), "requires openssl for local TLS tests")
class SharedBrokerTests(unittest.TestCase):
    def receive(self, expected):
        """Read a single MQTT 3.1.1 packet, checking type and flags."""
        self.assertEqual(self.stream.read(1), bytes([expected]))
        length = 0
        for shift in range(0, 28, 7):
            digit, = self.stream.read(1)
            length |= (digit & 127) << shift
            if digit < 128:
                self.assertLess(length, 1024)
                data = self.stream.read(length)
                self.assertEqual(len(data), length)
                return data
        self.fail("Invalid MQTT remaining length")

    def send(self, kind, data):
        self.assertLess(len(data), 128)  # All synthetic responses use one length byte.
        self.conn.sendall(bytes([kind, len(data)]) + data)

    def subscription(self, cfg, *, remove=False, reject=False, expect_read=True):
        prop = topic(f"/app/device/property/{cfg.sn}")
        get = f"/app/123/{cfg.sn}/thing/property/get"
        reply = topic(get + "_reply")
        if remove:
            packet = self.receive(0xA2)  # UNSUBSCRIBE
            self.assertEqual(packet[2:], prop + reply)
            self.send(0xB0, packet[:2])
            return
        packet = self.receive(0x82)  # SUBSCRIBE
        self.assertEqual(packet[2:], prop + b"\x01" + reply + b"\x01")
        self.send(0x90, packet[:2] + (b"\x01\x80" if reject else b"\x01\x01"))
        if not reject and expect_read:
            # With no reports yet, only a non-retained QoS 1 GET is allowed.
            packet = self.receive(0x32)
            self.assertTrue(packet.startswith(topic(get)))
            data = packet[len(topic(get)):]
            header, = pb.River3HeaderMessage.FromString(data[2:]).header
            for field in ("pdata", "cmd_func", "cmd_id"):
                self.assertFalse(header.HasField(field))
            self.send(0x40, data[:2])  # PUBACK

    def report(self, cfg, soc, flag):
        report = pb.River3DisplayPropertyUpload(cms_batt_soc=soc, plug_in_info_ac_charger_flag=flag)
        packet = pb.River3HeaderMessage()
        packet.header.add(cmd_func=254, cmd_id=21, pdata=report.SerializeToString())
        # Real devices can omit device_sn from the header. Only the topic identifies the target.
        self.send(0x30, topic(f"/app/device/property/{cfg.sn}") + packet.SerializeToString())

    def wait_until(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail("Timed out waiting for MQTT callback")
            time.sleep(0.01)

    def setUp(self):
        work = Path(__file__).resolve().parents[1] / ".agents" / "work"
        work.mkdir(parents=True, exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=work)))
        with redirect_stdout(io.StringIO()):
            generate(root, "IP:127.0.0.1")
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(root / "tls.crt", root / "tls.key")
        self.enterContext(patch.dict(os.environ, SSL_CERT_FILE=str(root / "tls.crt")))
        self.listener = self.enterContext(socket.create_server(("127.0.0.1", 0)))
        self.listener.settimeout(5)
        self.logs = self.enterContext(self.assertLogs("ecoflow_exporter", level="INFO"))
        self.api = Mock()
        self.api.login.return_value = ("FAKE_TOKEN", "123")
        self.api.certification.return_value = (*self.listener.getsockname(), "FAKE_USER", "FAKE_SECRET")

    def accept(self, code=0, secret="FAKE_SECRET"):
        raw, _ = self.listener.accept()
        raw.settimeout(5)
        self.conn = self.enterContext(self.context.wrap_socket(raw, server_side=True))
        self.stream = self.enterContext(self.conn.makefile("rb"))
        packet = self.receive(0x10)
        self.assertTrue(packet.startswith(b"\x00\x04MQTT\x04"))
        self.assertTrue(packet.endswith(topic("FAKE_USER") + topic(secret)))
        self.send(0x20, bytes([0, code]))  # CONNACK

    def test_dynamic_subscriptions_routing_eviction_and_partial_rejection(self):
        now = 0
        pool = SessionPool(ServerConfig(session_ttl_seconds=30), clock=lambda: now, api_factory=lambda cfg: self.api)
        self.addCleanup(pool.stop, timeout=3)
        first = Config("FAKE_ACCOUNT", "FAKE_PASSWORD", "R655TEST0001", "one")
        second = replace(first, sn="R655TEST0002", device_name="two")
        a = pool.get(first)
        self.accept()
        self.subscription(first)
        self.report(first, 75, 1)
        self.wait_until(a.ready)

        b = pool.get(second)
        self.subscription(second)
        self.report(second, 0, 0)
        self.wait_until(b.ready)
        self.assertEqual(b.snapshot()["values"]["cms_batt_soc"]["value"], 0)
        self.assertEqual(a.snapshot()["values"]["cms_batt_soc"]["value"], 75)
        now = 20
        self.assertIs(pool.get(first), a)
        now = 30
        self.assertEqual(pool.reap(), 1)
        self.subscription(second, remove=True)
        self.report(second, 42, 0)  # In flight after removal.
        self.report(first, 76, 1)
        self.wait_until(lambda: a.snapshot()["counters"]["messages"] >= 2)
        self.assertTrue(a.ready())
        self.assertEqual(a.snapshot()["values"]["cms_batt_soc"]["value"], 76)
        self.assertEqual(b.snapshot()["counters"]["messages"], 1)

        new_b = pool.get(second)
        self.assertIsNot(new_b, b)
        self.assertFalse(new_b.ready())
        self.subscription(second, reject=True)
        self.wait_until(lambda: new_b.snapshot()["phase"] == "subscription_rejected")
        self.assertEqual(new_b.snapshot()["rejections"], {"get_reply": 128})
        self.report(second, 10, 0)  # A partially successful SUBACK must not enable telemetry.
        self.report(first, 77, 1)
        self.wait_until(lambda: a.snapshot()["counters"]["messages"] >= 3)
        healthy = pool.snapshot(first)
        self.assertTrue(healthy["probe_success"])
        self.assertEqual(healthy["values"]["cms_batt_soc"]["value"], 77)
        self.assertEqual(healthy["counters"]["messages"], 3)
        self.assertEqual(healthy["counters"]["ac_outages"], 0)
        self.assertFalse(new_b.ready())
        self.assertEqual(new_b.snapshot()["values"], {})
        metrics = pool.metrics()
        self.assertIn(b"ecoflow_exporter_sessions 2\n", metrics)
        self.assertIn(b"ecoflow_exporter_account_sessions 1\n", metrics)
        self.assertIn(b"ecoflow_exporter_mqtt_connections 1\n", metrics)
        output = (metrics + render_metrics(healthy) + render_metrics(pool.snapshot(second))).decode()
        for secret in ("FAKE_", first.sn, second.sn, "/app/"):
            self.assertNotIn(secret, output + "\n".join(self.logs.output))

        now = 60
        self.assertEqual(pool.reap(), 2)
        self.assertTrue(self.stream.read().endswith(b"\xe0\x00"))  # DISCONNECT, then EOF
        self.assertIn(b"ecoflow_exporter_account_sessions 0\n", pool.metrics())
        self.assertIn(b"ecoflow_exporter_mqtt_connections 0\n", pool.metrics())
        pool.stop(timeout=3)
        self.api.login.assert_called_once_with()
        self.api.certification.assert_called_once_with("FAKE_TOKEN", "123")
        self.assertFalse(select.select([self.listener], [], [], 0)[0], "Unexpected second MQTT connection")

    def test_reconnect_refreshes_rejected_credentials_once_then_restores_both_subscriptions(self):
        pool = SessionPool(ServerConfig(), api_factory=lambda cfg: self.api)
        self.addCleanup(pool.stop, timeout=3)
        first = Config("FAKE_ACCOUNT", "FAKE_PASSWORD", "R655TEST0001", "one",
                       reconnect_min_seconds=1, reconnect_max_seconds=1, auth_retry_seconds=1)
        second = replace(first, sn="R655TEST0002", device_name="two")
        a, b = pool.get(first), pool.get(second)
        self.accept()
        for cfg in (first, second):
            self.subscription(cfg, expect_read=False)
            self.report(cfg, 75, 1)
        self.wait_until(lambda: a.ready() and b.ready())
        self.report(first, 75, 0)
        self.wait_until(lambda: a.snapshot()["counters"]["ac_outages"] == 1)
        self.stream.close()
        self.conn.close()
        self.wait_until(lambda: not a.ready() and not b.ready())
        self.assertFalse(a.snapshot()["values"] or b.snapshot()["values"])

        # The first retry should reuse the old credentials. Refuse them and
        # check the password on the next actual MQTT CONNECT, not just API calls.
        self.api.certification.return_value = (*self.listener.getsockname(), "FAKE_USER", "FAKE_RENEWED")
        self.accept(code=5)
        self.accept(secret="FAKE_RENEWED")
        for cfg in (first, second):
            self.subscription(cfg, expect_read=False)
            self.report(cfg, 52, 1)
        self.wait_until(lambda: a.ready() and b.ready())
        self.api.login.assert_called_once_with()
        self.assertEqual(self.api.certification.call_count, 2)
        for device in (a, b):
            snap = device.snapshot()
            self.assertEqual(snap["rejections"], {"connect": 135})
            self.assertEqual(snap["reconnects_by_reason"], {"disconnected": 1, "connect_rejected": 1})
            self.assertEqual(snap["counters"]["reconnects"], 2)
            self.assertEqual(snap["counters"]["ac_restores"], 0)
            self.assertEqual(snap["values"]["cms_batt_soc"]["value"], 52)
        self.assertEqual(a.snapshot()["counters"]["ac_outages"], 1)
        self.assertEqual(b.snapshot()["counters"]["ac_outages"], 0)
        pool.stop(timeout=3)
        self.assertNotIn("FAKE_", "\n".join(self.logs.output))

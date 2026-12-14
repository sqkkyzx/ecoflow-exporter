"""Offline regression tests for capacity, cleanup and concurrent shutdown."""
import base64
import http.client
import threading
import unittest
from unittest.mock import Mock, patch

from exporter import (
    Collector, Config, ServerConfig, SessionPool, SessionPoolFull, SessionPoolStopped, http_server,
)


def target(number):
    return Config("13800000000", "TEST_PASSWORD", f"R655TEST{number}")


class IdleCollector:
    def __init__(self, config):
        self.config = config
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.stop_event.wait, daemon=True)

    def start(self):
        self.thread.start()

    def request_stop(self):
        self.stop_event.set()
        return self.thread


class PoolTests(unittest.TestCase):
    def make_pool(self, factory=IdleCollector):
        self.now = 0
        pool = SessionPool(ServerConfig(max_sessions=2, session_ttl_seconds=60),
                           collector_factory=factory, clock=lambda: self.now)
        self.addCleanup(pool.stop, timeout=2)
        return pool

    def test_overflow_protects_active_sessions_and_reuses_expired_slot(self):
        pool = self.make_pool()
        first, second = pool.get(target(1)), pool.get(target(2))
        for self.now in range(0, 75, 15):
            self.assertIs(pool.get(target(1)), first)
            self.assertIs(pool.get(target(2)), second)
            with self.assertRaises(SessionPoolFull):
                pool.get(target(3))
        self.assertEqual((pool.created_total, pool.evicted_total, pool.rejected_total), (2, 0, 5))
        self.now = 100
        self.assertIs(pool.get(target(2)), second)
        self.now = 120  # Target 1 reaches TTL exactly, before the janitor runs.
        third = pool.get(target(3))
        self.assertTrue(first.stop_event.is_set())
        self.assertFalse(second.stop_event.is_set())
        self.assertIs(pool.get(target(3)), third)
        self.assertEqual((pool.created_total, pool.evicted_total), (3, 1))

    def test_http_capacity_and_shutdown_return_distinct_errors_without_credentials(self):
        pool = self.make_pool()
        pool.get(target(1))
        pool.get(target(2))
        server = http_server(pool, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def fetch(path, headers=None):
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                client.request("GET", path, headers=headers or {})
                response = client.getresponse()
                return response.status, response.read()
            finally:
                client.close()

        config = target(3)
        credentials = f"{config.account}:{config.password}".encode()
        path = f"/probe?sn={config.sn}"
        headers = {"Authorization": "Basic " + base64.b64encode(credentials).decode("ascii")}
        self.assertEqual(fetch(path, headers), (503, b"session pool full\n"))
        self.assertIn(b"ecoflow_exporter_sessions_rejected_total 1\n", fetch("/metrics")[1])
        pool.stop()
        self.assertEqual(fetch(path, headers), (503, b"exporter stopping\n"))
        self.assertEqual(pool.rejected_total, 1)
        self.assertFalse(pool.sessions)

    def test_start_failure_cleans_retired_and_partially_started_workers_and_allows_retry(self):
        pool = self.make_pool()
        expired = pool.get(target(1))
        self.now = 60
        failed = IdleCollector(target(1))

        def start_then_fail():
            failed.thread.start()
            raise RuntimeError("start failure")

        with patch.object(pool, "collector_factory", return_value=failed), patch.object(failed, "start", start_then_fail):
            with self.assertRaisesRegex(RuntimeError, "start failure"):
                pool.get(target(1))
        self.assertFalse(pool.sessions)
        self.assertEqual(pool.created_total, 1)
        self.assertTrue(expired.stop_event.is_set())
        self.assertTrue(failed.stop_event.is_set())
        active = pool.get(target(1))
        self.assertTrue(active.thread.is_alive())
        pool.stop(timeout=2)
        for collector in (expired, failed, active):
            self.assertFalse(collector.thread.is_alive())

    def test_stop_during_startup_cannot_publish_or_reuse_new_session(self):
        entered = threading.Event()
        collector = IdleCollector(target(1))
        pool = self.make_pool(lambda config: collector)
        pool.start()

        def delayed_start():
            collector.thread.start()
            entered.set()
            pool.stop_event.wait(2)

        with patch.object(collector, "start", delayed_start):
            errors = []

            def scrape():
                try:
                    pool.get(target(1))
                except SessionPoolStopped as exc:
                    errors.append(exc)

            request = threading.Thread(target=scrape, daemon=True)
            request.start()
            self.assertTrue(entered.wait(2))
            pool.stop(timeout=2)
            request.join(timeout=2)
        self.assertEqual(len(errors), 1)
        with self.assertRaises(SessionPoolStopped):
            pool.get(target(1))
        self.assertFalse(pool.sessions)
        self.assertFalse(any(t.is_alive() for t in (collector.thread, pool.janitor, request)))

    def test_shutdown_signals_everyone_before_joining_with_one_deadline(self):
        workers, waits = [], []

        def factory(config):
            worker = Mock()
            workers.append(worker)
            worker.is_alive.return_value = False
            worker.request_stop.return_value = worker

            def join(timeout):
                self.assertTrue(all(item.request_stop.called for item in workers))
                waits.append(timeout)

            worker.join.side_effect = join
            return worker

        pool = self.make_pool(factory)
        pool.get(target(1))
        pool.get(target(2))
        with patch("ecoflow_exporter.sessions.time.monotonic", side_effect=[100, 100, 104]):
            pool.stop(timeout=5)
        self.assertEqual(waits, [5, 1])

    def test_stop_during_login_skips_certification(self):
        api = Mock()
        collector = Collector(target(1), api=api)

        def login():
            collector.request_stop()
            return "TEST_TOKEN", "1"

        api.login.side_effect = login
        collector.account.run()
        api.certification.assert_not_called()

    def test_stop_during_connect_closes_socket_without_starting_mqtt_loop(self):
        client = Mock()
        collector = Collector(target(1), api=object(), mqtt_factory=Mock(return_value=client))
        client.connect.side_effect = lambda *args, **kwargs: collector.request_stop()
        collector.account._session("1", ("mqtt.example.invalid", 8883, "USER", "PASSWORD"))
        client.disconnect.assert_called_once()
        client.loop.assert_not_called()
        client.publish.assert_not_called()

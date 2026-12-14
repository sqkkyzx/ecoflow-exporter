"""Reproduce AC changes between scrapes without an EcoFlow account or broker."""
from dataclasses import replace
import json
import unittest

from prometheus_client.parser import text_string_to_metric_families

from exporter import Collector, Config, ServerConfig, SessionPool
from ecoflow_exporter.metrics import render_metrics
from vendor import ef_river3_pb2 as pb


def reading(flag):
    report = pb.River3DisplayPropertyUpload(plug_in_info_ac_charger_flag=flag)
    envelope = pb.River3HeaderMessage()
    envelope.header.add(cmd_func=254, cmd_id=21, pdata=report.SerializeToString())
    return envelope.SerializeToString()


def ac_samples(snapshot):
    return {sample.name.removeprefix("ecoflow_ac_"): sample.value
            for family in text_string_to_metric_families(render_metrics(snapshot).decode())
            for sample in family.samples if sample.name.startswith("ecoflow_ac_")}


class OfflineCollector(Collector):
    def start(self):
        self.connected = self.subscribed = True


class ACEventTests(unittest.TestCase):
    def setUp(self):
        self.wall = 1000.0
        self.tick = 0.0
        self.config = Config("synthetic", "unused", "R655TEST1234")
        self.pool = SessionPool(ServerConfig(session_ttl_seconds=300), clock=lambda: self.tick,
                                collector_factory=lambda cfg: OfflineCollector(
                                    cfg, api=object(), clock=lambda: self.wall, monotonic=lambda: self.tick))
        self.addCleanup(self.pool.stop)
        self.collector = self.pool.get(self.config)

    def advance(self, seconds):
        self.wall += seconds
        self.tick += seconds

    def observe(self, flag, after=0, **options):
        self.advance(after)
        self.collector.receive(reading(flag), **options)

    def scrape(self):
        return ac_samples(self.pool.snapshot(self.config))

    def test_seven_seconds_between_two_fifteen_second_scrapes(self):
        self.observe(1)
        self.collector.receive(b'{"params":{"cms_batt_soc":51}}')
        first = self.pool.snapshot(self.config)
        self.observe(0, 3)
        self.observe(0, 4)
        self.observe(1, 3)
        self.observe(1, 5)
        self.assertEqual(ac_samples(first), {"connected": 1, "outages_total": 0, "restores_total": 0})
        second = self.pool.snapshot(self.config)
        self.assertTrue(second["probe_success"])
        self.assertEqual(ac_samples(second), {
            "connected": 1, "outages_total": 1, "restores_total": 1,
            "last_outage_timestamp_seconds": 1003, "last_restore_timestamp_seconds": 1010,
            "last_outage_duration_seconds": 7,
        })
        self.assertEqual(self.scrape(), ac_samples(second))
        self.assertIn(b"# TYPE ecoflow_ac_outages_total counter", render_metrics(second))
        self.assertIn(b"# TYPE ecoflow_ac_last_outage_duration_seconds gauge", render_metrics(second))

    def test_first_zero_can_be_restored_but_has_no_known_start(self):
        self.observe(0)
        self.observe(0, 2)
        self.assertEqual(self.scrape(), {"connected": 0, "outages_total": 0, "restores_total": 0})
        self.observe(1, 3)
        self.assertEqual(self.scrape(), {"connected": 1, "outages_total": 0, "restores_total": 1,
                                         "last_restore_timestamp_seconds": 1005})

    def test_replies_cached_and_unrelated_updates_never_refresh_the_baseline(self):
        self.observe(1)
        self.observe(0, 31, retained=True)
        self.observe(0, 29, reply=True)
        self.collector.receive(json.dumps({"operateType": "latestQuotas", "data": {
            "quotaMap": {"plugInInfoAcChargerFlag": 0}}}).encode())
        self.advance(60)
        self.collector.receive(b'{"params":{"powGetAcIn":0,"plugInInfoAcInFlag":0,"cmsBattSoc":88}}')
        self.observe(1, retained=True)
        self.observe(0, 0.01)
        self.assertEqual(self.scrape()["outages_total"], 0)
        self.assertEqual(self.scrape()["restores_total"], 0)

    def test_gap_during_interruption_never_invents_a_duration_or_restore(self):
        self.observe(1)
        self.observe(0, 1)
        self.advance(120.01)
        self.assertEqual(self.scrape(), {"outages_total": 1, "restores_total": 0,
                                         "last_outage_timestamp_seconds": 1001})
        self.observe(0)
        self.observe(1, 1)
        sample = self.scrape()
        self.assertEqual((sample["outages_total"], sample["restores_total"]), (1, 1))
        self.assertNotIn("last_outage_duration_seconds", sample)
        self.observe(0, 121)
        self.assertEqual(self.scrape()["outages_total"], 1)

    def test_same_state_extends_continuity_at_exact_staleness_limit(self):
        self.observe(1)
        self.observe(0, 120)
        self.assertEqual(self.scrape()["outages_total"], 1)
        self.observe(0, 120)
        self.assertNotIn("last_outage_duration_seconds", self.scrape())
        self.observe(1, 120)
        self.assertEqual(self.scrape()["last_outage_duration_seconds"], 240)
        self.observe(0, 0.25)
        self.assertNotIn("last_outage_duration_seconds", self.scrape())
        self.observe(1, 0.5)
        self.assertEqual(self.scrape()["last_outage_duration_seconds"], 0.5)
        self.assertEqual(self.scrape()["outages_total"], 2)
        self.assertEqual(self.scrape()["restores_total"], 2)

    def test_reconnect_preserves_history_without_bridging_the_gap(self):
        self.observe(1)
        self.observe(0, 1)
        self.observe(1, 2)
        self.collector._reset_connection()
        self.assertNotIn("connected", self.scrape())
        self.assertEqual(self.scrape()["last_outage_duration_seconds"], 2)
        self.observe(0, 1)
        self.collector.connected = True
        self.observe(1, 1)
        self.collector.subscribed = True
        self.observe(0, 1)
        self.assertEqual(self.scrape()["outages_total"], 1)
        self.observe(1, 1)
        self.assertEqual(self.scrape()["restores_total"], 2)
        self.assertNotIn("last_outage_duration_seconds", self.scrape())
        self.observe(0, 1)
        self.collector._reset_connection()
        self.collector.connected = self.collector.subscribed = True
        self.observe(1, 2)
        self.assertEqual(self.scrape()["restores_total"], 2)
        self.assertNotIn("last_outage_duration_seconds", self.scrape())

    def test_invalid_flag_and_clock_discontinuities_cannot_generate_edges(self):
        self.observe(1)
        self.observe(2, 1)
        self.observe(0, 1)
        self.wall -= 5
        self.observe(1)
        self.tick += 121
        self.observe(0)
        self.tick -= 1
        self.observe(1)
        self.assertEqual(self.scrape(), {"outages_total": 0, "restores_total": 0, "connected": 1})
        self.observe(0, 1)
        self.wall += 15
        self.observe(1, 3)
        self.assertEqual(self.scrape()["last_outage_duration_seconds"], 3)

    def test_counts_belong_to_session_not_alias_and_reset_on_eviction(self):
        self.observe(1)
        self.observe(0, 1)
        alias = self.pool.snapshot(replace(self.config, device_name="other-name"))
        self.assertEqual(ac_samples(alias)["outages_total"], 1)
        for other in (replace(self.config, sn="R654TEST5678"), replace(self.config, password="other")):
            self.assertEqual(ac_samples(self.pool.snapshot(other)), {"outages_total": 0, "restores_total": 0})
        self.advance(300)
        self.assertEqual(self.pool.reap(), 3)
        self.assertEqual(self.scrape(), {"outages_total": 0, "restores_total": 0})

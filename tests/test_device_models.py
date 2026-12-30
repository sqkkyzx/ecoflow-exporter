"""Model selection with synthetic live, cached and conflicting reports."""
import base64
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import Config, ServerConfig
from ecoflow_exporter.metrics import collection_state, render_metrics
from ecoflow_exporter.protocol import DeviceDecoder
from ecoflow_exporter.recovery import missing_or_stale
from ecoflow_exporter.sessions import SessionPool
from vendor import ef_river3_pb2 as pb


def report(product_id=None, *, soc=0, ac=0, sn="", encrypted=False):
    body = pb.River3DisplayPropertyUpload(cms_batt_soc=soc, plug_in_info_ac_charger_flag=ac)
    header = pb.River3Header(cmd_func=254, cmd_id=21, pdata=body.SerializeToString(),
                             device_sn=sn, module_sn="PRIVATE_MODULE")
    if product_id is not None:
        header.product_id = product_id
    if encrypted:
        header.enc_type, header.seq = 1, 301
        header.pdata = bytes(v ^ (header.seq & 255) for v in header.pdata)
    return header


def packet(*headers):
    return pb.River3HeaderMessage(header=headers).SerializeToString()


class DeviceModelTests(unittest.TestCase):
    def test_prefix_and_protocol_are_independent_of_the_alias(self):
        for prefix, model, series, enabled in (
            ("r655", "RIVER 3 UPS", "RIVER 3", True),
            ("R654", "RIVER 3", "RIVER 3", True),
            ("r651", "RIVER 3", "RIVER 3", True),
            ("R631", "RIVER 3 Plus", "RIVER 3", False),
            ("R331", "DELTA 2", "DELTA 2", False),
            ("R62", "RIVER 2 Pro", "RIVER 2", False),
            ("R659", "unknown", "unknown", False),
        ):
            with self.subTest(prefix=prefix):
                c = Collector(Config("test", "unused", prefix + "TEST1234", "ups"), api=object())
                snap = c.snapshot()
                source = "unknown" if model == "unknown" else "sn_prefix"
                self.assertEqual(snap["device_info"], dict(model=model, series=series, identification=source))
                self.assertEqual(collection_state(snap), "starting")
                self.assertEqual(snap["can_read"], enabled)
                c.connected = c.subscribed = True
                c.receive(packet(report()))
                c.receive(b'{"params":{"cmsBattSoc":12,"plugInInfoAcChargerFlag":1}}')
                self.assertEqual(c.ready(), enabled)
                if not enabled:
                    self.assertEqual(collection_state(c.snapshot()), "unsupported_model")
                    self.assertIsNone(missing_or_stale(c.recovery_snapshot()))
                    self.assertEqual(c.values, {})
                    self.assertIsNone(c.last_live_timestamp)
                    self.assertIsNone(c.last_success_timestamp)

    def test_live_confirmed_variant_preserves_real_zeros_without_exporting_ids(self):
        c = Collector(Config("test", "unused", "R655TEST1234"), api=object(), clock=lambda: 1000)
        c.connected = c.subscribed = True
        raw = packet(report(17665, encrypted=True, sn="r655test1234"))
        c.receive(base64.b64encode(raw))
        snap = c.snapshot()
        self.assertEqual(snap["device_info"], dict(model="RIVER 3 UPS", series="RIVER 3",
                                                   identification="sn_and_product_id"))
        self.assertTrue(c.ready())
        body = render_metrics(snap).decode()
        for name in ("ac_connected", "battery_soc_percent"):
            self.assertIn(f'ecoflow_{name}{{device="river3"}} 0.0\n', body)
        for secret in ("R655TEST1234", "PRIVATE_MODULE", "17665", "device_sn", "module_sn"):
            self.assertNotIn(secret.lower(), body.lower())

    def test_r651_requires_a_live_native_ac_flag_even_with_input_power(self):
        now = 1000
        c = Collector(Config("test", "unused", "R651TEST1234"), api=object(), clock=lambda: now)
        c.connected = c.subscribed = True
        display = pb.River3DisplayPropertyUpload(pow_get_ac_in=120, pow_get_ac_out=-110)
        display.display_statistics_sum.list_info.add(statistics_object=2, statistics_content=45)
        header = pb.River3Header(cmd_func=254, cmd_id=21, product_id=17665, device_sn=c.config.sn,
                                 pdata=display.SerializeToString())
        cms = pb.River3CMSHeartBeatReport()
        cms.msg32_2_1.cms_batt_soc = 72.5
        heartbeat = pb.River3Header(cmd_func=32, cmd_id=2, pdata=cms.SerializeToString())
        c.receive(packet(header))
        c.receive(packet(heartbeat))
        self.assertEqual(c.snapshot()["device_info"], dict(model="RIVER 3", series="RIVER 3",
                                                          identification="sn_and_product_id"))
        self.assertEqual(collection_state(c.snapshot()), "incomplete_data")
        self.assertEqual(missing_or_stale(c.recovery_snapshot()), "no_data")
        c.receive(packet(report(17665, ac=1)), reply=True)
        self.assertNotIn("plug_in_info_ac_charger_flag", c.values)
        now += 100
        flag = pb.River3DisplayPropertyUpload(plug_in_info_ac_charger_flag=0)
        c.receive(packet(pb.River3Header(cmd_func=254, cmd_id=21, pdata=flag.SerializeToString())))
        self.assertTrue(c.ready())
        self.assertIsNone(missing_or_stale(c.recovery_snapshot()))
        body = render_metrics(c.snapshot()).decode()
        for name, value in (("battery_soc_percent", 72.5), ("ac_connected", 0.0),
                            ("ac_input_power_watts", 120.0), ("ac_output_power_watts", 110.0),
                            ("ac_output_energy_wh", 45.0)):
            self.assertIn(f'ecoflow_{name}{{device="river3"}} {value}\n', body)
        now += 121
        c.receive(packet(heartbeat, header))
        self.assertEqual(collection_state(c.snapshot()), "stale_data")
        self.assertNotIn(b"ecoflow_ac_connected{", render_metrics(c.snapshot()))
        self.assertEqual(missing_or_stale(c.recovery_snapshot()), "stale_data")

    def test_runtime_header_alone_is_not_a_live_measurement(self):
        c = Collector(Config("test", "unused", "R654TEST1234"), api=object())
        c.connected = c.subscribed = True
        header = pb.River3Header(cmd_func=254, cmd_id=22, product_id=17665,
                                 pdata=pb.River3RuntimePropertyUpload(ac_phase_type=0).SerializeToString())
        c.receive(packet(header))
        self.assertEqual(c.snapshot()["device_info"]["identification"], "sn_and_product_id")
        self.assertIsNone(c.last_live_timestamp)
        self.assertIsNone(c.last_success_timestamp)
        self.assertEqual(missing_or_stale(c.recovery_snapshot()), "no_data")

    def test_unknown_prefix_can_infer_family_but_never_enable_an_unverified_codec(self):
        for product_id, model in ((17665, "RIVER 3"), (17409, "RIVER 3 Plus")):
            decoder = DeviceDecoder("ZZZZTEST1234")
            for hint in (product_id, None, 0, 999999, product_id):
                self.assertEqual(decoder.decode(packet(report(hint)))[0], {})
                self.assertEqual(decoder.identity.labels(), dict(model=model, series="RIVER 3",
                                                                identification="product_id"))
                self.assertFalse(decoder.can_read)
            decoder.decode(packet(report(17409 if product_id == 17665 else 17665)))
            self.assertEqual(decoder.identity.identification, "conflict")

    def test_ignore_cached_unmapped_invalid_and_battery_pack_hints(self):
        decoder = DeviceDecoder("R655TEST1234")
        for source in ("reply", "retained"):
            for product_id in (17409, 17665):
                decoder.decode(packet(report(product_id)), **{source: True})
        decoder.decode(b'{"operateType":"latestQuotas","product_id":17409,"data":{}}')
        decoder.decode(b'{"params":{"model":"PRIVATE","productId":17665}}')
        for hint in (None, 0, -1, 999999):
            decoder.decode(packet(report(hint)))
        malformed, unsupported = report(17409), report(17409)
        malformed.pdata, unsupported.enc_type = b"\xff", 2
        bms = pb.River3BMSHeartBeatReport(product_type=17409, product_detail=17665, bms_sn="PRIVATE")
        battery = pb.River3Header(cmd_func=3, cmd_id=1, product_id=17409, pdata=bms.SerializeToString())
        self.assertEqual(decoder.decode(packet(malformed, unsupported, battery))[0], {})
        self.assertEqual(decoder.identity.identification, "sn_prefix")
        self.assertTrue(decoder.can_read)

    def test_foreign_headers_neither_change_values_nor_trigger_a_conflict(self):
        decoder = DeviceDecoder("R655TEST1234")
        fields, headers, _ = decoder.decode(packet(
            report(17409, sn="R631TEST5678"), report(soc=25, ac=1),
            report(17665, soc=99, sn="R655TEST5678")))
        self.assertEqual(fields, {"cms_batt_soc": 25, "plug_in_info_ac_charger_flag": 1})
        self.assertEqual(headers, [{"cmd_func": 254, "cmd_id": 21}])
        self.assertEqual(decoder.identity.identification, "sn_prefix")

    def test_every_header_checked_before_accepting_any_value(self):
        for ids in ((17665, 17409), (17409, 17665)):
            decoder = DeviceDecoder("R655TEST1234")
            values, _, _ = decoder.decode(packet(*(report(i) for i in ids)))
            self.assertFalse(values)
            self.assertFalse(decoder.can_read)
            self.assertEqual(decoder.identity.identification, "conflict")

    def test_conflict_clears_live_state_and_is_scoped_to_a_device_lease(self):
        now = 1000
        def factory(config):
            c = Collector(config, api=object(), clock=lambda: now)
            c.start = Mock()
            c.connected = c.subscribed = True
            return c

        pool = SessionPool(ServerConfig(session_ttl_seconds=60), collector_factory=factory, clock=lambda: now)
        self.addCleanup(pool.stop)
        cfg = Config("test", "unused", "R655TEST1234")
        c = pool.get(cfg)
        c.receive(packet(report(17665, ac=1)))
        now += 1
        c.receive(packet(report(ac=0)))
        now += 1
        c.receive(packet(report(17409, ac=1)))
        alias = pool.snapshot(replace(cfg, device_name="alias"))
        self.assertEqual(alias["device"], "alias")
        self.assertEqual(alias["device_info"], dict(model="unknown", series="unknown", identification="conflict"))
        self.assertEqual(collection_state(alias), "model_conflict")
        self.assertFalse(alias["probe_success"])
        self.assertEqual(alias["values"], {})
        self.assertEqual(alias["last_success_timestamp"], 1001)
        self.assertEqual((c.ac_events.outages, c.ac_events.restores), (1, 0))
        self.assertIsNone(missing_or_stale(c.recovery_snapshot()))
        self.assertNotIn(b"ecoflow_ac_connected{", render_metrics(alias))
        c._reset_connection()
        self.assertEqual(collection_state(c.snapshot()), "disconnected")
        c.connected = c.subscribed = True
        c.receive(packet(report(17665)))
        self.assertEqual(collection_state(c.snapshot()), "model_conflict")
        other = pool.get(replace(cfg, sn="R655TEST5678"))
        other.receive(packet(report()))
        self.assertTrue(other.ready())
        now += 60
        pool.reap()
        self.assertEqual(pool.snapshot(cfg)["device_info"]["identification"], "sn_prefix")

    def test_real_subscription_callbacks_skip_reads_for_unsupported_or_conflicting_devices(self):
        for prefix in ("R631", "ZZZZ", "R655"):
            with self.subTest(prefix=prefix):
                client = Mock()
                c = Collector(Config("test", "unused", prefix + "TEST1234"), api=object(),
                              mqtt_factory=Mock(return_value=client))
                def loop(timeout):
                    if client.loop.call_count > 1:
                        return 1
                    ok = SimpleNamespace(is_failure=False)
                    client.on_connect(client, None, None, ok, None)
                    client.on_subscribe(client, None, 1, [ok, ok], None)
                    if prefix == "R655":
                        c.receive(packet(report(17409)))
                    return 0
                client.subscribe.return_value = (0, 1)
                client.loop.side_effect = loop
                c.account._session("1", ("broker.example.invalid", 8883, "test", "unused"))
                self.assertEqual(client.loop.call_count, 2)
                client.subscribe.assert_called_once()
                client.publish.assert_not_called()
                self.assertEqual(c.counters["reads_no_data"], 0)


if __name__ == "__main__":
    unittest.main()

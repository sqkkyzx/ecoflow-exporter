"""Offline RIVER 3 protocol regressions, from wire data through metrics."""
import unittest

from prometheus_client.parser import text_string_to_metric_families

from exporter import Collector, Config
from ecoflow_exporter.metrics import render_metrics
from ecoflow_exporter.protocol import decode_message
from ecoflow_exporter.recovery import missing_or_stale
from vendor import ef_river3_pb2 as pb


def packet(*messages):
    envelope = pb.River3HeaderMessage()
    for func, command, message in messages:
        envelope.header.add(cmd_func=func, cmd_id=command, pdata=message.SerializeToString())
    return envelope.SerializeToString()


class DisplayEnergyTests(unittest.TestCase):
    @staticmethod
    def display(*records, **fields):
        report = pb.River3DisplayPropertyUpload(**fields)
        report.display_statistics_sum.SetInParent()
        for kind, content in records:
            item = report.display_statistics_sum.list_info.add()
            if kind is not None:
                item.statistics_object = kind
            if content is not None:
                item.statistics_content = content
        return 254, 21, report

    def test_only_explicit_output_records_are_read_even_among_empty_slots(self):
        # AC in (6) and PV in (7) can have type identifiers but no content.
        for reading in (0, 42, 2**32 - 1):
            display = self.display((None, None), (6, None), (2, reading), (2, None),
                                   (7, 99), (6, 72), (None, 50), pow_get_ac_out=-80)
            values, _, _ = decode_message(packet(display, self.display((2, None))))
            self.assertEqual(values, {"ac_output_energy_wh": reading, "pow_get_ac_out": -80})

    def test_missing_content_other_messages_and_unverified_keys_are_ignored(self):
        empty = self.display()
        unrelated = self.display((2, None), (6, 30), (7, 40), (None, 5), (3, 80))
        wrong_header = (254, 22, self.display((2, 8))[2])
        bms = (32, 50, pb.River3BMSHeartBeatReport(accu_chg_energy=11, accu_dsg_energy=12))
        self.assertEqual(decode_message(packet(empty, unrelated, wrong_header, bms))[0], {})
        self.assertEqual(decode_message(b'{"params":{"acOutputEnergyWh":123,"statisticsContent":456}}')[0], {})

    def test_duplicate_records_keep_the_last_explicit_reading_even_if_lower(self):
        update = packet(self.display((2, 54)), self.display((2, 16), (2, 0), (2, None)))
        self.assertEqual(decode_message(update)[0], {"ac_output_energy_wh": 0})

    def test_passive_reading_expires_independently_and_does_not_change_readiness(self):
        now = 1000
        c = Collector(Config("test", "unused", "R655TEST1234"), api=object(), clock=lambda: now)
        c.connected = c.subscribed = True
        c.receive(packet(self.display((2, 45))))
        self.assertFalse(c.ready())
        self.assertIsNone(c.snapshot()["last_success_timestamp"])
        now += 80
        c.receive(packet(self.display((2, None), (6, 72), pow_get_ac_out=-50,
                                      cms_batt_soc=80, plug_in_info_ac_charger_flag=1)))
        c.receive(packet(self.display((2, 999))), retained=True)
        c.receive(packet(self.display((2, 999))), reply=True)
        c.receive(b'{"operateType":"latestQuotas","data":{"quotaMap":{"acOutputEnergyWh":999}}}')
        self.assertEqual(c.snapshot()["values"]["ac_output_energy_wh"], {"value": 45, "timestamp": 1000})
        now = 1120
        self.assertIn(b'ecoflow_ac_output_energy_wh{device="river3"} 45.0', render_metrics(c.snapshot()))
        now += 0.1
        self.assertNotIn(b"ecoflow_ac_output_energy_wh{", render_metrics(c.snapshot()))
        self.assertTrue(c.ready())
        self.assertIsNone(missing_or_stale(c.recovery_snapshot()))
        c.receive(packet(self.display((2, 0))))
        self.assertIn(b'ecoflow_ac_output_energy_wh{device="river3"} 0.0', render_metrics(c.snapshot()))
        self.assertEqual(c.snapshot()["last_success_timestamp"], 1080)
        c._reset_connection()
        c.connected = c.subscribed = True
        self.assertNotIn("ac_output_energy_wh", c.snapshot()["values"])


class CMSHeartbeatTests(unittest.TestCase):
    def test_invalid_duplicate_cannot_replace_valid_soc_or_flag_in_one_packet(self):
        display = (254, 21, pb.River3DisplayPropertyUpload(cms_batt_soc=0, plug_in_info_ac_charger_flag=0))
        invalid_flag = (254, 21, pb.River3DisplayPropertyUpload(plug_in_info_ac_charger_flag=2))
        cms = pb.River3CMSHeartBeatReport()
        cms.msg32_2_1.cms_batt_soc = 200
        heartbeat = (32, 2, cms)
        for order in [(display, heartbeat, invalid_flag), (invalid_flag, heartbeat, display)]:
            values, _, _ = decode_message(packet(*order))
            self.assertEqual(values, {"cms_batt_soc": 0, "plug_in_info_ac_charger_flag": 0})
        cms.msg32_2_1.cms_batt_soc = 12.5
        self.assertEqual(decode_message(packet(display, heartbeat))[0]["cms_batt_soc"], 12.5)

    def test_low_and_zero_soc_replace_previous_display_reading(self):
        now = 1000
        collector = Collector(Config("test", "unused", "R655TEST1234"), api=object(), clock=lambda: now)
        collector.connected = collector.subscribed = True
        display = pb.River3DisplayPropertyUpload(cms_batt_soc=50, plug_in_info_ac_charger_flag=1)
        collector.receive(packet((254, 21, display)))
        for soc in (12.5, 0):
            now += 10
            heartbeat = pb.River3CMSHeartBeatReport()
            heartbeat.msg32_2_1.cms_batt_soc = soc
            collector.receive(packet((32, 2, heartbeat)))
            body = render_metrics(collector.snapshot()).decode()
            samples = [sample.value for family in text_string_to_metric_families(body)
                       for sample in family.samples if sample.name == "ecoflow_battery_soc_percent"]
            self.assertEqual(samples, [soc])
            self.assertTrue(collector.ready())

    def test_missing_cms_soc_cannot_refresh_previous_value(self):
        now = 1000
        collector = Collector(Config("test", "unused", "R655TEST1234"), api=object(), clock=lambda: now)
        collector.connected = collector.subscribed = True
        heartbeat = pb.River3CMSHeartBeatReport()
        heartbeat.msg32_2_1.cms_batt_soc = 12.5
        collector.receive(packet((32, 2, heartbeat)))
        now += 121
        no_status = pb.River3CMSHeartBeatReport()
        no_status.msg32_2_2.SetInParent()
        no_soc = pb.River3CMSHeartBeatReport()
        no_soc.msg32_2_1.cms_dsg_rem_time = 0
        display = pb.River3DisplayPropertyUpload(plug_in_info_ac_charger_flag=0)
        update = packet((32, 2, no_status), (32, 2, no_soc), (254, 21, display))
        values, _, _ = decode_message(update)
        self.assertEqual(values, {"cms_dsg_rem_time": 0, "plug_in_info_ac_charger_flag": 0})
        collector.receive(update)
        self.assertEqual(collector.snapshot()["values"]["cms_batt_soc"], {"value": 12.5, "timestamp": 1000})
        self.assertFalse(collector.ready())


if __name__ == "__main__":
    unittest.main()

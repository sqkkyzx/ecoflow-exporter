"""Offline RIVER 3 CMS heartbeat regressions, from wire data through metrics."""
import unittest

from prometheus_client.parser import text_string_to_metric_families

from exporter import Collector, Config
from metrics import render_metrics
from protocol import decode_message
from vendor import ef_river3_pb2 as pb


def packet(*messages):
    envelope = pb.River3HeaderMessage()
    for func, command, message in messages:
        envelope.header.add(cmd_func=func, cmd_id=command, pdata=message.SerializeToString())
    return envelope.SerializeToString()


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

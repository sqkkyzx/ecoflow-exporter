"""Offline checks from synthetic RIVER 3 reports to Prometheus samples."""
import unittest

from prometheus_client.parser import text_string_to_metric_families

from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import Config
from ecoflow_exporter.measurements import EXTRA_READINGS
from ecoflow_exporter.metrics import DEVICE_METRICS, render_metrics
from ecoflow_exporter.protocol import FIELDS
from ecoflow_exporter.recovery import missing_or_stale
from vendor import ef_river3_pb2 as pb


def header(func, command, message, sn=""):
    return pb.River3Header(cmd_func=func, cmd_id=command, device_sn=sn,
                           module_sn="PRIVATE_MODULE", pdata=message.SerializeToString())


def bms(**fields):
    return header(32, 50, pb.River3BMSHeartBeatReport(**fields))


def display(**fields):
    return header(254, 21, pb.River3DisplayPropertyUpload(**fields))


class ExtraReadingTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.device = Collector(Config("test", "unused", "R651TEST1234"), api=object(), clock=lambda: self.now)
        self.device.connected = self.device.subscribed = True

    def receive(self, *headers, **source):
        self.device.receive(pb.River3HeaderMessage(header=headers).SerializeToString(), **source)

    def readings(self):
        body = render_metrics(self.device.snapshot()).decode()
        self.assertNotIn("PRIVATE_", body)
        self.assertNotIn(self.device.config.sn, body)
        self.assertNotIn("R655TEST5678", body)
        return {(s.name.removeprefix("ecoflow_"), s.labels.get("metric")): s.value
                for family in text_string_to_metric_families(body) for s in family.samples
                if s.name.startswith("ecoflow_") and s.labels.get("device") == self.device.config.device_name}

    def test_optional_keys_are_unique_and_cannot_be_supplied_by_json(self):
        names = [spec.name for spec in DEVICE_METRICS]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(FIELDS.isdisjoint(spec.name for spec in EXTRA_READINGS))

    def test_battery_and_display_units(self):
        battery = pb.River3BMSHeartBeatReport(
            vol=26320, amp=-1250, temp=-2, cycles=123, soh=97, full_cap=9700, design_cap=10000,
            remain_cap=4850, min_cell_vol=3280, max_cell_vol=3300, max_vol_diff=20,
            min_cell_temp=-4, max_cell_temp=0, input_watts=0, output_watts=33, cell_series_num=8,
            real_soh=96.5, cycle_soh=98.5, accu_chg_cap=28050, accu_dsg_cap=27120,
            balance_state=2, bms_fault=3, bms_alarm_state1=4, bms_alarm_state2=8,
            bms_protect_state1=16, bms_protect_state2=32,
            hw_ver="PRIVATE_TEXT", bms_sn="PRIVATE_BMS", pack_sn="PRIVATE_PACK")
        self.receive(header(32, 50, battery, self.device.config.sn),
                     display(ac_out_freq=50, pow_get_qcusb1=-3.5, ups_alram=0, cms_min_dsg_soc=10,
                             cms_max_chg_soc=90, bms_chg_dsg_state=1, plug_in_info_ac_in_chg_pow_max=250,
                             pow_get_qcusb2=-4, pow_get_typec1=-9, pow_get_typec2=-10, pow_get_12v=-15,
                             plug_in_info_pv_flag=0, plug_in_info_pv_dc_amp_max=8, energy_backup_en=1,
                             energy_backup_start_soc=25, ac_always_on_flag=1, xboost_en=0,
                             bms_err_code=12, pd_err_code=13, mppt_err_code=14, llc_inv_err_code=15))
        rows = self.readings()
        for name, expected in {
            "battery_voltage_volts": 26.32, "battery_current_amperes": -1.25,
            "battery_temperature_celsius": -2, "battery_cycles": 123, "battery_soh_percent": 97,
            "battery_remaining_capacity_ah": 4.85, "battery_full_capacity_ah": 9.7,
            "battery_design_capacity_ah": 10, "battery_cell_min_voltage_volts": 3.28,
            "battery_cell_max_voltage_volts": 3.3, "battery_cell_voltage_difference_volts": 0.02,
            "battery_cell_min_temperature_celsius": -4, "battery_cell_max_temperature_celsius": 0,
            "battery_input_power_watts": 0, "battery_output_power_watts": 33,
            "battery_cells_in_series": 8, "battery_real_soh_percent": 96.5, "battery_cycle_soh_percent": 98.5,
            "battery_charged_ah": 28.05, "battery_discharged_ah": 27.12,
            "battery_balance_state": 2, "battery_fault_code": 3,
            "battery_alarm_state_1": 4, "battery_alarm_state_2": 8,
            "battery_protection_state_1": 16, "battery_protection_state_2": 32,
            "ac_output_frequency_hertz": 50, "usb_a1_output_power_watts": 3.5,
            "ups_alarm": 0, "battery_discharge_limit_percent": 10,
            "battery_charge_limit_percent": 90, "battery_charge_state": 1, "ac_charging_limit_watts": 250,
            "usb_a2_output_power_watts": 4, "usb_c1_output_power_watts": 9,
            "usb_c2_output_power_watts": 10, "dc_12v_output_power_watts": 15,
            "solar_input_connected": 0, "solar_input_current_limit_amperes": 8,
            "backup_reserve_enabled": 1, "backup_reserve_percent": 25,
            "ac_always_on_enabled": 1, "xboost_enabled": 0,
            "bms_error_code": 12, "pd_error_code": 13, "mppt_error_code": 14, "inverter_error_code": 15,
        }.items():
            with self.subTest(metric=name):
                self.assertEqual(rows["metric_available", name], 1)
                self.assertAlmostEqual(rows[name, None], expected)
        self.assertFalse(self.device.ready())
        self.assertIsNone(self.device.last_success_timestamp)

    def test_runtime_voltage_and_temperatures_expire_independently_of_ac_presence(self):
        loaded = display(cms_batt_soc=80, plug_in_info_ac_charger_flag=1, pow_get_ac_in=95, pow_get_ac_out=-90)
        self.receive(loaded)
        self.now += 10
        runtime = header(254, 22, pb.River3RuntimePropertyUpload(
            plug_in_info_ac_in_vol=0, plug_in_info_ac_out_vol=221.5, temp_pcs_ac=38.5, temp_pcs_dc=35))
        self.receive(runtime)
        rows = self.readings()
        expected = {"ac_output_voltage_volts": 221.5, "pcs_ac_temperature_celsius": 38.5,
                    "pcs_dc_temperature_celsius": 35}
        for name, value in expected.items():
            self.assertEqual(rows[name, None], value)
        self.assertNotIn(("ac_input_voltage_volts", None), rows)
        self.assertEqual(rows["ac_connected", None], 1)
        self.assertEqual(rows["metric_age_seconds", "ac_connected"], 10)
        self.assertEqual(rows["ac_outages_total", None], 0)

        self.now += 111
        self.receive(display(cms_batt_soc=80, pow_get_ac_in=95, pow_get_ac_out=-90))
        rows = self.readings()
        self.assertNotIn(("ac_connected", None), rows)
        self.assertEqual(rows["ac_output_voltage_volts", None], 221.5)
        self.assertFalse(self.device.ready())
        self.now += 10
        self.receive(runtime, reply=True)
        self.receive(loaded)
        rows = self.readings()
        for name in expected:
            self.assertNotIn((name, None), rows)
            self.assertEqual(rows["metric_age_seconds", name], 121)
            self.assertEqual(rows["metric_available", name], 0)
        self.assertEqual(rows["ac_outages_total", None], 0)
        self.assertTrue(self.device.ready())
        self.assertIsNone(missing_or_stale(self.device.recovery_snapshot()))

    def test_independent_expiry_and_no_extra_reads(self):
        self.receive(bms(amp=0))
        self.now += 60
        self.receive(display(cms_batt_soc=0, plug_in_info_ac_charger_flag=0))
        self.now += 60
        self.receive(bms(amp=250), retained=True)
        self.receive(bms(amp=350), reply=True)
        self.receive(bms(temp=25))
        self.assertEqual(self.readings()["battery_current_amperes", None], 0)
        self.now += 1
        rows = self.readings()
        self.assertNotIn(("battery_current_amperes", None), rows)
        self.assertEqual(rows["metric_available", "battery_current_amperes"], 0)
        self.assertEqual(rows["metric_age_seconds", "battery_current_amperes"], 121)
        self.assertEqual(rows["battery_temperature_celsius", None], 25)
        self.assertNotIn(("battery_cycles", None), rows)
        self.assertTrue(self.device.ready())
        self.assertEqual(self.device.last_success_timestamp, 1060)
        self.assertIsNone(missing_or_stale(self.device.recovery_snapshot()))

    def test_invalid_values_do_not_replace_or_refresh_valid_readings(self):
        self.receive(bms(soh=99), bms(soh=101), display(pow_get_qcusb1=-5, bms_chg_dsg_state=0, ups_alram=1))
        self.now += 10
        self.receive(bms(soh=255), display(pow_get_qcusb1=float("nan"), bms_chg_dsg_state=3, ups_alram=2),
                     display(pow_get_qcusb1=float("inf")))
        rows = self.readings()
        for name, expected in (("battery_soh_percent", 99), ("usb_a1_output_power_watts", 5),
                               ("battery_charge_state", 0), ("ups_alarm", 1)):
            self.assertEqual(rows[name, None], expected)
            self.assertEqual(rows["metric_age_seconds", name], 10)

    def test_only_the_target_and_verified_message_types_supply_readings(self):
        cms = pb.River3CMSHeartBeatReport()
        cms.msg32_2_1.CopyFrom(pb.River3CMSStatus1(ac_out_freq=60, cms_min_dsg_soc=20))
        battery = pb.River3BMSHeartBeatReport(vol=25600, cycles=50)
        self.receive(header(32, 2, cms), header(32, 51, battery), header(3, 50, battery),
                     header(32, 50, battery, "R655TEST5678"), bms(temp=24))
        self.device.receive(b'{"params":{"vol":25600,"battery_voltage_volts":25.6,"cycles":45,'
                            b'"acOutFreq":60,"cmsMinDsgSoc":12,"pow_get_qcusb1":22,"ups_alram":1}}')
        rows = self.readings()
        self.assertEqual(rows["battery_temperature_celsius", None], 24)
        for name in ("battery_voltage_volts", "battery_cycles", "ac_output_frequency_hertz",
                     "battery_discharge_limit_percent", "usb_a1_output_power_watts", "ups_alarm"):
            self.assertNotIn((name, None), rows)
            self.assertEqual(rows["metric_available", name], 0)

"""Optional, command-specific RIVER 3 readings shared by the exporter and Mac probe.

Only the explicitly mapped numeric fields can escape the decoder. Store each in its
exported unit so the two consumers need no independent conversion tables.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .recovery import finite_number, valid_flag, valid_soc


def _milli(value):
    number = finite_number(value)
    return number / 1000 if number is not None else None


def _output(value):
    number = finite_number(value)
    return abs(number) if number is not None else None


def _charge_state(value):
    return value if value in (0, 1, 2) else None


@dataclass(frozen=True)
class Reading:
    field: str
    name: str
    help: str
    convert: Callable = finite_number


# Other command pairs use a tentative BMS schema for SOC only. Reusing those
# field numbers for voltage, temperature or fault codes could invent readings.
_BMS = (
    Reading("vol", "battery_voltage_volts", "Battery pack voltage in volts.", _milli),
    Reading("amp", "battery_current_amperes", "Signed battery pack current in amperes.", _milli),
    Reading("temp", "battery_temperature_celsius", "Battery temperature in degrees Celsius."),
    Reading("cycles", "battery_cycles", "Battery cycle count reported by the BMS."),
    Reading("soh", "battery_soh_percent", "Battery state of health reported by the BMS in percent.", valid_soc),
    Reading("real_soh", "battery_real_soh_percent", "BMS real_soh estimate in percent.", valid_soc),
    Reading("cycle_soh", "battery_cycle_soh_percent", "BMS cycle_soh estimate in percent.", valid_soc),
    Reading("design_cap", "battery_design_capacity_ah", "Battery design capacity in ampere-hours.", _milli),
    Reading("full_cap", "battery_full_capacity_ah", "Full charge capacity in ampere-hours.", _milli),
    Reading("remain_cap", "battery_remaining_capacity_ah", "Remaining capacity in ampere-hours.", _milli),
    Reading("accu_chg_cap", "battery_charged_ah", "Reported cumulative battery charge in ampere-hours.", _milli),
    Reading("accu_dsg_cap", "battery_discharged_ah", "Reported cumulative battery discharge in ampere-hours.", _milli),
    Reading("input_watts", "battery_input_power_watts", "BMS input power in watts."),
    Reading("output_watts", "battery_output_power_watts", "BMS output power in watts."),
    Reading("cell_series_num", "battery_cells_in_series", "Number of series-connected cells reported by the BMS."),
    Reading("min_cell_vol", "battery_cell_min_voltage_volts", "Lowest cell voltage in volts.", _milli),
    Reading("max_cell_vol", "battery_cell_max_voltage_volts", "Highest cell voltage in volts.", _milli),
    Reading("max_vol_diff", "battery_cell_voltage_difference_volts", "BMS-reported cell voltage spread in volts.", _milli),
    Reading("min_cell_temp", "battery_cell_min_temperature_celsius", "Lowest cell temperature in degrees Celsius."),
    Reading("max_cell_temp", "battery_cell_max_temperature_celsius", "Highest cell temperature in degrees Celsius."),
    Reading("balance_state", "battery_balance_state", "Native BMS cell balancing state code."),
    Reading("bms_fault", "battery_fault_code", "Native BMS fault code."),
    Reading("bms_alarm_state1", "battery_alarm_state_1", "First BMS alarm state."),
    Reading("bms_alarm_state2", "battery_alarm_state_2", "Second BMS alarm state."),
    Reading("bms_protect_state1", "battery_protection_state_1", "First BMS protection state."),
    Reading("bms_protect_state2", "battery_protection_state_2", "Second BMS protection state."),
)

# The CMS heartbeat has similarly named fields with different observed values.
# Only the display report provides these settings and flags here.
_DISPLAY = (
    Reading("cms_max_chg_soc", "battery_charge_limit_percent", "Configured upper charge limit in percent.", valid_soc),
    Reading("cms_min_dsg_soc", "battery_discharge_limit_percent", "Configured lower discharge limit in percent.", valid_soc),
    Reading("bms_chg_dsg_state", "battery_charge_state", "Native battery state, 0 idle, 1 discharging, 2 charging.", _charge_state),
    Reading("ac_out_freq", "ac_output_frequency_hertz", "AC output frequency reported by the display in hertz."),
    Reading("plug_in_info_ac_in_chg_pow_max", "ac_charging_limit_watts", "Configured AC charging power limit in watts."),
    Reading("pow_get_qcusb1", "usb_a1_output_power_watts", "Absolute USB-A 1 output power in watts.", _output),
    Reading("pow_get_qcusb2", "usb_a2_output_power_watts", "Absolute USB-A 2 output power in watts.", _output),
    Reading("pow_get_typec1", "usb_c1_output_power_watts", "Absolute USB-C 1 output power in watts.", _output),
    Reading("pow_get_typec2", "usb_c2_output_power_watts", "Absolute USB-C 2 output power in watts.", _output),
    Reading("pow_get_12v", "dc_12v_output_power_watts", "Absolute 12 V DC output power in watts.", _output),
    Reading("plug_in_info_pv_flag", "solar_input_connected", "Native PV input connection flag.", valid_flag),
    Reading("plug_in_info_pv_dc_amp_max", "solar_input_current_limit_amperes", "PV input current limit in amperes."),
    Reading("energy_backup_en", "backup_reserve_enabled", "Backup reserve enabled flag.", valid_flag),
    Reading("energy_backup_start_soc", "backup_reserve_percent", "Configured backup reserve threshold in percent.", valid_soc),
    Reading("ac_always_on_flag", "ac_always_on_enabled", "AC always-on setting.", valid_flag),
    Reading("xboost_en", "xboost_enabled", "X-Boost enabled flag.", valid_flag),
    Reading("ups_alram", "ups_alarm", "Native UPS alarm flag, independent of AC presence.", valid_flag),
    Reading("bms_err_code", "bms_error_code", "Native battery management system error code."),
    Reading("pd_err_code", "pd_error_code", "Native PD error code."),
    Reading("mppt_err_code", "mppt_error_code", "Native MPPT error code."),
    Reading("llc_inv_err_code", "inverter_error_code", "Native inverter error code."),
)

# Runtime frames can arrive less often than the freshness window. Do not
# substitute the nominal display voltage or use this reading for AC presence.
_RUNTIME = (
    Reading("plug_in_info_ac_out_vol", "ac_output_voltage_volts", "Reported AC output voltage in volts."),
    Reading("temp_pcs_ac", "pcs_ac_temperature_celsius", "Power conversion system AC temperature in degrees Celsius."),
    Reading("temp_pcs_dc", "pcs_dc_temperature_celsius", "Power conversion system DC temperature in degrees Celsius."),
)

_BY_COMMAND = {(32, 50): _BMS, (254, 21): _DISPLAY, (254, 22): _RUNTIME}
EXTRA_READINGS = tuple(spec for group in _BY_COMMAND.values() for spec in group)


def extra_readings(command: tuple[int, int], message) -> dict[str, float]:
    """Keep explicit zeros. Missing or invalid fields never renew older data."""
    values = {}
    for spec in _BY_COMMAND.get(command, ()):
        if message.HasField(spec.field):
            value = spec.convert(getattr(message, spec.field))
            if value is not None:
                values[spec.name] = value
    return values

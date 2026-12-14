"""Request telemetry only when missing or stale, with a response-wait cooldown."""

import math

SOC_KEYS = ("cms_batt_soc", "bms_batt_soc", "bms_heartbeat_display_soc", "bms_heartbeat_soc")
AC_FLAG_KEYS = ("plug_in_info_ac_charger_flag",)
AC_INPUT_KEYS = ("pow_get_ac_in",)
AC_OUTPUT_KEYS = ("pow_get_ac_out", "pow_get_ac")
AC_OUTPUT_ENERGY_KEY = "ac_output_energy_wh"


def finite_number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def valid_soc(value) -> float | None:
    number = finite_number(value)
    return number if number is not None and 0 <= number <= 100 else None


def valid_flag(value) -> float | None:
    number = float(value) if isinstance(value, bool) else finite_number(value)
    return number if number in (0, 1) else None


def valid_energy_wh(value) -> float | None:
    """The display statistics record carries an optional uint32."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**32:
        return None
    return float(value)


# Never-reported power groups are optional across firmware versions.
# Energy statistics are passive, even if a previously seen reading expires.
READ_GROUPS = (
    (SOC_KEYS, valid_soc, True),
    (AC_FLAG_KEYS, valid_flag, True),
    (AC_INPUT_KEYS, finite_number, False),
    (AC_OUTPUT_KEYS, finite_number, False),
)
_NORMALIZERS = {key: normalize for names, normalize, _ in READ_GROUPS for key in names}


def merge_packet_fields(merged: dict, fields: dict) -> None:
    """Prefer a valid reading over an invalid duplicate in the same envelope."""
    for name, value in fields.items():
        normalize = _NORMALIZERS.get(name)
        if name in merged and normalize and normalize(merged[name]) is not None and normalize(value) is None:
            continue
        merged[name] = value


def missing_or_stale(snapshot: dict) -> str | None:
    if snapshot.get("broker_connected") is not True or snapshot.get("can_read") is False:
        return None
    fields = snapshot.get("fields", {})
    stale = False
    for names, normalize, required in READ_GROUPS:
        seen = [fields[k] for k in names if isinstance(fields.get(k), dict) and "value" in fields[k]]
        if not seen and not required:
            continue
        # A fresh but invalid source must not mask a stale alternative.
        valid = [entry for entry in seen if normalize(entry["value"]) is not None]
        if not valid:
            return "no_data"
        if all(entry.get("stale") is True for entry in valid):
            stale = True
    return "stale_data" if stale else None


class ReadRecovery:
    def __init__(self, cooldown: float = 30):
        self.cooldown = cooldown
        self.last_attempt: float | None = None

    def request_reason(self, now: float, snapshot: dict) -> str | None:
        reason = missing_or_stale(snapshot)
        if reason is None:
            return None
        if self.last_attempt is not None and now - self.last_attempt < self.cooldown:
            return None
        # Reserve the attempt before publish: a failed local enqueue must also
        # wait before trying again, rather than retrying every event-loop tick.
        self.last_attempt = now
        return reason

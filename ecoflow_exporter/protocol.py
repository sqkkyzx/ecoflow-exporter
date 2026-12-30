"""Device-aware cloud protocol, shared by the exporter and Mac probe.

Schema: tolwi/hassio-ecoflow-cloud de02d680 (Apache-2.0); see NOTICE.
Only the fixed /get read envelope can be encoded; no device controls.
"""
import base64
import json
import math
import re
import secrets
import time
import uuid

from google.protobuf.empty_pb2 import Empty
from google.protobuf.json_format import MessageToDict
from google.protobuf.message import DecodeError

from .device_models import DeviceIdentity, PRODUCTS
from .measurements import extra_readings
from .recovery import AC_OUTPUT_ENERGY_KEY, merge_packet_fields
from vendor import ef_river3_pb2 as pb


class ProbeError(ValueError):
    pass


FIELDS = {
    "cms_batt_soc", "bms_batt_soc", "pow_in_sum_w", "pow_out_sum_w",
    "pow_get_ac_in", "pow_get_ac_out", "pow_get_ac", "pow_get_pv",
    "plug_in_info_ac_charger_flag", "plug_in_info_ac_in_flag",
    "plug_in_info_ac_in_vol", "plug_in_info_ac_in_feq", "flow_info_ac_in",
    "flow_info_ac_out", "bms_dsg_rem_time", "cms_dsg_rem_time",
    "bms_chg_dsg_state", "cms_chg_dsg_state", "dev_sleep_state", "ups_alram",
    "bms_heartbeat_soc", "bms_heartbeat_display_soc", "bms_heartbeat_remaining_minutes",
}


def filtered(data: dict) -> dict:
    if not isinstance(data, dict):
        return {}
    result = {}
    for key, value in data.items():
        key = re.sub(r"([A-Z])", r"_\1", key).lower() if isinstance(key, str) else ""
        if key not in FIELDS:
            continue
        if isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", value):
            value = float(value) if "." in value else int(value)
        if isinstance(value, (int, float, bool)) and math.isfinite(value):
            result[key] = value
    return result


def _unpack(payload: bytes, sn: str | None = None):
    if len(payload) > 2_000_000:
        return None, "oversize"
    try:
        obj = json.loads(payload)
    except (ValueError, UnicodeError):
        obj = None
    if isinstance(obj, dict):
        return obj, "cached_snapshot" if obj.get("operateType") == "latestQuotas" else "json"
    try:
        raw = base64.b64decode(payload, validate=True)
    except (ValueError, base64.binascii.Error):
        raw = payload
    try:
        headers = pb.River3HeaderMessage.FromString(raw).header
    except DecodeError:
        return None, "unrecognised"
    if sn is not None:
        # Topic routing is primary. Exclude explicitly mismatched device
        # headers from both identification and telemetry, even in mixed batches.
        headers = [h for h in headers if not h.device_sn or h.device_sn.upper() == sn]
    return headers, "protobuf"


def _body(header) -> bytes:
    if header.enc_type == 1 and header.src != 32:
        return bytes((value ^ header.seq) & 255 for value in header.pdata)
    return header.pdata


_RIVER3_REPORTS = {(254, 21): pb.River3DisplayPropertyUpload,
                   (254, 22): pb.River3RuntimePropertyUpload}


def _product_ids(headers):
    # Only consider whole-device display/runtime reports, never battery pack
    # fields, module identifiers or free-form strings. Check the inner wire
    # format without interpreting measurements according to an unknown schema.
    for header in headers:
        command = (header.cmd_func, header.cmd_id)
        if (command not in _RIVER3_REPORTS
                or header.enc_type not in (0, 1) or not header.pdata
                or not header.HasField("product_id") or header.product_id not in PRODUCTS):
            continue
        kind = _RIVER3_REPORTS[command] if PRODUCTS[header.product_id].codec == "river3" else Empty
        try:
            kind.FromString(_body(header))
        except DecodeError:
            continue
        yield header.product_id


def _river3(packet, encoding: str) -> tuple[dict, list[dict], str]:
    if packet is None:
        return {}, [], encoding
    if encoding == "cached_snapshot":
        data = packet.get("data")
        return filtered(data.get("quotaMap", {}) if isinstance(data, dict) else {}), [], encoding
    if encoding == "json":
        return filtered(packet.get("params", {})), [], encoding
    merged, headers = {}, []
    message_types = {**_RIVER3_REPORTS, (32, 2): pb.River3CMSHeartBeatReport}
    bms_pairs = {(3, 1), (3, 2), (3, 30), (3, 50), (32, 1), (32, 3), (32, 50),
                 (32, 51), (32, 52), *((254, n) for n in range(24, 31))}
    for header in packet:
        kind = message_types.get((header.cmd_func, header.cmd_id))
        if (header.cmd_func, header.cmd_id) in bms_pairs:
            kind = pb.River3BMSHeartBeatReport
        if kind is None or not header.pdata:
            continue
        if header.enc_type not in {0, 1}:
            continue
        try:
            message = kind.FromString(_body(header))
        except DecodeError:
            continue
        merged.update(extra_readings((header.cmd_func, header.cmd_id), message))
        if kind is pb.River3DisplayPropertyUpload and message.HasField("display_statistics_sum"):
            # A record may name an output without supplying a reading. Only
            # accept the native value here, never a similarly named JSON key.
            for item in message.display_statistics_sum.list_info:
                if (item.HasField("statistics_object")
                        and item.statistics_object == pb.STATISTICS_OBJECT_AC_OUT_ENERGY
                        and item.HasField("statistics_content")):
                    merged[AC_OUTPUT_ENERGY_KEY] = item.statistics_content
            # Skip expanding the entire repeated list into the scalar field map.
            message.ClearField("display_statistics_sum")
        decoded = MessageToDict(message, preserving_proto_field_name=True)
        if kind is pb.River3CMSHeartBeatReport:
            # Only present status fields survive MessageToDict, including 0% SOC.
            decoded = decoded.get("msg32_2_1", {})
        elif kind is pb.River3BMSHeartBeatReport:
            # Keep BMS schema fields distinct from display/CMS values.
            decoded = {"bms_heartbeat_" + {"soc": "soc", "f32_show_soc": "display_soc", "remain_time": "remaining_minutes"}[key]: value
                       for key, value in decoded.items() if key in {"soc", "f32_show_soc", "remain_time"}}
        merge_packet_fields(merged, filtered(decoded))
        metadata = {"cmd_func": header.cmd_func, "cmd_id": header.cmd_id}
        if header.HasField("time_snap"):
            metadata["device_time_raw"] = header.time_snap
        headers.append(metadata)
    return merged, headers, "protobuf"


_DECODERS = {"river3": _river3}


class DeviceDecoder:
    """Identity and protocol selection for one device session, across reconnects."""

    def __init__(self, sn: str):
        self._sn = sn.strip().upper()
        self.identity = DeviceIdentity.from_sn(self._sn)

    @property
    def can_read(self) -> bool:
        return self.identity.codec in _DECODERS

    def decode(self, payload: bytes, *, retained=False, reply=False) -> tuple[dict, list[dict], str]:
        packet, encoding = _unpack(payload, self._sn)
        if encoding == "protobuf" and not retained and not reply:
            # Resolve the whole envelope before accepting any of its readings.
            for product_id in _product_ids(packet):
                self.identity = self.identity.observe(product_id)
        decode = _DECODERS.get(self.identity.codec)
        if decode is None:
            return {}, [], encoding
        return decode(packet, encoding)


def decode_message(payload: bytes) -> tuple[dict, list[dict], str]:
    """Stateless RIVER 3 decoder for callers that already know the protocol."""
    return _river3(*_unpack(payload))


def read_request(request_format: str = "json") -> str | bytes:
    if request_format == "protobuf":
        packet = pb.River3HeaderMessage()
        header = packet.header.add(src=32, dest=32, seq=int(time.time() * 1000) & 0x7fffffff)
        setattr(header, "from", "Android")
        # Empty, read-only envelope used by River 3's upstream /get path.
        # Do not add pdata, cmd_func, cmd_id, or any device setting.
        return packet.SerializeToString()
    if request_format != "json":
        raise ProbeError("未知的唯讀請求格式。")
    return json.dumps({"from": "HomeAssistant", "id": str(secrets.randbelow(90000) + 999910000),
                       "version": "1.1", "moduleType": 0,
                       "operateType": "latestQuotas", "params": {}})


def app_client_id(user_id: str) -> str:
    # This is the format assigned by tolwi's actual login path. Its longer
    # gen_client_id helper is unused and must not be substituted here.
    return f"ANDROID_{uuid.uuid4().hex.upper()}_{user_id}"

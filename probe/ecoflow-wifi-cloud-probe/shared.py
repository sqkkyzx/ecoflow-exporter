"""Import the project modules when running the probe from Finder or a shell."""
from pathlib import Path
import sys

# Use the repository containing this probe, independently of the working directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from ecoflow_exporter.device_models import safe_device_labels
    from ecoflow_exporter.protocol import DeviceDecoder, ProbeError, app_client_id, decode_message, filtered, read_request
    from ecoflow_exporter.recovery import (
        AC_INPUT_KEYS, AC_OUTPUT_ENERGY_KEY, AC_OUTPUT_KEYS, SOC_KEYS,
        ReadRecovery, finite_number, missing_or_stale, valid_energy_wh, valid_flag, valid_soc,
    )
finally:
    sys.path.pop(0)

__all__ = ["DeviceDecoder", "safe_device_labels", "ProbeError", "app_client_id", "decode_message", "filtered", "read_request",
           "AC_INPUT_KEYS", "AC_OUTPUT_ENERGY_KEY", "AC_OUTPUT_KEYS", "SOC_KEYS", "ReadRecovery",
           "finite_number", "missing_or_stale", "valid_energy_wh", "valid_flag", "valid_soc"]

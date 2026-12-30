"""Bounded model hints. Only a supported SN prefix enables a telemetry codec."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    name: str
    series: str
    product_id: int | None = None
    codec: str | None = None


# Community IDs describe the family, not the UPS variant. R654 is experimental.
# See docs/development/protocol.md for sources and limits of the prefix table.
UNKNOWN = Model("unknown", "unknown")
RIVER_3 = Model("RIVER 3", "RIVER 3", 17665, "river3")
RIVER_3_UPS = Model("RIVER 3 UPS", "RIVER 3", 17665, "river3")
RIVER_3_PLUS = Model("RIVER 3 Plus", "RIVER 3", 17409)
PREFIXES = {
    "R655": RIVER_3_UPS,
    "R654": RIVER_3,
    "R651": RIVER_3,
    "R631": RIVER_3_PLUS,
    "R331": Model("DELTA 2", "DELTA 2"),
    "R62": Model("RIVER 2 Pro", "RIVER 2"),
}
PRODUCTS = {model.product_id: model for model in (RIVER_3, RIVER_3_PLUS)}


@dataclass(frozen=True)
class DeviceIdentity:
    model: Model = UNKNOWN
    identification: str = "unknown"

    @classmethod
    def from_sn(cls, sn: str) -> DeviceIdentity:
        serial = sn.strip().upper()
        for prefix in sorted(PREFIXES, key=len, reverse=True):
            if serial.startswith(prefix):
                return cls(PREFIXES[prefix], "sn_prefix")
        return cls()

    def observe(self, product_id: int) -> DeviceIdentity:
        """Merge a live product hint without letting a later packet erase a conflict."""
        product = PRODUCTS.get(product_id)
        if product is None or self.identification == "conflict":
            return self
        if self.model == UNKNOWN:
            return DeviceIdentity(product, "product_id")
        if self.model.product_id != product_id:
            return DeviceIdentity(UNKNOWN, "conflict")
        if self.identification == "sn_prefix":
            return DeviceIdentity(self.model, "sn_and_product_id")
        return self

    @property
    def codec(self) -> str | None:
        # Product IDs alone have not been verified on the mainland China cloud.
        return self.model.codec if self.identification in ("sn_prefix", "sn_and_product_id") else None

    def labels(self) -> dict[str, str]:
        return {"model": self.model.name, "series": self.model.series,
                "identification": self.identification}


def safe_device_labels(data) -> dict[str, str]:
    """Reconstruct only known labels, including when viewing an old probe file."""
    if isinstance(data, dict):
        source = data.get("identification")
        if source == "conflict":
            return DeviceIdentity(UNKNOWN, "conflict").labels()
        for model in PREFIXES.values():
            if model.name != data.get("model") or model.series != data.get("series"):
                continue
            if (source == "sn_prefix" or
                    (source == "product_id" and model in PRODUCTS.values()) or
                    (source == "sn_and_product_id" and model.product_id is not None)):
                return DeviceIdentity(model, source).labels()
    return DeviceIdentity().labels()

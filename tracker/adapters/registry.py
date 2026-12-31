from __future__ import annotations

from tracker.adapters.ashby import AshbyAdapter
from tracker.adapters.base import JobAdapter
from tracker.adapters.cognizant_xml import CognizantXMLAdapter
from tracker.adapters.zwayam import ZwayamAdapter

ADAPTER_CLASSES: dict[str, type[JobAdapter]] = {
    "zwayam": ZwayamAdapter,
    "cognizant_xml": CognizantXMLAdapter,
    "ashby": AshbyAdapter,
}


def build_adapter(source_cfg: dict) -> JobAdapter:
    platform = source_cfg["platform"]
    cls = ADAPTER_CLASSES.get(platform)
    if cls is None:
        raise ValueError(f"Unknown platform adapter: {platform}")
    return cls(name=source_cfg["name"], config=source_cfg.get("config", {}))

# © 2026 Paul Hiret style-compatible helper (drop-in module)
# calibration_store.py
# -----------------------------------------------------------------------------
# JSON persistence for per-camera, per-filter calibrations. Pure I/O: every
# function takes an explicit root Path (the caller owns where that root lives,
# e.g. the app's AppData folder) so this module has no hidden path logic and
# is easy to test in isolation.
#
# Layout: <root>/calibrations/SN<serial>/<filter_name>.json
# Each file holds both the filter definition and its fit (if one has been
# built yet -- "calibration" key is null until then).
# -----------------------------------------------------------------------------

from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Optional

from radiance_calibration import EnergyRadianceCalibration, FilterDef


def _safe_name(name: str) -> str:
    """Filesystem-safe filename for a filter name."""
    return re.sub(r"[^A-Za-z0-9_.\- ]+", "_", name).strip() or "filter"


def serial_dir(root: Path, serial: str) -> Path:
    return Path(root) / "calibrations" / f"SN{serial}"


def _filter_path(root: Path, serial: str, filter_name: str) -> Path:
    return serial_dir(root, serial) / f"{_safe_name(filter_name)}.json"


def save_filter(root: Path, serial: str, filt: FilterDef,
                cal: Optional[EnergyRadianceCalibration] = None) -> Path:
    """Persist a filter definition (and its calibration, if built) to disk.
    Overwrites any existing file for a filter of the same name."""
    d = serial_dir(root, serial)
    d.mkdir(parents=True, exist_ok=True)
    path = _filter_path(root, serial, filt.name)
    payload = {
        "filter": filt.to_dict(),
        "calibration": cal.to_dict() if cal is not None else None,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def save_calibration(root: Path, serial: str, filter_name: str,
                     cal: EnergyRadianceCalibration) -> Path:
    """Update the calibration for an existing filter, keeping its filter
    definition (read from cal.filter_def, which round-trips with it)."""
    return save_filter(root, serial, cal.filter_def, cal)


def load_filters(root: Path, serial: str) -> list[FilterDef]:
    """All filter definitions saved for this camera serial."""
    d = serial_dir(root, serial)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
            out.append(FilterDef.from_dict(payload["filter"]))
        except Exception:
            continue
    return out


def load_calibration(root: Path, serial: str,
                     filter_name: str) -> Optional[EnergyRadianceCalibration]:
    path = _filter_path(root, serial, filter_name)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    cal_dict = payload.get("calibration")
    if not cal_dict:
        return None
    return EnergyRadianceCalibration.from_dict(cal_dict)


def delete_filter(root: Path, serial: str, filter_name: str) -> bool:
    path = _filter_path(root, serial, filter_name)
    if path.exists():
        path.unlink()
        return True
    return False

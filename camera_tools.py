# © 2026 Paul Hiret
# camera_tools.py
# -----------------------------------------------------------------------------
# Thin wrappers around two Optris Direct SDK command-line tools (bin/x64/,
# same family as the bundled sdk/x64/libirimager.dll):
#   irFindSerials.exe          -- detect the serial number of an attached
#                                 camera
#   irDownloadCalibration.exe  -- fetch a camera's calibration files from
#                                 Optris's online calibration repository
#                                 (needs live internet access)
#
# Neither tool supports --help/-h (both print "unknown option"); behavior
# below was determined from their embedded strings and by running them with
# no camera attached ("Device not attached" / "Valid serial number cannot be
# determined"). Since this couldn't be exercised end-to-end with a real
# camera, both functions verify success objectively (parsed serial format;
# resulting calibration folder actually appearing) rather than trusting exit
# codes or exact stdout wording.
# -----------------------------------------------------------------------------
from __future__ import annotations
import re
import subprocess
from pathlib import Path
from typing import Optional, Tuple

_SERIAL_RE = re.compile(r"\b(\d{8})\b")


def find_attached_serial(bin_dir: Path, timeout: float = 15.0) -> Optional[str]:
    """Run irFindSerials.exe and return the attached camera's 8-digit serial,
    or None if no camera is attached, the tool is missing, or it times out."""
    exe = Path(bin_dir) / "irFindSerials.exe"
    if not exe.exists():
        return None
    try:
        proc = subprocess.run(
            [str(exe)], capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None
    m = _SERIAL_RE.search(proc.stdout + proc.stderr)
    return m.group(1) if m else None


def download_calibration(bin_dir: Path, serial: str, dest_root: Path,
                         timeout: float = 60.0) -> Tuple[bool, str]:
    """Run irDownloadCalibration.exe -d <serial>, with cwd set to dest_root
    (the folder that should end up containing Califiles_SN<serial>/ --
    normally the app's writable sdk/ folder, next to the other
    Califiles_SN*/ folders). Requires internet access to Optris's
    calibration repository. Returns (success, captured_output); success is
    verified by checking the expected folder actually appeared, not by
    trusting the exit code alone."""
    exe = Path(bin_dir) / "irDownloadCalibration.exe"
    if not exe.exists():
        return False, f"{exe.name} not found in {bin_dir}"
    if not re.fullmatch(r"\d{8}", serial):
        return False, f"Serial must be exactly 8 digits, got: {serial!r}"

    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [str(exe), "-d", serial], capture_output=True, text=True,
            timeout=timeout, cwd=str(dest_root))
    except Exception as e:
        return False, str(e)

    output = (proc.stdout + proc.stderr).strip() or f"(exit code {proc.returncode}, no output)"
    produced = (dest_root / f"Califiles_SN{serial}").exists()
    return produced, output

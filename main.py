# © 2026 Paul Hiret
# Licensed under CC BY-NC 4.0

import os
import re
import sys
import time
import json
import struct
import ctypes as C
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Tuple
import webbrowser
import numpy as np
import h5py
import cv2
import shutil
from PySide6 import QtCore, QtGui, QtWidgets
import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
from matplotlib.widgets import RectangleSelector

# Real measured radiance support (energy bridge + calibration).
try:
    from energy_bridge import OptrisEnergyBridge
    from radiance_calibration import (
        EnergyRadianceCalibration, FilterDef, DEFAULT_BROADBAND_FILTER,
        invert_planck_mono, planck_band_radiance_map,
    )
    import calibration_store
except Exception:
    OptrisEnergyBridge = None
    EnergyRadianceCalibration = None
    FilterDef = None
    DEFAULT_BROADBAND_FILTER = None
    invert_planck_mono = None
    planck_band_radiance_map = None
    calibration_store = None

import camera_tools

def resource_dir() -> Path:
    # When frozen, use the folder that actually contains the .exe on disk --
    # NOT sys._MEIPASS. _MEIPASS is a private extraction dir (one-file) or
    # the _internal subfolder (one-folder default), and bundled resources
    # like sdk/ must instead sit next to the executable so they're visible
    # and editable there regardless of build mode.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent

def appdata_roaming_dir() -> Path:
    # %APPDATA% on Windows = roaming
    p = os.environ.get("APPDATA", "")
    if not p:
        # fallback (rare)
        p = str(Path.home() / "AppData" / "Roaming")
    return Path(p)

DEFAULT_FPS = 27
DEFAULT_T_RANGE = (-20, 100)  # you confirmed this fixes your init


# ============================================================
# Portable paths (relative to this main.py)
# ============================================================
BASE_DIR = resource_dir()
ICON_PATH = BASE_DIR / "icon.ico"
SPLASH_PATH = BASE_DIR / "splash_bg.png"
MANUAL_PDF_PATH = BASE_DIR / "docs" / "USER_MANUAL.pdf"
MANUAL_MD_PATH = BASE_DIR / "docs" / "USER_MANUAL.md"

APP_NAME = "Optris_IR_ESCA"
APP_VERSION = "1.0.0"
BUILD_DATE = datetime.now().strftime("%Y-%m-%d")
# Fallback only -- used if the bundled manual (MANUAL_PDF_PATH) is missing,
# e.g. a checkout/build that hasn't generated docs/ yet.
MANUAL_FALLBACK_URL = (
    "https://github.com/Onyxmind024058/OptrisIR_ESCA/blob/main/README.md"
)

def ensure_sdk_in_appdata(
    sdk_folder_name: str = "sdk",
    required_files: tuple[str, ...] = ("generic.xml", "Formats.def"),
) -> Path:
    """
    Ensure a per-user, writable SDK folder exists at %APPDATA%\\APP_NAME\\sdk,
    seeded from the app's own folder (resource_dir()/sdk) if missing or
    incomplete. An existing copy (e.g. with a camera already selected) is
    left untouched.

    generic.xml must stay writable at runtime -- camera selection rewrites
    it in place -- and neither ProgramData nor Program Files are reliably
    writable by a non-admin user (an "install for all users" run, or a
    locked-down ProgramData ACL on a managed machine, both deny it). This
    per-user AppData copy is what the app actually reads/writes, regardless
    of install mode or admin rights.

    Returns: path to the per-user SDK directory in AppData.
    """
    src_sdk = resource_dir() / sdk_folder_name

    dst_root = appdata_roaming_dir() / APP_NAME
    dst_sdk = dst_root / sdk_folder_name

    need_copy = not dst_sdk.exists() or any(
        not (dst_sdk / rf).exists() for rf in required_files
    )
    if not need_copy:
        return dst_sdk

    if not src_sdk.exists():
        raise FileNotFoundError(
            f"Bundled SDK folder not found at:\n{src_sdk}\n"
            f"Cannot install SDK to AppData."
        )

    dst_root.mkdir(parents=True, exist_ok=True)

    # Replace destination to avoid partial installs
    if dst_sdk.exists():
        shutil.rmtree(dst_sdk, ignore_errors=True)

    shutil.copytree(src_sdk, dst_sdk)

    return dst_sdk


def get_sdk_dir() -> Path:
    """Always the per-user, writable AppData copy (see ensure_sdk_in_appdata)."""
    return ensure_sdk_in_appdata()

SDK_DIR = get_sdk_dir()
CONFIG_XML = SDK_DIR / "generic.xml"
SDK_DIR = SDK_DIR / "x64"
DLL_NAME = "libirimager.dll"
os.add_dll_directory(str(SDK_DIR))
dll_path = SDK_DIR / DLL_NAME

# irFindSerials.exe / irDownloadCalibration.exe -- shipped read-only next to
# the app (not copied into the writable AppData sdk/ copy, they're just
# invoked as external tools, not loaded as DLLs).
BIN_DIR = BASE_DIR / "bin" / "x64"



# ============================================================
# University of Basel styling (QSS), sourced from the Basel brand
# design-system project (claude.ai/design, "University of Basel styling") --
# see styles/basel-light.qss / styles/basel-dark.qss for the actual rules.
# Mint (#A5D7D2) is the shared accent/focus/selection color in both themes;
# Anthracite (#2D373C) is the primary chrome/text color in Light.
# ============================================================
ACCENT = "#A5D7D2"          # Basel mint -- accent/focus/selection, both themes
ACCENT_DEEP_LIGHT = "#7CC2BB"   # mint hover shade used against the Light theme
ACCENT_DEEP_DARK = "#8FC9C3"    # mint hover shade used against the Dark theme
TEXT_LIGHT = "#2D373C"      # anthracite -- primary text/icon color in Light
TEXT_DARK = "#F2F5F4"       # near-white -- primary text/icon color in Dark
RED_LIGHT = "#D20537"       # Basel brand red -- alerts/destructive in Light
RED_DARK = "#E24D6E"        # lightened brand red for Dark backgrounds

STYLES_DIR = BASE_DIR / "styles"

# A handful of selectors the Basel stylesheets don't define (they were
# authored against a generic reference app, not against this app's specific
# widget tree) but that this app still needs styled. Notably: Basel's own
# ":disabled" rule lists QLineEdit/QTextEdit/QComboBox but omits
# QSpinBox/QDoubleSpinBox -- without this, a disabled spin box (e.g.
# emissivity/transmissivity while the camera isn't connected) renders
# visually identical to an enabled one, silently ignoring input.
_EXTRA_QSS_COMMON = """
QScrollArea { border: none; background: transparent; }
"""
_EXTRA_QSS_LIGHT = _EXTRA_QSS_COMMON + """
QSpinBox:disabled, QDoubleSpinBox:disabled {
    background-color: #F4F6F5;
    color: #999999;
}
"""
_EXTRA_QSS_DARK = _EXTRA_QSS_COMMON + """
QSpinBox:disabled, QDoubleSpinBox:disabled {
    background-color: #20262A;
    color: #5B6669;
}
"""


def build_qss(theme: str) -> str:
    dark = theme == "Dark"
    fname = "basel-dark.qss" if dark else "basel-light.qss"
    extra = _EXTRA_QSS_DARK if dark else _EXTRA_QSS_LIGHT
    path = STYLES_DIR / fname
    try:
        return path.read_text(encoding="utf-8") + extra
    except Exception:
        return extra


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _check_paths():
    print("Python bitness:", struct.calcsize("P") * 8, "bit")
    dll_path = SDK_DIR / DLL_NAME
    if not dll_path.exists():
        raise FileNotFoundError(f"DLL not found:\n{dll_path}")
    if not CONFIG_XML.exists():
        raise FileNotFoundError(f"Config XML not found:\n{CONFIG_XML}")
    return str(dll_path), str(CONFIG_XML)


# ============================================================
# Camera selection (edits <serial>/<calipath> in generic.xml so the
# user doesn't have to open the file by hand)
# ============================================================
def list_camera_profiles() -> list[str]:
    """Serials with a Califiles_SN<serial> folder next to generic.xml."""
    root = CONFIG_XML.parent
    return sorted(
        p.name[len("Califiles_SN"):]
        for p in root.glob("Califiles_SN*")
        if p.is_dir()
    )


def get_active_camera_serial() -> Optional[str]:
    m = re.search(r"<serial>\s*(.*?)\s*</serial>", CONFIG_XML.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def set_active_camera_serial(serial: str) -> None:
    """Point generic.xml's <serial> and <calipath> at the given camera."""
    text = CONFIG_XML.read_text(encoding="utf-8")
    text, n1 = re.subn(r"(<serial>)\s*.*?\s*(</serial>)", rf"\g<1>{serial}\g<2>", text, count=1)
    text, n2 = re.subn(r"(<calipath>).*?(</calipath>)", rf"\g<1>sdk\\Califiles_SN{serial}\g<2>", text, count=1)
    if not n1 or not n2:
        raise RuntimeError("generic.xml is missing <serial> or <calipath>; cannot switch camera.")
    CONFIG_XML.write_text(text, encoding="utf-8")


def app_roaming_dir(app_name: str = APP_NAME) -> Path:
    # Windows roaming AppData (portable, user-specific)
    base = os.environ.get("APPDATA", None)
    if base:
        return Path(base) / app_name
    # fallback (shouldn't happen on Windows)
    return Path.home() / f".{app_name}"

def ensure_log_dir() -> Path:
    d = app_roaming_dir(APP_NAME) / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d

def log_file_path() -> Path:
    # daily log file
    return ensure_log_dir() / f"{APP_NAME.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.log"


_LOG_NAME_RE = re.compile(
    rf"^{re.escape(APP_NAME.replace(' ', '_'))}_(\d{{8}})\.log$"
)


def cleanup_old_logs(retention_days: int = 30) -> None:
    """Delete daily log files older than retention_days, so the logs folder
    doesn't grow forever. Runs once per app startup. The file's date comes
    from its name (YYYYMMDD, same format log_file_path() writes); anything
    that doesn't match that pattern falls back to its filesystem mtime.
    Best-effort: a single bad/locked file is skipped, not fatal."""
    log_dir = ensure_log_dir()
    cutoff = datetime.now() - timedelta(days=retention_days)
    for p in log_dir.glob("*.log"):
        try:
            m = _LOG_NAME_RE.match(p.name)
            if m:
                file_date = datetime.strptime(m.group(1), "%Y%m%d")
            else:
                file_date = datetime.fromtimestamp(p.stat().st_mtime)
            if file_date < cutoff:
                p.unlink()
        except Exception:
            continue


# ============================================================
# Data
# ============================================================
@dataclass
class FrameBundle:
    raw_u16: Optional[np.ndarray]        # (H,W) uint16
    temp_c_wo_emi: np.ndarray            # (H,W) float64
    energy_u16: Optional[np.ndarray] = None   # (H,W) uint16, real measured radiometric signal
    # As-saved derived values (unified .irdata container only): the
    # radiance/temperature computed at save time with whatever
    # filter+calibration was active then. Not used for live display (that
    # always recomputes from energy_u16 via _bundle_view) -- these are for
    # provenance/inspection, and get refreshed by "Recompute from active
    # calibration" after loading an old recording with a newer calibration.
    radiance: Optional[np.ndarray] = None
    temperature_corrected: Optional[np.ndarray] = None


# ============================================================
# Optris Camera Wrapper (ctypes)
# ============================================================
class OptrisIR:
    def __init__(self, dll_path: str, config_xml: str):
        self.dll_path = dll_path
        self.config_path_str = os.path.abspath(config_xml)
        self.config_path = self.config_path_str.encode("utf-8")

        # Make sure Windows DLL search includes our folder (PyInstaller-friendly)
        try:
            os.add_dll_directory(str(Path(dll_path).parent))
        except Exception:
            pass

        # WinDLL is typically correct for this SDK on Windows
        self.lib = C.WinDLL(dll_path)

        self.connected = False
        self.w_thm = 0
        self.h_thm = 0
        self.thm_buf = None

        self.emissivity = 1.0
        self.transmission = 1.0

        self._has_flag = False
        self._bind_prototypes()

    def _try_get_func(self, name: str):
        try:
            return getattr(self.lib, name)
        except AttributeError:
            return None

    def _bind_prototypes(self):
        self.lib.evo_irimager_usb_init.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p]
        self.lib.evo_irimager_usb_init.restype = C.c_int

        self.lib.evo_irimager_terminate.argtypes = []
        self.lib.evo_irimager_terminate.restype = None

        self.lib.evo_irimager_get_thermal_image_size.argtypes = [C.POINTER(C.c_int), C.POINTER(C.c_int)]
        self.lib.evo_irimager_get_thermal_image_size.restype = None

        self.lib.evo_irimager_set_temperature_range.argtypes = [C.c_int, C.c_int]
        self.lib.evo_irimager_set_temperature_range.restype = None

        # thermal getters (different SDK builds)
        self._thermal_getters = []
        for name in (
            "evo_irimager_get_thermal_image",
            "evo_irimager_get_thermal_image_byref",
            "evo_irimager_get_thermal_image_by_ref",
        ):
            fn = self._try_get_func(name)
            if fn is None:
                continue
            fn.argtypes = [C.POINTER(C.c_int), C.POINTER(C.c_int), C.POINTER(C.c_uint16)]
            fn.restype = C.c_int
            self._thermal_getters.append((name, fn))

        if not self._thermal_getters:
            raise RuntimeError("No thermal getter found in DLL.")

        flag_func = self._try_get_func("evo_irimager_trigger_shutter_flag")
        if flag_func is not None:
            flag_func.argtypes = []
            flag_func.restype = C.c_int
            self._has_flag = True

    def connect(self):
        xml_dir = os.path.dirname(self.config_path_str)
        old_cwd = os.getcwd()

        formats_def = os.path.join(xml_dir, "Formats.def")
        if not os.path.exists(formats_def):
            raise FileNotFoundError(f"Formats.def missing:\n{formats_def}")

        try:
            # Important: XML uses relative paths -> set CWD to XML folder
            os.chdir(xml_dir)

            # IMPORTANT: pass NULL pointers, not b""
            rc = self.lib.evo_irimager_usb_init(self.config_path, None, None)
            if rc != 0:
                raise RuntimeError(f"evo_irimager_usb_init failed rc={rc}")

            w = C.c_int(0)
            h = C.c_int(0)
            self.lib.evo_irimager_get_thermal_image_size(C.byref(w), C.byref(h))
            if w.value <= 0 or h.value <= 0:
                raise RuntimeError(f"invalid thermal size w={w.value} h={h.value}")

            self.w_thm, self.h_thm = w.value, h.value
            n = self.w_thm * self.h_thm
            self.thm_buf = (C.c_uint16 * n)()
            self.connected = True

            # choose best getter once
            self._best_getter = None
            self._select_best_getter()

        finally:
            os.chdir(old_cwd)

    def _select_best_getter(self):
        """Pick first working getter; prefer non-constant frames."""
        w = C.c_int(self.w_thm)
        h = C.c_int(self.h_thm)
        buf_ptr = C.cast(self.thm_buf, C.POINTER(C.c_uint16))

        best = None
        for name, fn in self._thermal_getters:
            ok = False
            for _ in range(8):
                rc = fn(C.byref(w), C.byref(h), buf_ptr)
                if rc != 0:
                    break
                raw = self._buffer_to_numpy()
                if np.unique(raw).size > 1:
                    best = (name, fn)
                    ok = True
                    break
                time.sleep(0.02)
            if ok:
                break

            if best is None and rc == 0:
                best = (name, fn)

        if best is None:
            raise RuntimeError("All thermal getters failed.")
        self._best_getter = best

    def terminate(self):
        if self.connected:
            try:
                self.lib.evo_irimager_terminate()
            finally:
                self.connected = False

    def set_temperature_range(self, tmin: int, tmax: int):
        self.lib.evo_irimager_set_temperature_range(int(tmin), int(tmax))

    def trigger_shutter_flag(self):
        if not self.connected:
            raise RuntimeError("not connected")
        if not self._has_flag:
            raise RuntimeError("trigger_shutter_flag not available in this DLL")
        rc = self.lib.evo_irimager_trigger_shutter_flag()
        if rc != 0:
            raise RuntimeError(f"trigger_shutter_flag failed rc={rc}")

    def _buffer_to_numpy(self) -> np.ndarray:
        n = self.w_thm * self.h_thm
        arr = np.ctypeslib.as_array(self.thm_buf, shape=(n,)).reshape((self.h_thm, self.w_thm))
        return arr.copy()

    def get_thermal_raw_u16(self) -> np.ndarray:
        if not self.connected:
            raise RuntimeError("not connected")

        w = C.c_int(self.w_thm)
        h = C.c_int(self.h_thm)
        buf_ptr = C.cast(self.thm_buf, C.POINTER(C.c_uint16))

        name, fn = self._best_getter
        rc = fn(C.byref(w), C.byref(h), buf_ptr)
        if rc != 0:
            raise RuntimeError(f"{name} failed rc={rc}")

        return self._buffer_to_numpy()

    @staticmethod
    def raw_to_celsius_wo_emi(raw_u16: np.ndarray) -> np.ndarray:
        # matches your MATLAB: 0.1*(raw-1000)
        return 0.1 * (raw_u16.astype(np.float64) - 1000.0)

    def capture_one(self) -> FrameBundle:
        raw = self.get_thermal_raw_u16()
        temp_c_wo = self.raw_to_celsius_wo_emi(raw)
        return FrameBundle(raw_u16=raw, temp_c_wo_emi=temp_c_wo)


# ============================================================
# Matplotlib image widget (toolbar + ROI + cursor readout)
# ============================================================
class MplImageWidget(QtWidgets.QWidget):
    roiChanged = QtCore.Signal(object)  # (x0,y0,x1,y1) or None
    cursorValue = QtCore.Signal(object) # dict: {x,y,val,raw}

    def __init__(self, parent=None):
        super().__init__(parent)

        self.fig = Figure(constrained_layout=True)
        self.canvas = FigureCanvas(self.fig)
        self.toolbar = NavigationToolbar(self.canvas, self)

        # layout
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.toolbar)
        v.addWidget(self.canvas)

        # axes
        self.ax = self.fig.add_subplot(111)
        self.ax.set_axis_off()

        self.im = None
        self.cbar = None

        self._data = None
        self._raw = None
        self._cmap = "turbo"
        self._vmin = None
        self._vmax = None

        # ROI selector (created once; only rebuilt if the axes get cleared)
        self._selector = None
        self._make_selector()

        # cursor readout
        self._cid_move = self.canvas.mpl_connect("motion_notify_event", self._on_mouse_move)

    def _make_selector(self):
        self._selector = RectangleSelector(
            self.ax, self._on_select,
            useblit=True,
            button=[1],  # left click
            interactive=True
        )
        self._selector.set_active(True)

    def set_cmap(self, cmap: str):
        self._cmap = cmap
        if self.im is not None:
            self.im.set_cmap(cmap)
            self.canvas.draw_idle()

    def set_scale(self, vmin: Optional[float], vmax: Optional[float]):
        self._vmin = vmin
        self._vmax = vmax
        if self.im is not None and vmin is not None and vmax is not None:
            self.im.set_clim(vmin, vmax)
            self.canvas.draw_idle()

    def clear_roi(self):
        # RectangleSelector has no "clear": hide its artists and redraw.
        try:
            self._selector.set_visible(False)
        except Exception:
            pass
        self.canvas.draw_idle()
        self.roiChanged.emit(None)

    def show_roi_rect(self, roi: Optional[Tuple[int, int, int, int]]):
        """Programmatically draw (or hide) the selector rectangle, e.g. when
        a ROI is picked from the saved ROI list rather than dragged by hand."""
        if roi is None:
            self.clear_roi()
            return
        x0, y0, x1, y1 = roi
        try:
            self._selector.extents = (x0, x1, y0, y1)
            self._selector.set_visible(True)
        except Exception:
            pass
        self.canvas.draw_idle()

    def set_image(self, data2d: np.ndarray, raw_u16: Optional[np.ndarray], label: str,
                  vmin: Optional[float], vmax: Optional[float], cmap: str):
        self._data = data2d
        self._raw = raw_u16
        self._cmap = cmap
        self._vmin = vmin
        self._vmax = vmax

        # First time: create imshow + colorbar once
        if self.im is None:
            self.ax.clear()
            self.ax.set_axis_off()

            self.im = self.ax.imshow(
                data2d, cmap=cmap, vmin=vmin, vmax=vmax, origin="upper"
            )

            # Create ONE persistent colorbar
            self.cbar = self.fig.colorbar(self.im, ax=self.ax, fraction=0.046, pad=0.04)
            self.cbar.set_label(label)

            # ax.clear() above wiped out the selector's artists -> rebuild it once.
            self._make_selector()

        else:
            # Update existing image (fast, no new axes)
            self.im.set_data(data2d)
            self.im.set_cmap(cmap)

            if vmin is not None and vmax is not None:
                self.im.set_clim(vmin, vmax)

            # Update colorbar label + ticks
            if self.cbar is not None:
                self.cbar.set_label(label)
                self.cbar.update_normal(self.im)

        self.canvas.draw_idle()

    def _on_select(self, eclick, erelease):
        if self._data is None:
            self.roiChanged.emit(None)
            return
        if eclick.xdata is None or erelease.xdata is None:
            self.roiChanged.emit(None)
            return

        x0 = int(np.floor(min(eclick.xdata, erelease.xdata)))
        x1 = int(np.ceil(max(eclick.xdata, erelease.xdata)))
        y0 = int(np.floor(min(eclick.ydata, erelease.ydata)))
        y1 = int(np.ceil(max(eclick.ydata, erelease.ydata)))

        h, w = self._data.shape
        x0 = int(np.clip(x0, 0, w - 1))
        x1 = int(np.clip(x1, 0, w))
        y0 = int(np.clip(y0, 0, h - 1))
        y1 = int(np.clip(y1, 0, h))

        if abs(x1 - x0) < 2 or abs(y1 - y0) < 2:
            self.roiChanged.emit(None)
            return

        self.roiChanged.emit((x0, y0, x1, y1))

    def _on_mouse_move(self, event):
        if self._data is None:
            return
        if event.xdata is None or event.ydata is None:
            return

        x = int(round(event.xdata))
        y = int(round(event.ydata))
        h, w = self._data.shape
        if x < 0 or x >= w or y < 0 or y >= h:
            return

        val = float(self._data[y, x])
        raw = None
        if self._raw is not None:
            raw = int(self._raw[y, x])

        self.cursorValue.emit({"x": x, "y": y, "val": val, "raw": raw})


# ============================================================
# ROI list dialog
# ============================================================
class RoiListDialog(QtWidgets.QDialog):
    """Manage saved ROIs: select/rename/delete, and compute per-ROI
    emissivity. Each row picks its own method (TC/Planck vs blackbody
    radiance) independently -- it no longer follows the app's current
    display mode."""

    COLS = ("Name", "Coords", "Mean Temp (C)", "Mean Radiance", "eps", "Method", "Reference", "")
    METHODS = ("TC/Planck", "BB radiance")

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.mw = main_window
        self.setWindowTitle("ROI list")
        self.resize(940, 400)

        layout = QtWidgets.QVBoxLayout(self)

        info = QtWidgets.QLabel(
            "Pick a method per row to compute its emissivity (ε), and set that "
            "row's own <b>Reference</b> value: <b>TC/Planck</b> compares against a "
            "thermocouple temperature (°C); <b>BB radiance</b> divides by a known "
            "blackbody radiance. Each row keeps its own reference, independent of "
            "the Emissivity tools dialog. Click <b>Refresh</b> after changes.")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.table = QtWidgets.QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        # Method/Reference (combo + spin box) and the trailing Select/Delete
        # actions column need to fit their actual widget, not share the
        # stretch evenly -- that was clipping the button labels
        # ("Select"/"Delete" -> "elec"/"elet").
        header.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(6, QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(7, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeaderItem(4).setToolTip(
            "Emissivity computed with this row's selected method and reference value")
        self.table.horizontalHeaderItem(5).setToolTip(
            "TC/Planck: needs a thermocouple reading, no calibration required for a "
            "broadband filter (mono filters need one built first).\n"
            "BB radiance: needs a known blackbody radiance value.")
        self.table.horizontalHeaderItem(6).setToolTip(
            "This row's own reference value -- a thermocouple temperature (°C) for "
            "TC/Planck, or a blackbody radiance for BB radiance. Independent per row.")
        layout.addWidget(self.table)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_refresh.setToolTip("Recompute mean temperature/radiance and ε for every row")
        self.btn_refresh.clicked.connect(self.refresh_all)
        btn_row.addWidget(self.btn_refresh)
        btn_row.addStretch(1)
        btn_close = QtWidgets.QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        self.rebuild_rows()

    def rebuild_rows(self):
        self.table.setRowCount(0)
        for i, entry in enumerate(self.mw.roi_list):
            self._add_row(i, entry)

    def _default_method(self) -> str:
        return "TC/Planck" if self.mw.mode == "Temperature" else "BB radiance"

    def _configure_ref_spin(self, spin: QtWidgets.QDoubleSpinBox, entry: dict):
        """Show/edit whichever of the row's two stored reference values
        matches its current method -- both are kept independently per row so
        switching a row's method back and forth doesn't lose either one."""
        spin.blockSignals(True)
        if entry["method"] == "TC/Planck":
            spin.setRange(-50.0, 3000.0)
            spin.setDecimals(1)
            spin.setSuffix(" °C")
            spin.setValue(entry["tc_temp"])
        else:
            spin.setRange(0.0, 1e25)
            spin.setDecimals(6)
            spin.setSuffix("")
            spin.setValue(entry["bb_radiance"])
        spin.blockSignals(False)

    def _on_method_changed(self, entry: dict, method: str, spin: QtWidgets.QDoubleSpinBox):
        entry["method"] = method
        self._configure_ref_spin(spin, entry)

    def _store_ref_value(self, entry: dict, value: float):
        if entry["method"] == "TC/Planck":
            entry["tc_temp"] = value
        else:
            entry["bb_radiance"] = value

    def _add_row(self, i: int, entry: dict):
        self.table.insertRow(i)

        self.table.setItem(i, 0, QtWidgets.QTableWidgetItem(entry["name"]))

        x0, y0, x1, y1 = entry["coords"]
        coords_item = QtWidgets.QTableWidgetItem(f"x[{x0}:{x1}] y[{y0}:{y1}]")
        coords_item.setFlags(coords_item.flags() & ~QtCore.Qt.ItemIsEditable)
        self.table.setItem(i, 1, coords_item)

        for col in (2, 3, 4):
            it = QtWidgets.QTableWidgetItem("")
            it.setFlags(it.flags() & ~QtCore.Qt.ItemIsEditable)
            self.table.setItem(i, col, it)

        entry.setdefault("method", self._default_method())
        entry.setdefault("tc_temp", float(self.mw.spin_tc.value()))
        entry.setdefault("bb_radiance", float(self.mw.spin_bb_rad.value()))

        ref_spin = QtWidgets.QDoubleSpinBox()
        self._configure_ref_spin(ref_spin, entry)
        ref_spin.valueChanged.connect(lambda value, e=entry: self._store_ref_value(e, value))
        self.table.setCellWidget(i, 6, ref_spin)

        combo = QtWidgets.QComboBox()
        combo.addItems(self.METHODS)
        combo.setCurrentText(entry["method"])
        combo.currentTextChanged.connect(
            lambda text, e=entry, spin=ref_spin: self._on_method_changed(e, text, spin))
        self.table.setCellWidget(i, 5, combo)

        actions = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(actions)
        h.setContentsMargins(0, 0, 0, 0)
        btn_select = QtWidgets.QPushButton("Select")
        btn_delete = QtWidgets.QPushButton("Delete")
        h.addWidget(btn_select)
        h.addWidget(btn_delete)
        self.table.setCellWidget(i, 7, actions)

        btn_select.clicked.connect(lambda _, idx=i: self.select_roi(idx))
        btn_delete.clicked.connect(lambda _, idx=i: self.delete_roi(idx))

    def select_roi(self, idx: int):
        entry = self.mw.roi_list[idx]
        coords = entry["coords"]
        self.mw.roi = coords
        x0, y0, x1, y1 = coords
        self.mw.lbl_roi.setText(f"ROI: x[{x0}:{x1}] y[{y0}:{y1}] ({entry['name']})")
        self.mw.img_widget.show_roi_rect(coords)
        self.mw.refresh_display()
        self.mw._log(f"Active ROI set from list: {entry['name']}")

    def delete_roi(self, idx: int):
        entry = self.mw.roi_list.pop(idx)
        self.mw._log(f"Removed {entry['name']} from ROI list")
        self.rebuild_rows()

    def refresh_all(self):
        bundle = self.mw._current_bundle()
        if bundle is None:
            self.mw._log("ROI list: no frame to measure")
            return
        temp_c, rad = self.mw._bundle_view(bundle)
        mono_uncalibrated = (
            self.mw.active_filter.kind == "mono"
            and not getattr(self.mw.calibrations.get(self.mw.active_filter.name), "valid", False)
        )
        for i, entry in enumerate(self.mw.roi_list):
            entry["name"] = self.table.item(i, 0).text() or entry["name"]
            coords = entry["coords"]
            method = entry.get("method", self._default_method())

            mean_t = float(np.nanmean(self.mw._roi_slice(temp_c, coords)))
            mean_r = float(np.nanmean(self.mw._roi_slice(rad, coords)))
            if method == "TC/Planck":
                eps = self.mw._emissivity_tc(bundle, coords, tc_temp_c=entry.get("tc_temp"))
            else:
                eps = self.mw._emissivity_bb(bundle, coords, bb_radiance=entry.get("bb_radiance"))

            self.table.item(i, 2).setText(f"{mean_t:.2f}")
            self.table.item(i, 3).setText(f"{mean_r:.6e}")
            if np.isnan(eps):
                reason = " (needs calibration)" if mono_uncalibrated else ""
                self.table.item(i, 4).setText(f"n/a{reason}")
            else:
                self.table.item(i, 4).setText(f"{eps:.6f}")
        self.mw._log("ROI list refreshed")


class NewFilterDialog(QtWidgets.QDialog):
    """Define a new physical filter: broadband (existing band-integrated
    model) or mono/narrowband (single wavelength, Planck-inversion temperature)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New filter")
        form = QtWidgets.QFormLayout(self)

        self.ed_name = QtWidgets.QLineEdit()
        self.combo_kind = QtWidgets.QComboBox()
        self.combo_kind.addItems(["broadband", "mono"])

        self.spin_lambda1 = QtWidgets.QDoubleSpinBox()
        self.spin_lambda1.setRange(0.1, 20.0)
        self.spin_lambda1.setDecimals(2)
        self.spin_lambda1.setValue(7.5)

        self.spin_lambda2 = QtWidgets.QDoubleSpinBox()
        self.spin_lambda2.setRange(0.1, 20.0)
        self.spin_lambda2.setDecimals(2)
        self.spin_lambda2.setValue(13.0)

        self.spin_wavelength = QtWidgets.QDoubleSpinBox()
        self.spin_wavelength.setRange(0.1, 20.0)
        self.spin_wavelength.setDecimals(3)
        self.spin_wavelength.setValue(3.9)

        form.addRow("Name", self.ed_name)
        form.addRow("Kind", self.combo_kind)
        form.addRow("Band lambda1 (µm)", self.spin_lambda1)
        form.addRow("Band lambda2 (µm)", self.spin_lambda2)
        form.addRow("Mono wavelength (µm)", self.spin_wavelength)

        self.combo_kind.currentTextChanged.connect(self._update_enabled)
        self._update_enabled()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _update_enabled(self):
        mono = self.combo_kind.currentText() == "mono"
        self.spin_wavelength.setEnabled(mono)
        self.spin_lambda1.setEnabled(not mono)
        self.spin_lambda2.setEnabled(not mono)

    def filter_def(self) -> "FilterDef":
        kind = self.combo_kind.currentText()
        return FilterDef(
            name=self.ed_name.text().strip(),
            kind=kind,
            lambda1_um=self.spin_lambda1.value(),
            lambda2_um=self.spin_lambda2.value(),
            wavelength_um=self.spin_wavelength.value() if kind == "mono" else None,
        )


# ============================================================
# Main GUI
# ============================================================
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, cam: OptrisIR):
        super().__init__()
        self.log_path = log_file_path()
        self.cam = cam

        self.setWindowTitle("OptrisIR: ESCA")
        if ICON_PATH.exists():
            self.setWindowIcon(QtGui.QIcon(str(ICON_PATH)))

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.on_tick)

        # state
        self.mode = "Temperature"  # or Radiance
        self._current_theme = "Light"
        self.palette = "turbo"     # matplotlib cmap name
        self.scale_auto = True
        self.scale_min = 0.0
        self.scale_max = 1.0
        self.live_enabled = False
        self.recording = False
        self.frames: list[FrameBundle] = []
        self.current_index = 0
        self.last_bundle: Optional[FrameBundle] = None
        self.roi: Optional[Tuple[int, int, int, int]] = None
        self.roi_list: list[dict] = []                       # saved ROIs: {"name": str, "coords": (x0,y0,x1,y1)}
        self.calibration_root = app_roaming_dir()             # persisted filters/calibrations live here
        self._calibration_serial = "unknown"
        self.filters: list[FilterDef] = [DEFAULT_BROADBAND_FILTER]
        self.active_filter: FilterDef = DEFAULT_BROADBAND_FILTER
        self.calibrations: dict[str, EnergyRadianceCalibration] = {}  # keyed by filter name
        self._cal_points: list[tuple[float, float]] = []     # (mean_energy_counts, T_degC)

        # Apply the palette *before* building any widgets: matplotlib's
        # NavigationToolbar2QT (built inside _build_ui -> MplImageWidget)
        # bakes its icons once at construction time based on whatever
        # palette is ambient right then -- if that happens before the real
        # theme is applied, its icons come out wrong (see apply_theme /
        # _refresh_mpl_toolbar_icons for the runtime-switch half of this fix).
        QtWidgets.QApplication.instance().setPalette(self._make_palette("Light"))

        # build UI
        self._build_menu()
        self._build_ui()
        self._build_hotkeys()
        self._build_status_indicators()
        self._reload_filters_for_active_camera()
        self._set_connected(False)
        self.apply_theme("Light")

        self.statusBar().showMessage("Ready")


    # ---------------- Menus ----------------
    def _build_menu(self):
        mb = self.menuBar()

        # Actions stored on self so they can be reused both in menus and in
        # the compact toolbar (a QAction can live in several containers at
        # once and stays in sync).
        file_menu = mb.addMenu("File")
        self.act_open_h5 = QtGui.QAction("Open .h5...", self)
        self.act_save_h5 = QtGui.QAction("Save .h5...", self)
        self.act_export_avi = QtGui.QAction("Export AVI...", self)
        self.act_save_csv_temp = QtGui.QAction("Save CSV (Temp corrected)...", self)
        self.act_save_csv_raw = QtGui.QAction("Save CSV (RAW u16)...", self)
        self.act_save_csv_wo = QtGui.QAction("Save CSV (Temp woEmi)...", self)
        self.act_save_csv_energy = QtGui.QAction("Save CSV (Energy)...", self)
        self.act_save_tiff = QtGui.QAction("Save TIFF (single frame)...", self)
        self.act_save_irdata = QtGui.QAction("Save unified dataset (.irdata)...", self)
        self.act_open_irdata = QtGui.QAction("Open unified dataset (.irdata)...", self)
        self.act_recompute = QtGui.QAction("Recompute from active calibration", self)
        act_exit = QtGui.QAction("Exit", self)

        file_menu.addAction(self.act_open_h5)
        file_menu.addAction(self.act_save_h5)
        file_menu.addSeparator()
        file_menu.addAction(self.act_open_irdata)
        file_menu.addAction(self.act_save_irdata)
        file_menu.addAction(self.act_recompute)
        file_menu.addSeparator()
        file_menu.addAction(self.act_save_csv_temp)
        file_menu.addAction(self.act_save_csv_raw)
        file_menu.addAction(self.act_save_csv_wo)
        file_menu.addAction(self.act_save_csv_energy)
        file_menu.addAction(self.act_save_tiff)
        file_menu.addSeparator()
        file_menu.addAction(self.act_export_avi)
        file_menu.addSeparator()
        file_menu.addAction(act_exit)

        self.act_open_h5.triggered.connect(self.open_h5)
        self.act_save_h5.triggered.connect(self.save_h5)
        self.act_open_irdata.triggered.connect(self.open_irdata)
        self.act_save_irdata.triggered.connect(self.save_irdata)
        self.act_recompute.triggered.connect(self.recompute_from_active_calibration)
        self.act_export_avi.triggered.connect(self.export_avi)
        self.act_save_csv_temp.triggered.connect(self.save_csv_temp)
        self.act_save_csv_raw.triggered.connect(self.save_csv_raw)
        self.act_save_csv_wo.triggered.connect(self.save_csv_temp_wo)
        self.act_save_csv_energy.triggered.connect(self.save_csv_energy)
        self.act_save_tiff.triggered.connect(self.save_tiff_single)
        act_exit.triggered.connect(self.close)

        cam_menu = mb.addMenu("Camera")

        # Instrument selector -- embedded directly in the Camera menu, just
        # above Connect, replacing the old always-visible sidebar
        # "Connection" box. Populated from Califiles_SN* folders.
        instrument_widget = QtWidgets.QWidget()
        instrument_layout = QtWidgets.QHBoxLayout(instrument_widget)
        instrument_layout.setContentsMargins(10, 4, 10, 4)
        instrument_layout.addWidget(QtWidgets.QLabel("Instrument:"))
        self.combo_serial = QtWidgets.QComboBox()
        self.combo_serial.setMinimumWidth(140)
        instrument_layout.addWidget(self.combo_serial)
        act_instrument = QtWidgets.QWidgetAction(cam_menu)
        act_instrument.setDefaultWidget(instrument_widget)
        cam_menu.addAction(act_instrument)

        self.act_detect = QtGui.QAction("Detect instrument", self)
        self.act_detect.setStatusTip(
            "Auto-detect the attached camera's serial and, if its calibration "
            "isn't installed yet, offer to download it")
        cam_menu.addAction(self.act_detect)
        self.act_detect.triggered.connect(self.detect_instrument)
        cam_menu.addSeparator()

        self.act_connect = QtGui.QAction("Connect", self)
        self.act_disconnect = QtGui.QAction("Disconnect", self)
        self.act_capture = QtGui.QAction("Capture", self)
        self.act_live = QtGui.QAction("Start/Stop Live", self)
        self.act_record = QtGui.QAction("Record toggle", self)

        cam_menu.addAction(self.act_connect)
        cam_menu.addAction(self.act_disconnect)
        cam_menu.addSeparator()
        cam_menu.addAction(self.act_capture)
        cam_menu.addAction(self.act_live)
        cam_menu.addAction(self.act_record)

        self._refresh_camera_list()
        self.act_connect.triggered.connect(self.connect_camera)
        self.act_disconnect.triggered.connect(self.disconnect_camera)
        self.act_capture.triggered.connect(self.capture)
        self.act_live.triggered.connect(self.toggle_live)
        self.act_record.triggered.connect(self.toggle_record)

        tools_menu = mb.addMenu("Tools")
        act_open_emissivity = QtGui.QAction("Emissivity tools...", self)
        act_open_calibration = QtGui.QAction("Calibration manager...", self)
        tools_menu.addAction(act_open_emissivity)
        tools_menu.addAction(act_open_calibration)
        act_open_emissivity.triggered.connect(self.open_emissivity_dialog)
        act_open_calibration.triggered.connect(self.open_calibration_manager)

        view_menu = mb.addMenu("View")
        act_clear_roi = QtGui.QAction("Clear ROI", self)
        act_roi_list = QtGui.QAction("ROI list...", self)
        act_auto_scale = QtGui.QAction("Auto scale", self)
        act_freeze = QtGui.QAction("Freeze scale from frame", self)
        act_light = QtGui.QAction("Light mode", self, checkable=True)
        act_dark = QtGui.QAction("Dark mode", self, checkable=True)
        group = QtGui.QActionGroup(self)
        group.setExclusive(True)
        group.addAction(act_light)
        group.addAction(act_dark)
        act_light.setChecked(True)  # default
        act_light.triggered.connect(lambda: self.apply_theme("Light"))
        act_dark.triggered.connect(lambda: self.apply_theme("Dark"))
        view_menu.addAction(act_light)
        view_menu.addAction(act_dark)

        view_menu.addAction(act_clear_roi)
        view_menu.addAction(act_roi_list)
        view_menu.addAction(act_auto_scale)
        view_menu.addAction(act_freeze)

        act_clear_roi.triggered.connect(self.clear_roi)
        act_roi_list.triggered.connect(self.open_roi_list_dialog)
        act_auto_scale.triggered.connect(lambda: self.chk_auto.setChecked(True))
        act_freeze.triggered.connect(self.freeze_scale_from_frame)

        # =========================
        # Help menu
        # =========================
        help_menu = mb.addMenu("&Help")

        act_manual = QtGui.QAction("&User manual", self)
        act_manual.setShortcut("F1")
        act_manual.setStatusTip("Open the IRCamera Imager UB user procedure")
        act_manual.triggered.connect(self.open_manual)

        act_open_logs = QtGui.QAction("Open &log folder", self)
        act_open_logs.setStatusTip("Open application log directory")
        act_open_logs.triggered.connect(self.open_log_folder)

        act_about = QtGui.QAction("&About", self)
        act_about.triggered.connect(self.show_about)

        help_menu.addAction(act_manual)
        help_menu.addSeparator()
        help_menu.addAction(act_open_logs)
        help_menu.addSeparator()
        help_menu.addAction(act_about)

        # QSS border-radius on a QMenu only draws a rounded rect on top of a
        # still-square top-level window unless it can be truly transparent
        # outside that rect -- this is what actually clips the corners.
        for menu in mb.findChildren(QtWidgets.QMenu):
            menu.setAttribute(QtCore.Qt.WA_TranslucentBackground)

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)

        root = QtWidgets.QGridLayout(central)
        root.setColumnStretch(0, 3)
        root.setColumnStretch(1, 2)

        # LEFT: Matplotlib image + toolbar
        self.img_widget = MplImageWidget()
        self.img_widget.roiChanged.connect(self.on_roi_changed)
        self.img_widget.cursorValue.connect(self.on_cursor_value)

        # Make LEFT scrollable (as requested)
        left_scroll = QtWidgets.QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setWidget(self.img_widget)
        root.addWidget(left_scroll, 0, 0, 1, 1)

        # slider
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setMinimum(0)
        self.slider.setMaximum(0)
        self.slider.valueChanged.connect(self.on_slider)
        root.addWidget(self.slider, 1, 0, 1, 1)

        # RIGHT panel: controls (also scrollable for small screens)
        right_scroll = QtWidgets.QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_container = QtWidgets.QWidget()
        right_scroll.setWidget(right_container)
        right = QtWidgets.QVBoxLayout(right_container)
        root.addWidget(right_scroll, 0, 1, 2, 1)

        # Connection is now handled via the Camera menu's instrument
        # selector + Connect/Disconnect actions (see _build_menu), and
        # connected/recording status via small status-bar indicators (see
        # _build_status_indicators) -- no sidebar box for it anymore.

        # Parameters
        param_box = QtWidgets.QGroupBox("Parameters")
        form = QtWidgets.QFormLayout(param_box)

        self.spin_eps = QtWidgets.QDoubleSpinBox()
        self.spin_eps.setRange(0.0, 1.0)
        self.spin_eps.setDecimals(3)
        self.spin_eps.setSingleStep(0.01)
        self.spin_eps.setValue(1.0)

        self.spin_tau = QtWidgets.QDoubleSpinBox()
        self.spin_tau.setRange(0.0, 1.0)
        self.spin_tau.setDecimals(3)
        self.spin_tau.setSingleStep(0.01)
        self.spin_tau.setValue(1.0)

        self.combo_range = QtWidgets.QComboBox()
        self.combo_range.addItems(["(-20, 100)", "(0, 250)", "(150, 900)"])
        self.combo_range.setCurrentText("(0, 250)")

        self.combo_mode = QtWidgets.QComboBox()
        self.combo_mode.addItems(["Temperature", "Radiance", "Energy"])
        self.combo_mode.setCurrentText("Temperature")

        # Matplotlib colormaps (working)
        self.combo_palette = QtWidgets.QComboBox()
        self.combo_palette.addItems([
            "turbo", "inferno", "magma", "plasma", "viridis",
            "jet", "hot", "gray"
        ])
        self.combo_palette.setCurrentText("turbo")

        # Active filter quick-select (full filter management lives in the
        # Calibration manager dialog -- Tools menu).
        self.combo_filter = QtWidgets.QComboBox()

        form.addRow("Emissivity", self.spin_eps)
        form.addRow("Transmissivity", self.spin_tau)
        form.addRow("Temp range", self.combo_range)
        form.addRow("Mode", self.combo_mode)
        form.addRow("Palette", self.combo_palette)
        form.addRow("Active filter", self.combo_filter)
        right.addWidget(param_box)

        self.spin_eps.valueChanged.connect(self.on_params_changed)
        self.spin_tau.valueChanged.connect(self.on_params_changed)
        self.combo_mode.currentTextChanged.connect(self.on_mode_changed)
        self.combo_range.currentTextChanged.connect(self.on_range_changed)
        self.combo_palette.currentTextChanged.connect(self.on_palette_changed)
        self.combo_filter.currentTextChanged.connect(self.on_filter_changed)

        # caxis
        scale_box = QtWidgets.QGroupBox("Display scale (caxis)")
        scale_layout = QtWidgets.QGridLayout(scale_box)

        self.chk_auto = QtWidgets.QCheckBox("Auto")
        self.chk_auto.setChecked(True)

        self.spin_cmin = QtWidgets.QDoubleSpinBox()
        self.spin_cmin.setRange(-1e12, 1e12)
        self.spin_cmin.setDecimals(3)
        self.spin_cmin.setValue(0.0)

        self.spin_cmax = QtWidgets.QDoubleSpinBox()
        self.spin_cmax.setRange(-1e12, 1e12)
        self.spin_cmax.setDecimals(3)
        self.spin_cmax.setValue(1.0)

        self.btn_freeze = QtWidgets.QPushButton("Freeze from frame")

        scale_layout.addWidget(self.chk_auto, 0, 0, 1, 2)
        scale_layout.addWidget(QtWidgets.QLabel("Min"), 1, 0)
        scale_layout.addWidget(self.spin_cmin, 1, 1)
        scale_layout.addWidget(QtWidgets.QLabel("Max"), 2, 0)
        scale_layout.addWidget(self.spin_cmax, 2, 1)
        scale_layout.addWidget(self.btn_freeze, 3, 0, 1, 2)

        right.addWidget(scale_box)

        self.chk_auto.toggled.connect(self.on_scale_changed)
        self.spin_cmin.valueChanged.connect(self.on_scale_changed)
        self.spin_cmax.valueChanged.connect(self.on_scale_changed)
        self.btn_freeze.clicked.connect(self.freeze_scale_from_frame)

        self.spin_cmin.setEnabled(False)
        self.spin_cmax.setEnabled(False)

        # Measurements
        meas_box = QtWidgets.QGroupBox("Measurements (Full frame or ROI)")
        meas_form = QtWidgets.QFormLayout(meas_box)
        self.ed_mean_temp = QtWidgets.QLineEdit()
        self.ed_mean_temp.setReadOnly(True)
        self.ed_mean_rad = QtWidgets.QLineEdit()
        self.ed_mean_rad.setReadOnly(True)
        self.ed_mean_energy = QtWidgets.QLineEdit()
        self.ed_mean_energy.setReadOnly(True)
        self.lbl_roi = QtWidgets.QLabel("ROI: none")
        self.btn_clear_roi = QtWidgets.QPushButton("Clear ROI")
        self.btn_clear_roi.clicked.connect(self.clear_roi)
        self.btn_add_roi = QtWidgets.QPushButton("Add ROI to list")
        self.btn_add_roi.clicked.connect(self.add_roi_to_list)
        self.btn_roi_list = QtWidgets.QPushButton("ROI list...")
        self.btn_roi_list.clicked.connect(self.open_roi_list_dialog)

        meas_form.addRow("Mean Temp (°C)", self.ed_mean_temp)
        meas_form.addRow("Mean Radiance", self.ed_mean_rad)
        meas_form.addRow("Mean Energy (counts)", self.ed_mean_energy)
        meas_form.addRow(self.lbl_roi, self.btn_clear_roi)
        meas_form.addRow(self.btn_add_roi, self.btn_roi_list)
        right.addWidget(meas_box)

        right.addStretch(1)

        self._build_toolbar()
        self._build_emissivity_dialog()
        self._build_calibration_dialog()

        self._log("App started")
        self._log(f"Log file: {self.log_path}")

    def _build_toolbar(self):
        """Compact icon toolbar replacing the old always-visible Actions box.
        Live/Capture/Record stay one click away; the many save/open formats
        collapse into two dropdown icon-buttons."""
        tb = QtWidgets.QToolBar("Main")
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        tb.setIconSize(QtCore.QSize(18, 18))
        self.addToolBar(tb)

        tb.addAction(self.act_live)
        tb.addAction(self.act_capture)
        tb.addAction(self.act_record)
        tb.addSeparator()

        self.tool_btn_save = QtWidgets.QToolButton()
        self.tool_btn_save.setToolTip("Save...")
        self.tool_btn_save.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        self.tool_btn_save.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu_save = QtWidgets.QMenu(self.tool_btn_save)
        menu_save.addAction(self.act_save_h5)
        menu_save.addAction(self.act_save_irdata)
        menu_save.addSeparator()
        menu_save.addAction(self.act_save_csv_temp)
        menu_save.addAction(self.act_save_csv_raw)
        menu_save.addAction(self.act_save_csv_wo)
        menu_save.addAction(self.act_save_csv_energy)
        menu_save.addAction(self.act_save_tiff)
        menu_save.addSeparator()
        menu_save.addAction(self.act_export_avi)
        menu_save.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.tool_btn_save.setMenu(menu_save)
        tb.addWidget(self.tool_btn_save)

        self.tool_btn_open = QtWidgets.QToolButton()
        self.tool_btn_open.setToolTip("Open...")
        self.tool_btn_open.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        self.tool_btn_open.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu_open = QtWidgets.QMenu(self.tool_btn_open)
        menu_open.addAction(self.act_open_h5)
        menu_open.addAction(self.act_open_irdata)
        menu_open.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.tool_btn_open.setMenu(menu_open)
        tb.addWidget(self.tool_btn_open)

        tb.addAction(self.act_recompute)
        self._refresh_toolbar_icons()

    def _icon_colors(self) -> Tuple[QtGui.QColor, QtGui.QColor]:
        """(glyph color, record color) for the current theme -- Basel uses
        anthracite/near-white as the primary icon color per theme (mint is
        reserved for hover/pressed/selected backgrounds, not resting glyphs),
        and a theme-specific red shade for the record dot."""
        dark = getattr(self, "_current_theme", "Light") == "Dark"
        glyph = QtGui.QColor(TEXT_DARK if dark else TEXT_LIGHT)
        record = QtGui.QColor(RED_DARK if dark else RED_LIGHT)
        return glyph, record

    def _refresh_toolbar_icons(self):
        glyph, record_color = self._icon_colors()
        self.act_live.setIcon(self._make_icon("play", glyph))
        self.act_capture.setIcon(self._make_icon("capture", glyph))
        self.act_record.setIcon(self._make_icon("record", record_color))
        self.act_recompute.setIcon(self._make_icon("refresh", glyph))
        self.tool_btn_save.setIcon(self._make_icon("save", glyph))
        self.tool_btn_open.setIcon(self._make_icon("open", glyph))

    def _make_icon(self, kind: str, color: QtGui.QColor) -> QtGui.QIcon:
        """Small custom flat vector icons (drawn, not OS stock icons) so the
        toolbar reads as one consistent set instead of a mix of native
        chrome. Drawn at 2x the 18px toolbar icon size for crisp
        downscaling. 'capture' echoes the app mark's ring+dot motif;
        'refresh' echoes it too via a broken-ring arrow."""
        S = 32
        pix = QtGui.QPixmap(S, S)
        pix.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pix)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        accent = color

        if kind == "record":
            p.setBrush(accent)
            p.setPen(QtCore.Qt.NoPen)
            p.drawEllipse(2, 2, S - 4, S - 4)

        elif kind == "play":
            p.setBrush(accent)
            p.setPen(QtCore.Qt.NoPen)
            tri = QtGui.QPolygonF([
                QtCore.QPointF(S * 0.28, S * 0.18),
                QtCore.QPointF(S * 0.28, S * 0.82),
                QtCore.QPointF(S * 0.82, S * 0.5),
            ])
            p.drawPolygon(tri)

        elif kind == "capture":
            pen = QtGui.QPen(accent, S * 0.11)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.NoBrush)
            m = S * 0.16
            p.drawEllipse(QtCore.QRectF(m, m, S - 2 * m, S - 2 * m))
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(accent)
            r = S * 0.16
            p.drawEllipse(QtCore.QPointF(S / 2, S / 2), r, r)

        elif kind == "save":
            pen = QtGui.QPen(accent, S * 0.11)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            pen.setJoinStyle(QtCore.Qt.RoundJoin)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(S * 0.5, S * 0.16), QtCore.QPointF(S * 0.5, S * 0.6))
            arrow = QtGui.QPolygonF([
                QtCore.QPointF(S * 0.32, S * 0.42),
                QtCore.QPointF(S * 0.5, S * 0.62),
                QtCore.QPointF(S * 0.68, S * 0.42),
            ])
            p.drawPolyline(arrow)
            p.drawLine(QtCore.QPointF(S * 0.22, S * 0.82), QtCore.QPointF(S * 0.78, S * 0.82))

        elif kind == "open":
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(accent)
            tab = QtGui.QPainterPath()
            tab.addRoundedRect(QtCore.QRectF(S * 0.14, S * 0.24, S * 0.32, S * 0.14), 2, 2)
            body = QtGui.QPainterPath()
            body.addRoundedRect(QtCore.QRectF(S * 0.14, S * 0.36, S * 0.72, S * 0.44), 4, 4)
            p.drawPath(tab.united(body))

        elif kind == "refresh":
            pen = QtGui.QPen(accent, S * 0.11)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.NoBrush)
            rect = QtCore.QRectF(S * 0.18, S * 0.18, S * 0.64, S * 0.64)
            p.drawArc(rect, 40 * 16, 260 * 16)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(accent)
            head = QtGui.QPolygonF([
                QtCore.QPointF(S * 0.80, S * 0.16),
                QtCore.QPointF(S * 0.94, S * 0.30),
                QtCore.QPointF(S * 0.74, S * 0.36),
            ])
            p.drawPolygon(head)

        p.end()
        return QtGui.QIcon(pix)

    def _build_emissivity_dialog(self):
        """Emissivity tools, moved out of the sidebar into a non-modal popup
        (Tools menu) -- non-modal so the live image/ROI stay usable while
        it's open."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Emissivity tools")
        emi_layout = QtWidgets.QGridLayout(dlg)

        self.spin_tc = QtWidgets.QDoubleSpinBox()
        self.spin_tc.setRange(-50.0, 2000.0)
        self.spin_tc.setValue(25.0)
        self.spin_tc.setDecimals(1)

        # label carries the active filter's band; set in _update_cal_status_label
        self.btn_planck = QtWidgets.QPushButton("Compute emissivity (Planck)")
        self.ed_emi_planck = QtWidgets.QLineEdit()
        self.ed_emi_planck.setReadOnly(True)

        self.spin_bb_rad = QtWidgets.QDoubleSpinBox()
        self.spin_bb_rad.setRange(0.0, 1e25)
        self.spin_bb_rad.setDecimals(6)
        self.spin_bb_rad.setValue(0.0)

        self.spin_bb_source_T = QtWidgets.QDoubleSpinBox()
        self.spin_bb_source_T.setRange(-50.0, 2000.0)
        self.spin_bb_source_T.setValue(25.0)
        self.spin_bb_source_T.setDecimals(1)
        self.btn_bb_from_T = QtWidgets.QPushButton("Fill BB radiance from T (active filter)")

        self.btn_bb = QtWidgets.QPushButton("Compute emissivity (Blackbody radiance input)")
        self.ed_emi_bb = QtWidgets.QLineEdit()
        self.ed_emi_bb.setReadOnly(True)

        emi_layout.addWidget(QtWidgets.QLabel("TC Temp (°C):"), 0, 0)
        emi_layout.addWidget(self.spin_tc, 0, 1)
        emi_layout.addWidget(self.btn_planck, 1, 0, 1, 2)
        emi_layout.addWidget(QtWidgets.QLabel("ε (Planck):"), 2, 0)
        emi_layout.addWidget(self.ed_emi_planck, 2, 1)
        emi_layout.addWidget(QtWidgets.QLabel("BB source Temp (°C):"), 3, 0)
        emi_layout.addWidget(self.spin_bb_source_T, 3, 1)
        emi_layout.addWidget(self.btn_bb_from_T, 4, 0, 1, 2)
        emi_layout.addWidget(QtWidgets.QLabel("BB radiance:"), 5, 0)
        emi_layout.addWidget(self.spin_bb_rad, 5, 1)
        emi_layout.addWidget(self.btn_bb, 6, 0, 1, 2)
        emi_layout.addWidget(QtWidgets.QLabel("ε (BB):"), 7, 0)
        emi_layout.addWidget(self.ed_emi_bb, 7, 1)

        self.btn_planck.clicked.connect(self.compute_emissivity_planck)
        self.btn_bb_from_T.clicked.connect(self.fill_bb_radiance_from_temp)
        self.btn_bb.clicked.connect(self.compute_emissivity_bb)

        self.dlg_emissivity = dlg

    def _build_calibration_dialog(self):
        """Filter/calibration management, moved out of the sidebar into a
        non-modal popup (Tools menu). The active-filter quick-select stays
        inline in Parameters -- this dialog is only for creating filters and
        building/clearing their calibration."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Calibration manager")
        cal_layout = QtWidgets.QGridLayout(dlg)

        self.lbl_calibrating_filter = QtWidgets.QLabel("Calibrating: -")
        self.lbl_calibrating_filter.setWordWrap(True)
        self.btn_new_filter = QtWidgets.QPushButton("New filter...")
        self.btn_delete_filter = QtWidgets.QPushButton("Delete filter")

        self.spin_cal_T = QtWidgets.QDoubleSpinBox()
        self.spin_cal_T.setRange(-50.0, 2000.0)
        self.spin_cal_T.setDecimals(1)
        self.spin_cal_T.setValue(25.0)

        self.btn_cal_grab = QtWidgets.QPushButton("Grab reference @ T (ROI/full)")
        self.btn_cal_build = QtWidgets.QPushButton("Build calibration")
        self.btn_cal_clear = QtWidgets.QPushButton("Clear points")
        self.lbl_cal_pts = QtWidgets.QLabel("Points: 0")
        self.lbl_cal_status = QtWidgets.QLabel("Not calibrated (radiance = fallback)")
        self.lbl_cal_status.setWordWrap(True)

        cal_layout.addWidget(self.lbl_calibrating_filter, 0, 0, 1, 2)
        cal_layout.addWidget(self.btn_new_filter, 1, 0)
        cal_layout.addWidget(self.btn_delete_filter, 1, 1)
        cal_layout.addWidget(QtWidgets.QLabel("BB Temp (degC):"), 2, 0)
        cal_layout.addWidget(self.spin_cal_T, 2, 1)
        cal_layout.addWidget(self.btn_cal_grab, 3, 0, 1, 2)
        cal_layout.addWidget(self.lbl_cal_pts, 4, 0)
        cal_layout.addWidget(self.btn_cal_clear, 4, 1)
        cal_layout.addWidget(self.btn_cal_build, 5, 0, 1, 2)
        cal_layout.addWidget(self.lbl_cal_status, 6, 0, 1, 2)

        self.btn_new_filter.clicked.connect(self.open_new_filter_dialog)
        self.btn_delete_filter.clicked.connect(self.delete_active_filter)
        self.btn_cal_grab.clicked.connect(self.cal_grab_reference)
        self.btn_cal_build.clicked.connect(self.cal_build)
        self.btn_cal_clear.clicked.connect(self.cal_clear)

        self.dlg_calibration = dlg

    def open_emissivity_dialog(self):
        self.dlg_emissivity.show()
        self.dlg_emissivity.raise_()
        self.dlg_emissivity.activateWindow()

    def open_calibration_manager(self):
        self.dlg_calibration.show()
        self.dlg_calibration.raise_()
        self.dlg_calibration.activateWindow()

    def _build_hotkeys(self):
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+K"), self, activated=self.connect_camera)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+D"), self, activated=self.disconnect_camera)
        QtGui.QShortcut(QtGui.QKeySequence("Space"), self, activated=self.toggle_live)
        QtGui.QShortcut(QtGui.QKeySequence("C"), self, activated=self.capture)
        QtGui.QShortcut(QtGui.QKeySequence("R"), self, activated=self.toggle_record)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+S"), self, activated=self.save_h5)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+O"), self, activated=self.open_h5)
        QtGui.QShortcut(QtGui.QKeySequence("E"), self, activated=self.export_avi)
        QtGui.QShortcut(QtGui.QKeySequence("X"), self, activated=self.clear_roi)
        QtGui.QShortcut(QtGui.QKeySequence("F"), self, activated=self.freeze_scale_from_frame)
        QtGui.QShortcut(QtGui.QKeySequence("T"), self, activated=lambda: self.combo_mode.setCurrentText("Temperature"))
        QtGui.QShortcut(QtGui.QKeySequence("G"), self, activated=lambda: self.combo_mode.setCurrentText("Radiance"))

    # ---------------- core helpers ----------------
    def _log(self, msg: str):
        line = f"[{_ts()}] {msg}"
        self.statusBar().showMessage(msg, 4000)

        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _build_status_indicators(self):
        """Small permanent connected/recording indicators in the status bar,
        replacing the old always-visible sidebar lamps."""
        self.lamp_connected = QtWidgets.QLabel("Disconnected")
        self.lamp_recording = QtWidgets.QLabel("Not Recording")
        for lamp in (self.lamp_connected, self.lamp_recording):
            lamp.setAlignment(QtCore.Qt.AlignCenter)
            lamp.setMinimumWidth(90)
        self._set_lamp(self.lamp_connected, "Disconnected", "#cc2222")
        self._set_lamp(self.lamp_recording, "Not Recording", "#666666")
        self.statusBar().addPermanentWidget(self.lamp_recording)
        self.statusBar().addPermanentWidget(self.lamp_connected)

    def _set_lamp(self, lamp: QtWidgets.QLabel, text: str, color: str, dark_text: bool = False):
        text_color = "black" if dark_text else "white"
        weight = 700 if dark_text else 600
        lamp.setText(text)
        lamp.setStyleSheet(
            f"background:{color}; color:{text_color}; font-weight:{weight}; "
            f"font-size: 11px; padding:2px 8px; border-radius:6px;"
        )

    def _set_connected(self, ok: bool):
        self.combo_serial.setEnabled(not ok)
        self.act_connect.setEnabled(not ok)
        self.act_disconnect.setEnabled(ok)
        self.act_live.setEnabled(ok)
        self.act_capture.setEnabled(ok)
        self.act_record.setEnabled(ok)
        self.combo_range.setEnabled(ok)
        self.spin_eps.setEnabled(ok)
        self.spin_tau.setEnabled(ok)

        if ok:
            self._set_lamp(self.lamp_connected, "Connected", "#00cc44")
        else:
            self._set_lamp(self.lamp_connected, "Disconnected", "#cc2222")
            self._set_lamp(self.lamp_recording, "Not Recording", "#666666")

    def _roi_slice(self, arr: np.ndarray, roi: Optional[Tuple[int, int, int, int]] = None) -> np.ndarray:
        roi = self.roi if roi is None else roi
        if roi is None:
            return arr
        x0, y0, x1, y1 = roi
        return arr[y0:y1, x0:x1]

    def _active_cal_valid(self) -> bool:
        return getattr(self.calibrations.get(self.active_filter.name), "valid", False)

    def _bundle_view(self, bundle: FrameBundle) -> tuple[np.ndarray, np.ndarray]:
        eps = float(self.cam.emissivity)
        tau = float(self.cam.transmission)

        energy = getattr(bundle, "energy_u16", None)
        cal = self.calibrations.get(self.active_filter.name)
        cal_ok = energy is not None and cal is not None and getattr(cal, "valid", False)

        if cal_ok:
            # REAL measured radiance from the camera energy buffer: band
            # radiance [W/m^2/sr] for a broadband filter, spectral radiance
            # [W/m^3/sr] for a mono filter.
            rad = cal.apply(energy) / tau
        else:
            T_k_sdk = bundle.temp_c_wo_emi + 273.15
            # Fallback: in-band radiance [W/m^2/sr] derived from the SDK's
            # own broadband eps=1 temperature channel, over the active
            # filter's band -- the same units and band as Ref(T) used for
            # the BB reference, so emissivity ratios stay consistent. Only
            # physically meaningful for the broadband case: a mono filter
            # uses the default band here for display only, and its
            # emissivity tools refuse to run without a real calibration.
            filt = self.active_filter if self.active_filter.kind == "broadband" else DEFAULT_BROADBAND_FILTER
            rad = planck_band_radiance_map(
                T_k_sdk, filt.lambda1_um * 1e-6, filt.lambda2_um * 1e-6) / tau

        if self.active_filter.kind == "mono" and cal_ok:
            # Mono/narrowband filter: invert Planck's law at the filter's
            # wavelength directly from the calibrated spectral radiance. The
            # SDK's own broadband thermal channel doesn't apply once a mono
            # filter changes what light reaches the detector.
            L_bb_equiv = cal.apply(energy) / (eps * tau)
            with np.errstate(divide="ignore", invalid="ignore"):
                T_k = invert_planck_mono(L_bb_equiv, self.active_filter.wavelength_m)
            temp_c = T_k - 273.15
        else:
            T_k = bundle.temp_c_wo_emi + 273.15
            corr = (eps * tau) ** 0.25
            temp_c = (T_k / corr) - 273.15

        return temp_c, rad

    def _current_bundle(self) -> Optional[FrameBundle]:
        return self.frames[self.current_index] if self.frames else self.last_bundle

    def _mode_image(self, bundle: FrameBundle, temp_c: np.ndarray, rad: np.ndarray) -> np.ndarray:
        """Pick the array to display/export for the current mode."""
        if self.mode == "Temperature":
            return temp_c
        if self.mode == "Energy":
            energy = getattr(bundle, "energy_u16", None)
            return energy.astype(np.float64) if energy is not None else np.full_like(temp_c, np.nan)
        return rad

    def _mode_label(self) -> str:
        return {"Temperature": "°C", "Energy": "Energy (counts)"}.get(self.mode, "Radiance")

    # ---------------- Cursor readout ----------------
    def on_cursor_value(self, info: dict):
        # show cursor values in status bar (and include raw if present)
        x = info["x"]
        y = info["y"]
        val = info["val"]
        raw = info.get("raw", None)
        if raw is None:
            self.statusBar().showMessage(f"x={x} y={y} value={val:.3f}", 150)
        else:
            self.statusBar().showMessage(f"x={x} y={y} value={val:.3f}  raw_u16={raw}", 150)

    # ---------------- ROI ----------------
    def on_roi_changed(self, roi):
        self.roi = roi
        if roi is None:
            self.lbl_roi.setText("ROI: none")
            self._log("ROI cleared")
        else:
            x0, y0, x1, y1 = roi
            self.lbl_roi.setText(f"ROI: x[{x0}:{x1}] y[{y0}:{y1}]")
            self._log(f"ROI set: x[{x0}:{x1}] y[{y0}:{y1}]")
        self.refresh_display()

    def clear_roi(self):
        self.roi = None
        self.lbl_roi.setText("ROI: none")
        self.img_widget.clear_roi()
        self.refresh_display()

    def add_roi_to_list(self):
        if self.roi is None:
            QtWidgets.QMessageBox.information(
                self, "No ROI", "Draw a ROI on the image first (drag a rectangle).")
            return
        name = f"ROI {len(self.roi_list) + 1}"
        self.roi_list.append({"name": name, "coords": self.roi})
        x0, y0, x1, y1 = self.roi
        self._log(f"Added {name} to ROI list: x[{x0}:{x1}] y[{y0}:{y1}]")

    def open_roi_list_dialog(self):
        dlg = RoiListDialog(self)
        dlg.exec()

    # ---------------- scale ----------------
    def on_scale_changed(self):
        self.scale_auto = bool(self.chk_auto.isChecked())
        self.spin_cmin.setEnabled(not self.scale_auto)
        self.spin_cmax.setEnabled(not self.scale_auto)

        self.scale_min = float(self.spin_cmin.value())
        self.scale_max = float(self.spin_cmax.value())
        if not self.scale_auto and self.scale_max <= self.scale_min:
            self.scale_max = self.scale_min + 1e-6
            self.spin_cmax.setValue(self.scale_max)

        self.refresh_display()

    def freeze_scale_from_frame(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Freeze scale: no data")
            return
        temp_c, rad = self._bundle_view(bundle)
        img = self._mode_image(bundle, temp_c, rad)
        vmin = float(np.nanmin(img))
        vmax = float(np.nanmax(img))
        if vmax <= vmin:
            vmax = vmin + 1e-6
        self.chk_auto.setChecked(False)
        self.spin_cmin.setValue(vmin)
        self.spin_cmax.setValue(vmax)
        self.on_scale_changed()

    def open_manual(self):
        if MANUAL_PDF_PATH.exists():
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(MANUAL_PDF_PATH)))
        elif MANUAL_MD_PATH.exists():
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(MANUAL_MD_PATH)))
        else:
            webbrowser.open(MANUAL_FALLBACK_URL)

    def open_log_folder(self):
        d = ensure_log_dir()
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(d)))


    def show_about(self):
        QtWidgets.QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"""
        <b>{APP_NAME}</b><br>
        Version: {APP_VERSION}<br>
        Build date: {BUILD_DATE}<br><br>

        Python-based GUI for Optris IR cameras<br>
        University of Basel<br>
        by Paul Hiret<br><br>

        © 2026
        """,
        )

    # ---------------- display ----------------
    def _show_bundle(self, bundle: FrameBundle):
        temp_c, rad = self._bundle_view(bundle)
        img = self._mode_image(bundle, temp_c, rad)
        raw = bundle.raw_u16

        if self.scale_auto:
            vmin = float(np.nanmin(img))
            vmax = float(np.nanmax(img))
            if not np.isfinite(vmin) or not np.isfinite(vmax) or abs(vmax - vmin) < 1e-12:
                vmin, vmax = 0.0, 1.0
        else:
            vmin = float(self.scale_min)
            vmax = float(self.scale_max)

        label = self._mode_label()
        self.img_widget.set_image(img, raw, label=label, vmin=vmin, vmax=vmax, cmap=self.palette)

    def _update_measurements(self, bundle: FrameBundle):
        temp_c, rad = self._bundle_view(bundle)
        mean_t = float(np.nanmean(self._roi_slice(temp_c)))
        mean_r = float(np.nanmean(self._roi_slice(rad)))
        self.ed_mean_temp.setText(f"{mean_t:.2f}")
        self.ed_mean_rad.setText(f"{mean_r:.6e}")
        energy = getattr(bundle, "energy_u16", None)
        if energy is not None:
            mean_e = float(np.nanmean(self._roi_slice(energy.astype(np.float64))))
            self.ed_mean_energy.setText(f"{mean_e:.1f}")
        else:
            self.ed_mean_energy.setText("n/a")

    def refresh_display(self):
        bundle = self._current_bundle()
        if bundle is None:
            return
        self._update_measurements(bundle)
        self._show_bundle(bundle)

    # ---------------- camera connect ----------------
    def _refresh_camera_list(self):
        """Populate the camera dropdown from Califiles_SN* folders, selecting
        whichever serial is currently active in generic.xml."""
        serials = list_camera_profiles()
        active = get_active_camera_serial()
        self.combo_serial.blockSignals(True)
        self.combo_serial.clear()
        self.combo_serial.addItems([f"SN{s}" for s in serials])
        if active and active in serials:
            self.combo_serial.setCurrentText(f"SN{active}")
        self.combo_serial.blockSignals(False)

    def detect_instrument(self):
        """Camera menu -> Detect instrument: auto-detect the attached
        camera's serial via irFindSerials.exe, and if its calibration
        folder doesn't exist yet, offer to fetch it via
        irDownloadCalibration.exe (needs internet access -- confirmed each
        time before downloading, never silently). Doesn't auto-connect --
        same as picking a serial manually, Connect is still a separate step."""
        self._log("Detecting attached camera...")
        serial = camera_tools.find_attached_serial(BIN_DIR)
        if serial is None:
            QtWidgets.QMessageBox.information(
                self, "No camera detected",
                "No attached camera was found. Check the USB connection and try again.")
            self._log("Detect instrument: no camera found")
            return

        self._log(f"Detected camera serial: {serial}")
        if serial in list_camera_profiles():
            self._refresh_camera_list()
            self.combo_serial.setCurrentText(f"SN{serial}")
            self._log(f"Calibration for SN{serial} already installed; selected it.")
            return

        ret = QtWidgets.QMessageBox.question(
            self, "Download calibration?",
            f"Detected camera SN{serial}, but its calibration files aren't "
            f"installed yet.\n\nDownload them now from Optris's calibration "
            f"server? This requires an internet connection.")
        if ret != QtWidgets.QMessageBox.Yes:
            self._log("Calibration download declined by user")
            return

        self._log(f"Downloading calibration for SN{serial}...")
        ok, output = camera_tools.download_calibration(BIN_DIR, serial, CONFIG_XML.parent)
        if ok:
            self._log(f"Calibration downloaded for SN{serial}")
            self._refresh_camera_list()
            self.combo_serial.setCurrentText(f"SN{serial}")
            QtWidgets.QMessageBox.information(
                self, "Calibration downloaded",
                f"Calibration for SN{serial} was downloaded successfully.")
        else:
            self._log(f"Calibration download failed for SN{serial}: {output}")
            QtWidgets.QMessageBox.critical(
                self, "Download failed",
                f"Could not download calibration for SN{serial}.\n\n{output}")

    def connect_camera(self):
        serial = self.combo_serial.currentText().removeprefix("SN")
        if serial:
            try:
                set_active_camera_serial(serial)
                self._log(f"Camera selection: SN{serial}")
            except Exception as e:
                QtWidgets.QMessageBox.critical(self, "Camera selection error", str(e))
                self._log(f"Camera selection error: {e}")
                return
        self._reload_filters_for_active_camera()
        try:
            self.cam.connect()
            self.cam.set_temperature_range(*DEFAULT_T_RANGE)
            self._set_connected(True)
            self._log("Connected to camera")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Connect error", str(e))
            self._log(f"Connect error: {e}")

    def disconnect_camera(self):
        self.stop_live()
        try:
            self.cam.terminate()
        except Exception as e:
            self._log(f"Terminate error: {e}")
        self._set_connected(False)
        self._log("Disconnected")

    # ---------------- params ----------------
    def on_params_changed(self):
        self.cam.emissivity = float(self.spin_eps.value())
        self.cam.transmission = float(self.spin_tau.value())
        self.refresh_display()

    def on_mode_changed(self, txt: str):
        self.mode = txt
        self.refresh_display()

    def on_palette_changed(self, txt: str):
        # ✅ palette change now works because this is a Matplotlib colormap
        self.palette = txt
        self.img_widget.set_cmap(txt)
        self.refresh_display()

    def on_range_changed(self, txt: str):
        if not self.cam.connected:
            return
        try:
            if txt == "(150, 900)":
                self.cam.set_temperature_range(150, 900)
            elif txt == "(0, 250)":
                self.cam.set_temperature_range(0, 250)
            elif txt == "(-20, 100)":
                self.cam.set_temperature_range(-20, 100)
            self._log(f"Temperature range set: {txt}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Range error", str(e))
            self._log(f"Range error: {e}")

    # ---------------- acquisition ----------------
    def toggle_live(self):
        if self.live_enabled:
            self.stop_live()
        else:
            self.start_live()

    def start_live(self):
        if not self.cam.connected:
            self._log("Cannot start live: not connected")
            return
        self.live_enabled = True
        self.act_live.setText("Stop Live")
        self.timer.start(int(1000 / DEFAULT_FPS))
        self._log("Live started")

    def stop_live(self):
        self.live_enabled = False
        self.act_live.setText("Start Live")
        self.timer.stop()
        if self.recording:
            self.recording = False
            self._set_lamp(self.lamp_recording, "Not Recording", "#666666")
        self._log("Live stopped")

    def on_tick(self):
        try:
            bundle = self.cam.capture_one()
            self.last_bundle = bundle
        except Exception as e:
            self.stop_live()
            QtWidgets.QMessageBox.critical(self, "Acquisition error", str(e))
            self._log(f"Acquisition error: {e}")
            return

        if bundle.raw_u16 is not None:
            uniq = int(np.unique(bundle.raw_u16).size)
            if uniq <= 1:
                self._log(f"WARNING: RAW constant (unique={uniq})")

        if self.recording:
            self.frames.append(bundle)
            self.slider.setMaximum(max(0, len(self.frames) - 1))
            self.slider.setValue(len(self.frames) - 1)

        self._update_measurements(bundle)
        self._show_bundle(bundle)

    def capture(self):
        if not self.cam.connected:
            self._log("Capture ignored: not connected")
            return
        try:
            bundle = self.cam.capture_one()
            self.last_bundle = bundle
            self.frames = [bundle]
            self.current_index = 0
            self.slider.setMaximum(0)
            self.slider.setValue(0)
            self.refresh_display()
            self._log("Captured 1 frame")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Capture error", str(e))
            self._log(f"Capture error: {e}")

    def toggle_record(self):
        if not self.cam.connected:
            self._log("Record ignored: not connected")
            return
        self.recording = not self.recording
        if self.recording:
            self.frames = []
            self.slider.setValue(0)
            self.slider.setMaximum(0)
            self._set_lamp(self.lamp_recording, "Recording", "#ffaa00", dark_text=True)
            self._log("Recording ON")
        else:
            self._set_lamp(self.lamp_recording, "Not Recording", "#666666")
            self._log(f"Recording OFF ({len(self.frames)} frames)")

    def on_slider(self, idx: int):
        self.current_index = idx
        self.refresh_display()

    # ---------------- filters ----------------
    def _reload_filters_for_active_camera(self):
        """(Re)load persisted filters/calibrations for whichever camera
        serial is currently selected in generic.xml."""
        serial = get_active_camera_serial() or "unknown"
        self._calibration_serial = serial
        loaded = calibration_store.load_filters(self.calibration_root, serial)
        self.filters = loaded if loaded else [DEFAULT_BROADBAND_FILTER]
        names = [f.name for f in self.filters]
        if self.active_filter.name not in names:
            self.active_filter = self.filters[0]
        self.calibrations = {}
        for f in self.filters:
            cal = calibration_store.load_calibration(self.calibration_root, serial, f.name)
            if cal is not None:
                self.calibrations[f.name] = cal
        self._refresh_filter_combo()

    def _refresh_filter_combo(self):
        self.combo_filter.blockSignals(True)
        self.combo_filter.clear()
        self.combo_filter.addItems([f.name for f in self.filters])
        if self.active_filter.name in [f.name for f in self.filters]:
            self.combo_filter.setCurrentText(self.active_filter.name)
        self.combo_filter.blockSignals(False)
        self._update_cal_status_label()

    def on_filter_changed(self, name: str):
        for f in self.filters:
            if f.name == name:
                self.active_filter = f
                break
        self._cal_points = []
        self.lbl_cal_pts.setText("Points: 0")
        self._update_cal_status_label()
        self._log(f"Active filter: {self.active_filter.describe()}")
        self.refresh_display()

    def _update_cal_status_label(self):
        self.lbl_calibrating_filter.setText(f"Calibrating: {self.active_filter.describe()}")
        f = self.active_filter
        band = (f"{f.wavelength_um:g} µm" if f.kind == "mono"
                else f"{f.lambda1_um:g}–{f.lambda2_um:g} µm")
        self.btn_planck.setText(f"Compute emissivity (Planck {band})")
        cal = self.calibrations.get(self.active_filter.name)
        if cal is not None and getattr(cal, "valid", False):
            self.lbl_cal_status.setText(
                f"Calibrated ({cal.energy_counts.size} pts): linear R2={cal.r2_linear:.5f}")
        else:
            self.lbl_cal_status.setText("Not calibrated (radiance = fallback)")

    def open_new_filter_dialog(self):
        dlg = NewFilterDialog(self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        filt = dlg.filter_def()
        if not filt.name:
            QtWidgets.QMessageBox.warning(self, "Invalid filter", "Filter name cannot be empty.")
            return
        if filt.name in [f.name for f in self.filters]:
            QtWidgets.QMessageBox.warning(self, "Duplicate filter", "A filter with this name already exists.")
            return
        if filt.kind == "mono" and (filt.wavelength_um is None or filt.wavelength_um <= 0):
            QtWidgets.QMessageBox.warning(self, "Invalid filter", "Mono filters need a positive wavelength.")
            return
        self.filters.append(filt)
        calibration_store.save_filter(self.calibration_root, self._calibration_serial, filt)
        self.active_filter = filt
        self._refresh_filter_combo()
        self._log(f"Added filter: {filt.describe()}")

    def delete_active_filter(self):
        if self.active_filter.name == DEFAULT_BROADBAND_FILTER.name:
            QtWidgets.QMessageBox.information(
                self, "Cannot delete", "The default Broadband filter cannot be deleted.")
            return
        calibration_store.delete_filter(self.calibration_root, self._calibration_serial, self.active_filter.name)
        self.filters = [f for f in self.filters if f.name != self.active_filter.name]
        self.calibrations.pop(self.active_filter.name, None)
        if not self.filters:
            self.filters = [DEFAULT_BROADBAND_FILTER]
        self.active_filter = self.filters[0]
        self._refresh_filter_combo()
        self._log("Filter deleted")
        self.refresh_display()

    # ---------------- radiance calibration ----------------
    def cal_grab_reference(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Calibration: no frame; capture or start live first.")
            return
        energy = getattr(bundle, "energy_u16", None)
        if energy is None:
            self._log("Calibration: frame has no energy data (need the energy bridge).")
            QtWidgets.QMessageBox.warning(
                self, "No energy data",
                "The current frame has no measured energy.\n"
                "Connect through the energy bridge (optris_energy_bridge.dll) to "
                "get the real radiometric signal.")
            return
        counts = float(np.nanmean(self._roi_slice(energy.astype(np.float64))))
        T = float(self.spin_cal_T.value())
        self._cal_points.append((counts, T))
        self.lbl_cal_pts.setText(f"Points: {len(self._cal_points)}")
        self._log(f"Calibration point [{self.active_filter.name}]: T={T:.1f} C  mean energy={counts:.1f} counts")

    def cal_clear(self):
        self._cal_points = []
        self.calibrations.pop(self.active_filter.name, None)
        self.lbl_cal_pts.setText("Points: 0")
        self._update_cal_status_label()
        self._log(f"Calibration cleared [{self.active_filter.name}]")
        self.refresh_display()

    def cal_build(self):
        if EnergyRadianceCalibration is None:
            QtWidgets.QMessageBox.critical(
                self, "Missing module",
                "radiance_calibration.py was not found next to the app.")
            return
        if len(self._cal_points) < 2:
            QtWidgets.QMessageBox.information(
                self, "Need more points",
                "Grab at least 2 references at different blackbody temperatures.")
            return
        counts = [c for c, _ in self._cal_points]
        temps = [t for _, t in self._cal_points]
        try:
            cal = EnergyRadianceCalibration.from_references(
                counts, temps, filter_def=self.active_filter)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Calibration error", str(e))
            self._log(f"Calibration error: {e}")
            return
        self.calibrations[self.active_filter.name] = cal
        calibration_store.save_calibration(
            self.calibration_root, self._calibration_serial, self.active_filter.name, cal)
        self._update_cal_status_label()
        for ln in cal.report().splitlines():
            self._log(ln)
        self.refresh_display()

    # ---------------- emissivity tools ----------------
    def _emissivity_tc(self, bundle: FrameBundle, roi: Optional[Tuple[int, int, int, int]],
                       tc_temp_c: Optional[float] = None) -> float:
        """Emissivity from a reference (thermocouple) temperature, using
        whichever radiance the *active filter* actually measures:

        - broadband filter (unchanged): the camera's own thermal channel
          (`temp_c_wo_emi`) is always reported at emissivity=1, i.e. it's the
          apparent blackbody temperature whose in-band Planck radiance
          equals whatever the detector actually received:
              L_detected = PlanckBand(T_cam_eps1)
          Both sides use the *same* band integral, so detector-specific
          calibration constants cancel out -- no energy bridge/calibration
          needed.
        - mono filter: there is no broadband channel equivalent once a
          filter narrows the band, so the calibrated energy buffer itself
          IS the detected spectral radiance -- used directly.

        The real object, at its true temperature T_true (thermocouple) and
        true emissivity eps, seen through a path of transmissivity tau (no
        reflected background), reaches the detector as:
            L_detected = tau * eps * Ref(T_true)
        so: eps = L_detected / (tau * Ref(T_true)) -- the same tau
        handling as the BB radiance method, so both methods agree.

        tc_temp_c overrides the Emissivity tools dialog's shared TC Temp spin
        box (used by the ROI list, where each row has its own reference
        temperature) -- defaults to that shared value when omitted, so the
        Emissivity tools dialog's own behavior is unchanged.
        """
        T_true_c = self.spin_tc.value() if tc_temp_c is None else tc_temp_c
        T_true = float(T_true_c) + 273.15
        L_true = self.active_filter.reference_radiance(T_true)

        if self.active_filter.kind == "mono":
            energy = getattr(bundle, "energy_u16", None)
            cal = self.calibrations.get(self.active_filter.name)
            if energy is None or cal is None or not getattr(cal, "valid", False):
                return float("nan")
            L_cam = float(np.nanmean(self._roi_slice(cal.apply(energy), roi)))
        else:
            T_cam_eps1 = float(np.nanmean(self._roi_slice(bundle.temp_c_wo_emi, roi))) + 273.15
            L_cam = self.active_filter.reference_radiance(T_cam_eps1)

        tau = float(self.cam.transmission)
        return L_cam / (tau * L_true) if L_true > 0 and tau > 0 else float("nan")

    def _emissivity_bb(self, bundle: FrameBundle, roi: Optional[Tuple[int, int, int, int]],
                      bb_radiance: Optional[float] = None) -> float:
        """Emissivity from a known blackbody reference radiance (band
        radiance for a broadband filter, spectral radiance for a mono
        filter -- see `fill_bb_radiance_from_temp` to compute it from a BB
        source temperature using the active filter's physics).

        bb_radiance overrides the Emissivity tools dialog's shared BB
        radiance spin box (used by the ROI list, where each row has its own
        reference value) -- defaults to that shared value when omitted, so
        the Emissivity tools dialog's own behavior is unchanged."""
        bb = float(self.spin_bb_rad.value() if bb_radiance is None else bb_radiance)
        if bb <= 0:
            return float("nan")
        if self.active_filter.kind == "mono" and not self._active_cal_valid():
            # Without a calibration the radiance view is a broadband
            # fallback, not spectral radiance -- not comparable to `bb`.
            return float("nan")
        _, rad = self._bundle_view(bundle)
        measured_radiance = float(np.nanmean(self._roi_slice(rad, roi)))
        return measured_radiance / bb

    def compute_emissivity_planck(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Planck emissivity: no data")
            return
        eps = self._emissivity_tc(bundle, self.roi)
        self.ed_emi_planck.setText(f"{eps:.6f}")
        self._log(f"Planck emissivity: eps={eps:.6f}")

    def compute_emissivity_bb(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("BB emissivity: no data")
            return
        if float(self.spin_bb_rad.value()) <= 0:
            self._log("BB emissivity: radiance must be > 0")
            return
        eps = self._emissivity_bb(bundle, self.roi)
        self.ed_emi_bb.setText(f"{eps:.6f}")
        self._log(f"BB emissivity: {eps:.6f}")

    def fill_bb_radiance_from_temp(self):
        """Compute the reference radiance of a blackbody at the entered
        source temperature, using the active filter's physics (band
        radiance for broadband, spectral radiance for mono), and fill it
        into the BB radiance field for `compute_emissivity_bb`."""
        T = float(self.spin_bb_source_T.value()) + 273.15
        rad = self.active_filter.reference_radiance(T)
        self.spin_bb_rad.setValue(rad)
        self._log(f"BB radiance @ T={self.spin_bb_source_T.value():.1f}C "
                 f"[{self.active_filter.name}] = {rad:.6e}")

    # ---------------- saving CSV ----------------
    def save_csv_raw(self):
        bundle = self._current_bundle()
        if bundle is None or bundle.raw_u16 is None:
            self._log("Save RAW CSV: no raw available")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save RAW uint16 CSV", "raw_u16.csv", "CSV (*.csv)")
        if not path:
            return
        np.savetxt(path, bundle.raw_u16.astype(np.uint16), delimiter=",", fmt="%d")
        self._log(f"Saved RAW CSV: {os.path.basename(path)}")

    def save_csv_energy(self):
        bundle = self._current_bundle()
        energy = getattr(bundle, "energy_u16", None) if bundle is not None else None
        if energy is None:
            self._log("Save Energy CSV: no energy data (need the energy bridge)")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save Energy uint16 CSV", "energy_u16.csv", "CSV (*.csv)")
        if not path:
            return
        np.savetxt(path, energy.astype(np.uint16), delimiter=",", fmt="%d")
        self._log(f"Saved Energy CSV: {os.path.basename(path)}")

    def save_csv_temp_wo(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Save Temp woEmi CSV: no data")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save Temp woEmi CSV", "temp_woEmi_C.csv", "CSV (*.csv)")
        if not path:
            return
        np.savetxt(path, bundle.temp_c_wo_emi, delimiter=",", fmt="%.6f")
        self._log(f"Saved Temp woEmi CSV: {os.path.basename(path)}")

    def save_csv_temp(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Save corrected CSV: no data")
            return
        temp_c, _ = self._bundle_view(bundle)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save corrected Temp CSV", "temp_corrected_C.csv", "CSV (*.csv)")
        if not path:
            return
        np.savetxt(path, temp_c, delimiter=",", fmt="%.6f")
        self._log(f"Saved corrected CSV: {os.path.basename(path)}")

    # ---------------- Save single TIFF ----------------
    def save_tiff_single(self):
        bundle = self._current_bundle()
        if bundle is None:
            self._log("Save TIFF: no data")
            return

        temp_c, rad = self._bundle_view(bundle)
        img = self._mode_image(bundle, temp_c, rad)

        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save TIFF", "frame.tiff", "TIFF (*.tif *.tiff)")
        if not path:
            return

        # Prefer scientific float32 TIFF if tifffile is installed
        try:
            import tifffile
            tifffile.imwrite(path, img.astype(np.float32))
            self._log(f"Saved float TIFF: {os.path.basename(path)}")
            return
        except Exception:
            pass

        # Fallback: save a colored TIFF using the current colormap mapping
        vmin, vmax = (float(np.nanmin(img)), float(np.nanmax(img))) if self.scale_auto else (self.scale_min, self.scale_max)
        if not np.isfinite(vmin) or not np.isfinite(vmax) or abs(vmax - vmin) < 1e-12:
            vmin, vmax = 0.0, 1.0

        norm = (img - vmin) / (vmax - vmin)
        u8 = (np.clip(norm, 0, 1) * 255).astype(np.uint8)
        colored = cv2.applyColorMap(u8, cv2.COLORMAP_TURBO)  # ok fallback
        cv2.imwrite(path, colored)
        self._log(f"Saved colored TIFF (fallback): {os.path.basename(path)}")

    # ---------------- HDF5 save/load ----------------
    def save_h5(self):
        if not self.frames:
            QtWidgets.QMessageBox.information(self, "Nothing to save", "No recorded frames to save.")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save dataset", "", "HDF5 (*.h5)")
        if not path:
            return
        try:
            with h5py.File(path, "w") as f:
                f.attrs["emissivity"] = float(self.cam.emissivity)
                f.attrs["transmission"] = float(self.cam.transmission)
                f.attrs["mode"] = self.mode
                f.attrs["palette"] = self.palette
                f.attrs["scale_auto"] = int(self.scale_auto)
                f.attrs["scale_min"] = float(self.scale_min)
                f.attrs["scale_max"] = float(self.scale_max)
                if self.roi is not None:
                    f.attrs["roi"] = np.array(self.roi, dtype=np.int32)

                tempwo = np.stack([b.temp_c_wo_emi for b in self.frames], axis=0)
                f.create_dataset("temp_c_wo_emi", data=tempwo, compression="gzip")

                if all(b.raw_u16 is not None for b in self.frames):
                    raw = np.stack([b.raw_u16 for b in self.frames], axis=0)
                    f.create_dataset("raw_u16", data=raw, compression="gzip")

            self._log(f"Saved {len(self.frames)} frames to {os.path.basename(path)}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Save error", str(e))
            self._log(f"Save error: {e}")

    def open_h5(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open dataset", "", "HDF5 (*.h5)")
        if not path:
            return
        try:
            with h5py.File(path, "r") as f:
                tempwo = f["temp_c_wo_emi"][...]
                raw = f["raw_u16"][...] if "raw_u16" in f else None

                self.frames = []
                for i in range(tempwo.shape[0]):
                    r = raw[i] if raw is not None else None
                    self.frames.append(FrameBundle(raw_u16=r, temp_c_wo_emi=tempwo[i]))

                self.spin_eps.setValue(float(f.attrs.get("emissivity", 1.0)))
                self.spin_tau.setValue(float(f.attrs.get("transmission", 1.0)))

                m = f.attrs.get("mode", "Temperature")
                if isinstance(m, bytes):
                    m = m.decode("utf-8")
                self.combo_mode.setCurrentText(str(m))

                p = f.attrs.get("palette", "turbo")
                if isinstance(p, bytes):
                    p = p.decode("utf-8")
                if str(p) in [self.combo_palette.itemText(i) for i in range(self.combo_palette.count())]:
                    self.combo_palette.setCurrentText(str(p))

                self.scale_auto = bool(int(f.attrs.get("scale_auto", 1)))
                self.scale_min = float(f.attrs.get("scale_min", 0.0))
                self.scale_max = float(f.attrs.get("scale_max", 1.0))

                self.chk_auto.setChecked(self.scale_auto)
                self.spin_cmin.setValue(self.scale_min)
                self.spin_cmax.setValue(self.scale_max)
                self.on_scale_changed()

                roi = f.attrs.get("roi", None)
                if roi is not None:
                    roi = tuple(int(x) for x in np.array(roi).tolist())
                    self.roi = roi
                    self.lbl_roi.setText(f"ROI: x[{roi[0]}:{roi[2]}] y[{roi[1]}:{roi[3]}]")
                else:
                    self.roi = None
                    self.lbl_roi.setText("ROI: none")

            self.slider.setMaximum(max(0, len(self.frames) - 1))
            self.slider.setValue(0)
            self.current_index = 0
            self.last_bundle = self.frames[0] if self.frames else None
            self.refresh_display()
            self._log(f"Loaded {len(self.frames)} frames from {os.path.basename(path)}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Open error", str(e))
            self._log(f"Open error: {e}")

    # ---------------- unified dataset (.irdata): energy + radiance + temperature + calibration ----------------
    def save_irdata(self):
        """Save energy_u16 (source of truth) alongside the radiance/temperature
        derived from it at save time, plus the exact filter+calibration used,
        so the recording can be reprocessed later if calibration changes."""
        if not self.frames:
            QtWidgets.QMessageBox.information(self, "Nothing to save", "No recorded frames to save.")
            return
        has_energy = all(getattr(b, "energy_u16", None) is not None for b in self.frames)
        if not has_energy:
            ret = QtWidgets.QMessageBox.question(
                self, "No energy data",
                "Some or all frames have no measured energy buffer (energy bridge not "
                "connected). The dataset will still save temperature/raw, but cannot be "
                "reprocessed later. Continue?")
            if ret != QtWidgets.QMessageBox.Yes:
                return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save unified dataset", "", "IR unified dataset (*.irdata)")
        if not path:
            return
        try:
            cal = self.calibrations.get(self.active_filter.name)
            with h5py.File(path, "w") as f:
                f.attrs["format"] = "OptrisIR_ESCA_irdata_v1"
                f.attrs["emissivity"] = float(self.cam.emissivity)
                f.attrs["transmission"] = float(self.cam.transmission)
                f.attrs["camera_serial"] = self._calibration_serial
                f.attrs["active_filter"] = json.dumps(self.active_filter.to_dict())
                f.attrs["calibration"] = json.dumps(cal.to_dict()) if cal is not None else ""
                f.attrs["mode"] = self.mode
                f.attrs["palette"] = self.palette
                f.attrs["scale_auto"] = int(self.scale_auto)
                f.attrs["scale_min"] = float(self.scale_min)
                f.attrs["scale_max"] = float(self.scale_max)
                if self.roi is not None:
                    f.attrs["roi"] = np.array(self.roi, dtype=np.int32)

                tempwo = np.stack([b.temp_c_wo_emi for b in self.frames], axis=0)
                f.create_dataset("temp_c_wo_emi", data=tempwo, compression="gzip")

                if all(b.raw_u16 is not None for b in self.frames):
                    raw = np.stack([b.raw_u16 for b in self.frames], axis=0)
                    f.create_dataset("raw_u16", data=raw, compression="gzip")

                if has_energy:
                    energy = np.stack([b.energy_u16 for b in self.frames], axis=0)
                    f.create_dataset("energy_u16", data=energy, compression="gzip")

                radiance_stack, temp_corr_stack = [], []
                for b in self.frames:
                    temp_c, rad = self._bundle_view(b)
                    radiance_stack.append(rad)
                    temp_corr_stack.append(temp_c)
                f.create_dataset("radiance", data=np.stack(radiance_stack, axis=0), compression="gzip")
                f.create_dataset("temperature_corrected", data=np.stack(temp_corr_stack, axis=0), compression="gzip")

            self._log(f"Saved unified dataset ({len(self.frames)} frames) to {os.path.basename(path)}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Save error", str(e))
            self._log(f"Save error: {e}")

    def open_irdata(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open unified dataset", "", "IR unified dataset (*.irdata)")
        if not path:
            return
        try:
            with h5py.File(path, "r") as f:
                tempwo = f["temp_c_wo_emi"][...]
                raw = f["raw_u16"][...] if "raw_u16" in f else None
                energy = f["energy_u16"][...] if "energy_u16" in f else None
                radiance = f["radiance"][...] if "radiance" in f else None
                temp_corr = f["temperature_corrected"][...] if "temperature_corrected" in f else None

                self.frames = []
                for i in range(tempwo.shape[0]):
                    self.frames.append(FrameBundle(
                        raw_u16=raw[i] if raw is not None else None,
                        temp_c_wo_emi=tempwo[i],
                        energy_u16=energy[i] if energy is not None else None,
                        radiance=radiance[i] if radiance is not None else None,
                        temperature_corrected=temp_corr[i] if temp_corr is not None else None,
                    ))

                self.spin_eps.setValue(float(f.attrs.get("emissivity", 1.0)))
                self.spin_tau.setValue(float(f.attrs.get("transmission", 1.0)))

                m = f.attrs.get("mode", "Temperature")
                if isinstance(m, bytes):
                    m = m.decode("utf-8")
                self.combo_mode.setCurrentText(str(m))

                p = f.attrs.get("palette", "turbo")
                if isinstance(p, bytes):
                    p = p.decode("utf-8")
                if str(p) in [self.combo_palette.itemText(i) for i in range(self.combo_palette.count())]:
                    self.combo_palette.setCurrentText(str(p))

                self.scale_auto = bool(int(f.attrs.get("scale_auto", 1)))
                self.scale_min = float(f.attrs.get("scale_min", 0.0))
                self.scale_max = float(f.attrs.get("scale_max", 1.0))
                self.chk_auto.setChecked(self.scale_auto)
                self.spin_cmin.setValue(self.scale_min)
                self.spin_cmax.setValue(self.scale_max)
                self.on_scale_changed()

                roi = f.attrs.get("roi", None)
                if roi is not None:
                    roi = tuple(int(x) for x in np.array(roi).tolist())
                    self.roi = roi
                    self.lbl_roi.setText(f"ROI: x[{roi[0]}:{roi[2]}] y[{roi[1]}:{roi[3]}]")
                else:
                    self.roi = None
                    self.lbl_roi.setText("ROI: none")

                # Restore the filter/calibration that was active when this was
                # saved, so the loaded file reproduces its original
                # radiance/temperature exactly -- until the user explicitly
                # recomputes with a (possibly newer) calibration.
                filt_json = f.attrs.get("active_filter", None)
                if filt_json:
                    if isinstance(filt_json, bytes):
                        filt_json = filt_json.decode("utf-8")
                    filt = FilterDef.from_dict(json.loads(filt_json))
                    if filt.name not in [x.name for x in self.filters]:
                        self.filters.append(filt)
                    self.active_filter = filt

                    cal_json = f.attrs.get("calibration", None)
                    if cal_json:
                        if isinstance(cal_json, bytes):
                            cal_json = cal_json.decode("utf-8")
                        if cal_json.strip():
                            self.calibrations[filt.name] = EnergyRadianceCalibration.from_dict(json.loads(cal_json))
                    self._refresh_filter_combo()

            self.slider.setMaximum(max(0, len(self.frames) - 1))
            self.slider.setValue(0)
            self.current_index = 0
            self.last_bundle = self.frames[0] if self.frames else None
            self.refresh_display()
            self._log(f"Loaded unified dataset ({len(self.frames)} frames) from {os.path.basename(path)}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Open error", str(e))
            self._log(f"Open error: {e}")

    def recompute_from_active_calibration(self):
        """Reapply whichever calibration is currently active for the active
        filter to the in-memory energy buffers, regenerating radiance and
        temperature -- this is what lets a recording be reprocessed later if
        calibration changes (the raw energy buffer is the source of truth)."""
        if not self.frames:
            self._log("Recompute: no frames loaded")
            return
        if not any(getattr(b, "energy_u16", None) is not None for b in self.frames):
            QtWidgets.QMessageBox.information(
                self, "No energy data",
                "None of the loaded frames have a stored energy buffer to recompute from.")
            return
        for b in self.frames:
            temp_c, rad = self._bundle_view(b)
            b.radiance = rad
            b.temperature_corrected = temp_c
        self.refresh_display()
        self._log(f"Recomputed {len(self.frames)} frame(s) using active filter '{self.active_filter.name}'")

    # ---------------- AVI export ----------------
    def export_avi(self):
        if not self.frames:
            QtWidgets.QMessageBox.information(self, "Nothing to export", "No frames to export.")
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export AVI", "", "AVI (*.avi)")
        if not path:
            return
        try:
            temp0, rad0 = self._bundle_view(self.frames[0])
            h, w = temp0.shape
            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
            vw = cv2.VideoWriter(path, fourcc, float(DEFAULT_FPS), (w, h))

            fixed = not self.scale_auto
            vmin_fixed = float(self.scale_min)
            vmax_fixed = float(self.scale_max)

            for b in self.frames:
                temp_c, rad = self._bundle_view(b)
                img = self._mode_image(b, temp_c, rad)

                if fixed:
                    vmin, vmax = vmin_fixed, vmax_fixed
                else:
                    vmin, vmax = float(np.nanmin(img)), float(np.nanmax(img))

                if not np.isfinite(vmin) or not np.isfinite(vmax) or abs(vmax - vmin) < 1e-12:
                    vmin, vmax = 0.0, 1.0

                norm = (img - vmin) / (vmax - vmin)
                u8 = (np.clip(norm, 0, 1) * 255).astype(np.uint8)

                col = cv2.applyColorMap(u8, cv2.COLORMAP_TURBO)
                vw.write(col)

            vw.release()
            self._log(f"Exported AVI: {os.path.basename(path)}")
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Export error", str(e))
            self._log(f"Export error: {e}")

    def closeEvent(self, event):
        try:
            self.stop_live()
            self.cam.terminate()
        except Exception:
            pass
        self._log("App closed")
        super().closeEvent(event)

    def _make_palette(self, theme: str) -> QtGui.QPalette:
        """Palette colors mirror the Basel QSS tokens (styles/basel-*.qss) so
        native/QSS-unstyled chrome -- QMessageBox, tooltips-as-fallback --
        stays consistent with the rest of the app instead of falling back to
        Qt's generic Fusion palette."""
        pal = QtGui.QPalette()
        if theme == "Dark":
            pal.setColor(QtGui.QPalette.Window, QtGui.QColor("#20262A"))
            pal.setColor(QtGui.QPalette.WindowText, QtGui.QColor(TEXT_DARK))
            pal.setColor(QtGui.QPalette.Base, QtGui.QColor("#262D31"))
            pal.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor("#2A3236"))
            pal.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor(TEXT_DARK))
            pal.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor("#20262A"))
            pal.setColor(QtGui.QPalette.Text, QtGui.QColor(TEXT_DARK))
            pal.setColor(QtGui.QPalette.Button, QtGui.QColor("#2D373C"))
            pal.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(TEXT_DARK))
            pal.setColor(QtGui.QPalette.BrightText, QtGui.QColor(RED_DARK))
            pal.setColor(QtGui.QPalette.Highlight, QtGui.QColor(ACCENT))
            pal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#20262A"))
        else:
            pal.setColor(QtGui.QPalette.Window, QtGui.QColor("#F4F6F5"))
            pal.setColor(QtGui.QPalette.WindowText, QtGui.QColor(TEXT_LIGHT))
            pal.setColor(QtGui.QPalette.Base, QtGui.QColor("#FFFFFF"))
            pal.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor("#F4F6F5"))
            pal.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor(TEXT_LIGHT))
            pal.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor("#FFFFFF"))
            pal.setColor(QtGui.QPalette.Text, QtGui.QColor(TEXT_LIGHT))
            pal.setColor(QtGui.QPalette.Button, QtGui.QColor("#FFFFFF"))
            pal.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(TEXT_LIGHT))
            pal.setColor(QtGui.QPalette.BrightText, QtGui.QColor(RED_LIGHT))
            pal.setColor(QtGui.QPalette.Highlight, QtGui.QColor(ACCENT))
            pal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(TEXT_LIGHT))
        return pal

    def _refresh_mpl_toolbar_icons(self):
        """matplotlib's NavigationToolbar2QT bakes each icon once (as a
        static QPixmap, recolored for dark/light based on the palette at the
        time), so it never reacts to app.setPalette() on its own -- neither
        at first paint (if the palette wasn't set yet when it was
        constructed) nor on a later Light/Dark switch. Rebuild them here
        using the toolbar's own _icon() so both cases stay correct."""
        toolbar = getattr(self.img_widget, "toolbar", None)
        if toolbar is None:
            return
        for text, tooltip_text, image_file, callback in toolbar.toolitems:
            if image_file is None:
                continue
            action = toolbar._actions.get(callback)
            if action is not None:
                action.setIcon(toolbar._icon(image_file + ".png"))

    def apply_theme(self, theme: str):
        app = QtWidgets.QApplication.instance()
        app.setPalette(self._make_palette(theme))
        app.setStyleSheet(build_qss(theme))
        self._current_theme = theme
        self._refresh_toolbar_icons()
        self._refresh_mpl_toolbar_icons()
        self._log(f"Theme set: {theme}")


# ============================================================
# Splash + main
# ============================================================
class SplashScreen(QtWidgets.QWidget):
    """Modern splash screen: the generated splash_bg.png (rounded card, mark,
    wordmark) as a background, plus a REAL QProgressBar/status label overlay
    (not baked into the image) so it can genuinely animate through real
    startup milestones via set_progress()."""

    def __init__(self):
        super().__init__(None, QtCore.Qt.SplashScreen | QtCore.Qt.WindowStaysOnTopHint)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)

        self._bg = QtGui.QPixmap(str(SPLASH_PATH))
        self.setFixedSize(self._bg.size())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(48, 0, 48, 40)
        layout.addStretch(1)

        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)

        self.status_label = QtWidgets.QLabel("Starting...")
        self.status_label.setAlignment(QtCore.Qt.AlignCenter)
        self.status_label.setStyleSheet("color: #9aa4b0; font-size: 11px; background: transparent;")

        layout.addWidget(self.progress)
        layout.addSpacing(8)
        layout.addWidget(self.status_label)

        # Colors (mint chunk, etc.) come from the app-wide Basel stylesheet,
        # already applied in main() before this widget is constructed --
        # only the slim fixed height above is splash-specific.

        screen_geo = QtWidgets.QApplication.primaryScreen().availableGeometry()
        self.move(screen_geo.center().x() - self.width() // 2,
                  screen_geo.center().y() - self.height() // 2)

    def set_progress(self, value: int, message: str):
        self.progress.setValue(value)
        self.status_label.setText(message)
        QtWidgets.QApplication.processEvents()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.drawPixmap(0, 0, self._bg)
        super().paintEvent(event)


def main():
    app = QtWidgets.QApplication(sys.argv)
    QtWidgets.QApplication.setStyle("Fusion")
    # Applied once here (before the splash exists) so the splash's own
    # progress bar already picks up the Basel look; MainWindow.__init__
    # re-applies it (still "Light" by default) once the window is built.
    app.setStyleSheet(build_qss("Light"))

    if ICON_PATH.exists():
        app.setWindowIcon(QtGui.QIcon(str(ICON_PATH)))

    splash = SplashScreen() if SPLASH_PATH.exists() else None
    if splash is not None:
        splash.show()
        splash.set_progress(10, "Checking SDK paths...")

    # SDK_DIR/CONFIG_XML were already seeded into %APPDATA% at import time
    # (see get_sdk_dir()); nothing left to do here.
    dll_path, cfg = _check_paths()

    if splash is not None:
        splash.set_progress(35, "Cleaning old logs...")
    cleanup_old_logs()

    if splash is not None:
        splash.set_progress(55, "Preparing camera backend...")
    # Prefer the C++ energy bridge (real measured radiance) when its DLL is present;
    # otherwise fall back to the flat-C camera (temperature only).
    bridge_dll = str(SDK_DIR / "optris_energy_bridge.dll")
    if OptrisEnergyBridge is not None and os.path.exists(bridge_dll):
        cam = OptrisEnergyBridge(bridge_dll, cfg, frame_factory=FrameBundle)
    else:
        cam = OptrisIR(dll_path, cfg)

    if splash is not None:
        splash.set_progress(80, "Building interface...")
    w = MainWindow(cam)
    w.resize(1500, 900)

    if splash is not None:
        splash.set_progress(100, "Ready")
    w.show()
    if splash is not None:
        splash.close()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
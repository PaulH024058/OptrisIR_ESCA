# © 2026 Paul Hiret style-compatible helper (drop-in module)
# energy_bridge.py
# -----------------------------------------------------------------------------
# ctypes wrapper for optris_energy_bridge.dll (the C++ bridge that exposes the
# Optris ENERGY buffer). Use this INSTEAD of the flat-C connection for the
# camera: it owns the single USB connection and returns BOTH the temperature
# frame (same encoding: t = (raw-1000)/10) and the energy frame.
# -----------------------------------------------------------------------------

import os
import ctypes as C
from pathlib import Path
from typing import Optional, Tuple
import numpy as np


class OptrisEnergyBridge:
    def __init__(self, dll_path: str, config_xml: str, frame_factory=None):
        self.dll_path = str(dll_path)
        self.config_xml = os.path.abspath(config_xml)
        # frame_factory(raw_u16, temp_c_wo_emi, energy_u16) -> FrameBundle-like.
        # Pass main.FrameBundle here to stay type-compatible with the app.
        self.frame_factory = frame_factory
        try:
            os.add_dll_directory(str(Path(dll_path).parent))
        except Exception:
            pass
        # the bridge depends on libirimager.dll; make sure its folder is on the
        # search path too (caller usually already did os.add_dll_directory).
        self.lib = C.WinDLL(self.dll_path)
        self._bind()
        self.connected = False
        self.w = 0
        self.h = 0
        self._thm = None
        self._eng = None
        self.emissivity = 1.0
        self.transmission = 1.0

    def _bind(self):
        self.lib.oeb_init.argtypes = [C.c_char_p]
        self.lib.oeb_init.restype = C.c_int

        self.lib.oeb_get_size.argtypes = [C.POINTER(C.c_int), C.POINTER(C.c_int)]
        self.lib.oeb_get_size.restype = C.c_int

        self.lib.oeb_grab.argtypes = [C.POINTER(C.c_uint16), C.POINTER(C.c_uint16)]
        self.lib.oeb_grab.restype = C.c_int

        self.lib.oeb_get_temp_table.argtypes = [C.POINTER(C.c_double)] * 8
        self.lib.oeb_get_temp_table.restype = C.c_int

        self.lib.oeb_set_radiation_parameters.argtypes = [C.c_float, C.c_float, C.c_float]
        self.lib.oeb_set_radiation_parameters.restype = C.c_int

        self.lib.oeb_set_temp_range.argtypes = [C.c_int, C.c_int]
        self.lib.oeb_set_temp_range.restype = C.c_int

        self.lib.oeb_force_flag.argtypes = []
        self.lib.oeb_force_flag.restype = C.c_int

        self.lib.oeb_terminate.argtypes = []
        self.lib.oeb_terminate.restype = None

    def connect(self):
        xml_dir = os.path.dirname(self.config_xml)          # ...\sdk
        # The <calipath> in generic.xml is relative and prefixed with "sdk\",
        # so it must be resolved against the folder that CONTAINS sdk -- NOT
        # against sdk itself (that would give ...\sdk\sdk\Califiles...).
        # Tip: an absolute <calipath> avoids depending on the working dir.
        cwd_for_cali = os.path.dirname(xml_dir)             # parent of ...\sdk
        old = os.getcwd()
        try:
            if os.path.isdir(cwd_for_cali):
                os.chdir(cwd_for_cali)
            rc = self.lib.oeb_init(self.config_xml.encode("utf-8"))
            if rc != 0:
                raise RuntimeError(f"oeb_init failed rc={rc}")
            w, h = C.c_int(0), C.c_int(0)
            self.lib.oeb_get_size(C.byref(w), C.byref(h))
            self.w, self.h = w.value, h.value
            n = self.w * self.h
            self._thm = (C.c_uint16 * n)()
            self._eng = (C.c_uint16 * n)()
            self.connected = True
            # detector signal only: no object correction folded in
            self.set_radiation_parameters(1.0, 1.0, 23.0)
        finally:
            os.chdir(old)

    def set_radiation_parameters(self, emissivity=1.0, transmissivity=1.0, t_ambient_c=23.0):
        self.emissivity = float(emissivity)
        self.transmission = float(transmissivity)
        self.lib.oeb_set_radiation_parameters(C.c_float(emissivity),
                                              C.c_float(transmissivity),
                                              C.c_float(t_ambient_c))

    def grab(self) -> Tuple[np.ndarray, np.ndarray]:
        """Return (temp_c_wo_emi, energy_u16), both shape (H, W)."""
        if not self.connected:
            raise RuntimeError("not connected")
        thm_ptr = C.cast(self._thm, C.POINTER(C.c_uint16))
        eng_ptr = C.cast(self._eng, C.POINTER(C.c_uint16))
        rc = self.lib.oeb_grab(thm_ptr, eng_ptr)
        if rc != 0:
            raise RuntimeError(f"oeb_grab failed rc={rc}")
        n = self.w * self.h
        thm = np.ctypeslib.as_array(self._thm, shape=(n,)).reshape(self.h, self.w).copy()
        eng = np.ctypeslib.as_array(self._eng, shape=(n,)).reshape(self.h, self.w).copy()
        temp_c = 0.1 * (thm.astype(np.float64) - 1000.0)
        return temp_c, eng

    def capture_one(self):
        """Drop-in for OptrisIR.capture_one(): returns a FrameBundle-like object
        that ALSO carries the real measured energy frame."""
        temp_c, energy = self.grab()
        raw_u16 = (temp_c * 10.0 + 1000.0).astype(np.uint16)  # reconstruct raw enc.
        if self.frame_factory is not None:
            try:
                return self.frame_factory(raw_u16=raw_u16, temp_c_wo_emi=temp_c,
                                          energy_u16=energy)
            except TypeError:
                # factory without energy field (older FrameBundle)
                b = self.frame_factory(raw_u16=raw_u16, temp_c_wo_emi=temp_c)
                setattr(b, "energy_u16", energy)
                return b
        # no factory: minimal duck-typed object
        from types import SimpleNamespace
        return SimpleNamespace(raw_u16=raw_u16, temp_c_wo_emi=temp_c, energy_u16=energy)

    def set_temperature_range(self, tmin: int, tmax: int):
        self.lib.oeb_set_temp_range(int(tmin), int(tmax))

    def trigger_shutter_flag(self):
        if not self.connected:
            raise RuntimeError("not connected")
        rc = self.lib.oeb_force_flag()
        if rc != 0:
            raise RuntimeError(f"force_flag failed rc={rc}")

    def get_temp_table(self) -> dict:
        vals = [C.c_double(0) for _ in range(8)]
        rc = self.lib.oeb_get_temp_table(*[C.byref(v) for v in vals])
        if rc != 0:
            raise RuntimeError(f"oeb_get_temp_table failed rc={rc}")
        keys = ["t1", "t3", "tJunct", "e1", "e3", "eJunct", "lambda", "lambda2"]
        return {k: v.value for k, v in zip(keys, vals)}

    def terminate(self):
        if self.connected:
            try:
                self.lib.oeb_terminate()
            finally:
                self.connected = False
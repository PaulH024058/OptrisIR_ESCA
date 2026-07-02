# © 2026 Paul Hiret style-compatible helper (drop-in module)
# radiance_calibration.py
# -----------------------------------------------------------------------------
# Calibrate the camera ENERGY signal -> absolute in-band radiance [W m^-2 sr^-1].
#
# Background (from the Optris SDK, getTemperatureTableParameters):
#   The camera relates "energy" to temperature through a Planck function at an
#   effective central wavelength, with two operating points and a junction. So
#   energy is the pre-temperature radiometric quantity (single-wavelength Planck
#   radiance, gain+offset), NOT a temperature. It is what the detector measured.
#
#   Energy counts are *approximately* linear in band radiance, but because the
#   camera's internal model is single-wavelength Planck while true band radiance
#   is the integral over the band, the relationship can curve over wide ranges.
#   So we DO NOT assume linearity: we fit it, REPORT the linearity (R^2 +
#   residuals), and fall back to a quadratic if a line is not good enough.
#
# Usage:
#   cal = EnergyRadianceCalibration.from_references(
#             energy_counts=[e1, e2, e3, ...],   # mean energy counts per BB
#             temps_c=[T1, T2, T3, ...])         # blackbody temps in degC
#   print(cal.report())
#   radiance_image = cal.apply(energy_u16_frame)  # W m^-2 sr^-1
# -----------------------------------------------------------------------------

from __future__ import annotations
from dataclasses import dataclass
from typing import Sequence
import numpy as np

# Physical constants (CODATA)
_H = 6.62607015e-34
_C = 2.99792458e8
_K = 1.380649e-23

# PI 450 detector band. NOTE: the microbolometer band is 7.5-13 um. The original
# app integrated 7.5-14 um; keep whichever matches your traceable reference, but
# be consistent. Change here if needed.
BAND_LAMBDA1 = 7.5e-6
BAND_LAMBDA2 = 13.0e-6


def planck_band_radiance(T_kelvin: float,
                         lam1: float = BAND_LAMBDA1,
                         lam2: float = BAND_LAMBDA2,
                         n: int = 1024) -> float:
    """In-band radiance [W m^-2 sr^-1] of a blackbody at T_kelvin."""
    wl = np.linspace(lam1, lam2, n)
    c1 = 2.0 * _H * _C * _C
    c2 = _H * _C / _K
    B = (c1 / wl**5) / (np.exp(c2 / (wl * T_kelvin)) - 1.0)
    return float(np.trapezoid(B, wl))


@dataclass
class EnergyRadianceCalibration:
    coeffs: np.ndarray          # polynomial coeffs (highest power first), radiance = poly(counts)
    degree: int
    r2_linear: float
    rmse: float                 # W m^-2 sr^-1, on the calibration points
    energy_counts: np.ndarray
    radiance_refs: np.ndarray
    temps_c: np.ndarray
    valid: bool = True

    @classmethod
    def from_references(cls,
                        energy_counts: Sequence[float],
                        temps_c: Sequence[float],
                        lam1: float = BAND_LAMBDA1,
                        lam2: float = BAND_LAMBDA2,
                        r2_linear_threshold: float = 0.9995) -> "EnergyRadianceCalibration":
        e = np.asarray(energy_counts, dtype=np.float64)
        t = np.asarray(temps_c, dtype=np.float64)
        if e.size != t.size:
            raise ValueError("energy_counts and temps_c must have the same length")
        if e.size < 2:
            raise ValueError("need at least 2 reference points")
        if np.unique(e).size < e.size:
            raise ValueError("duplicate energy-count readings; references must differ")

        # True in-band radiance of each blackbody reference.
        r = np.array([planck_band_radiance(Ti + 273.15, lam1, lam2) for Ti in t])

        # Always fit a line first and measure how good it is.
        lin = np.polyfit(e, r, 1)
        r_lin = np.polyval(lin, e)
        ss_res = float(np.sum((r - r_lin) ** 2))
        ss_tot = float(np.sum((r - r.mean()) ** 2))
        r2_linear = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0

        # Decide model: keep linear if it's good enough; else go quadratic
        # (only if we have >= 3 points), else stay linear.
        if r2_linear >= r2_linear_threshold or e.size < 3:
            coeffs, degree = lin, 1
        else:
            coeffs, degree = np.polyfit(e, r, 2), 2

        r_fit = np.polyval(coeffs, e)
        rmse = float(np.sqrt(np.mean((r - r_fit) ** 2)))

        return cls(coeffs=coeffs, degree=degree, r2_linear=r2_linear,
                   rmse=rmse, energy_counts=e, radiance_refs=r, temps_c=t)

    def apply(self, energy):
        """Map energy counts (scalar or ndarray) to radiance [W m^-2 sr^-1]."""
        return np.polyval(self.coeffs, np.asarray(energy, dtype=np.float64))

    def report(self) -> str:
        lines = []
        model = "linear" if self.degree == 1 else f"degree-{self.degree} polynomial"
        lines.append(f"Energy->radiance calibration ({self.energy_counts.size} pts, {model} fit)")
        lines.append(f"  linear R^2 = {self.r2_linear:.6f}   fit RMSE = {self.rmse:.4g} W m^-2 sr^-1")
        if self.degree == 1:
            a, b = self.coeffs
            lines.append(f"  radiance = {a:.6e} * counts + {b:.4f}")
            if self.r2_linear < 0.999:
                lines.append("  WARNING: linearity is marginal; add points or use the "
                             "quadratic fit (lower the r2 threshold).")
        else:
            lines.append("  using non-linear fit because energy was NOT linear in radiance:")
            lines.append("  coeffs (high->low) = " +
                         ", ".join(f"{c:.6e}" for c in self.coeffs))
        # Per-point residuals so the user can see which reference is off.
        fit = self.apply(self.energy_counts)
        lines.append("  point residuals (ref - fit):")
        for Ti, ei, ri, fi in zip(self.temps_c, self.energy_counts,
                                   self.radiance_refs, fit):
            lines.append(f"    T={Ti:7.2f}C  counts={ei:9.1f}  "
                         f"ref={ri:9.4f}  resid={ri-fi:+.4g}")
        return "\n".join(lines)

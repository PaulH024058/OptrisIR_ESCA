# © 2026 Paul Hiret style-compatible helper (drop-in module)
# radiance_calibration.py
# -----------------------------------------------------------------------------
# Calibrate the camera ENERGY signal -> absolute in-band radiance [W m^-2 sr^-1]
# (broadband filters) or spectral radiance [W m^-3 sr^-1] (mono/narrowband
# filters), then (for mono filters) invert Planck's law to get temperature.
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
# Usage (broadband filter, the default):
#   cal = EnergyRadianceCalibration.from_references(
#             energy_counts=[e1, e2, e3, ...],   # mean energy counts per BB
#             temps_c=[T1, T2, T3, ...])         # blackbody temps in degC
#   print(cal.report())
#   radiance_image = cal.apply(energy_u16_frame)  # W m^-2 sr^-1
#
# Usage (mono/narrowband filter):
#   filt = FilterDef(name="3.9um", kind="mono", wavelength_um=3.9)
#   cal = EnergyRadianceCalibration.from_references(
#             energy_counts=[e1, e2, e3, ...], temps_c=[T1, T2, T3, ...],
#             filter_def=filt)
#   spectral_radiance = cal.apply(energy_u16_frame)     # W m^-3 sr^-1
#   temp_k = invert_planck_mono(spectral_radiance, filt.wavelength_m)
# -----------------------------------------------------------------------------

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal, Optional, Sequence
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


# Temperature lookup table for planck_band_radiance_map: covers every range
# the camera can report (and then some), at 0.5 K spacing.
_BAND_LUT_T = np.arange(100.0, 3000.0 + 0.5, 0.5)
_band_lut_cache: dict = {}


def _band_lut(lam1: float, lam2: float) -> np.ndarray:
    key = (float(lam1), float(lam2))
    lut = _band_lut_cache.get(key)
    if lut is None:
        wl = np.linspace(lam1, lam2, 1024)
        c1 = 2.0 * _H * _C * _C
        c2 = _H * _C / _K
        chunks = []
        for Tc in np.array_split(_BAND_LUT_T, 16):
            B = (c1 / wl**5) / (np.exp(c2 / (wl[None, :] * Tc[:, None])) - 1.0)
            chunks.append(np.trapezoid(B, wl, axis=1))
        lut = np.concatenate(chunks)
        _band_lut_cache[key] = lut
    return lut


def planck_band_radiance_map(T_kelvin,
                             lam1: float = BAND_LAMBDA1,
                             lam2: float = BAND_LAMBDA2) -> np.ndarray:
    """Vectorized planck_band_radiance for a whole image of temperatures.

    Evaluating the band integral per pixel is too heavy for live frames, so
    it is computed once per band on a 0.5 K temperature grid (cached) and
    linearly interpolated -- the band radiance is smooth in T, so the
    interpolation error (~1e-5 relative) is far below the camera's noise.
    Non-finite temperatures, or ones outside 100-3000 K, map to NaN."""
    T = np.asarray(T_kelvin, dtype=np.float64)
    out = np.full(T.shape, np.nan)
    ok = np.isfinite(T) & (T >= _BAND_LUT_T[0]) & (T <= _BAND_LUT_T[-1])
    out[ok] = np.interp(T[ok], _BAND_LUT_T, _band_lut(lam1, lam2))
    return out


def planck_mono_radiance(T_kelvin, wavelength_m: float):
    """Monochromatic Planck spectral radiance L_lambda [W m^-3 sr^-1] of a
    blackbody at T_kelvin, at a single wavelength. Scalar or ndarray in,
    same shape out. This is the physically correct quantity for a narrowband
    (mono) filter -- NOT a band integral."""
    T = np.asarray(T_kelvin, dtype=np.float64)
    c1 = 2.0 * _H * _C * _C
    c2 = _H * _C / _K
    L = (c1 / wavelength_m**5) / (np.exp(c2 / (wavelength_m * T)) - 1.0)
    return float(L) if np.isscalar(T_kelvin) or T.ndim == 0 else L


def invert_planck_mono(radiance_spectral, wavelength_m: float):
    """Invert monochromatic Planck's law: given spectral radiance
    L [W m^-3 sr^-1] measured at wavelength_m, return temperature [K].
    Scalar or ndarray in, same shape out. Standard closed-form pyrometry
    inversion for a single-wavelength (mono/narrowband filter) measurement."""
    L = np.asarray(radiance_spectral, dtype=np.float64)
    c1 = 2.0 * _H * _C * _C
    c2 = _H * _C / _K
    with np.errstate(divide="ignore", invalid="ignore"):
        T = c2 / (wavelength_m * np.log(c1 / (wavelength_m**5 * L) + 1.0))
    return float(T) if np.isscalar(radiance_spectral) or L.ndim == 0 else T


@dataclass
class FilterDef:
    """Describes a physical filter mounted in front of the camera.

    kind="broadband": the existing band-integrated Planck model (lambda1_um,
      lambda2_um), matching the camera's native unfiltered response.
    kind="mono": a single-wavelength (narrowband) filter; radiance is
      monochromatic spectral radiance and temperature comes from inverting
      Planck's law at wavelength_um.
    """
    name: str
    kind: Literal["broadband", "mono"] = "broadband"
    lambda1_um: float = BAND_LAMBDA1 * 1e6
    lambda2_um: float = BAND_LAMBDA2 * 1e6
    wavelength_um: Optional[float] = None

    @property
    def wavelength_m(self) -> float:
        if self.wavelength_um is None:
            raise ValueError(f"filter '{self.name}' has no wavelength_um (not a mono filter)")
        return self.wavelength_um * 1e-6

    def reference_radiance(self, T_kelvin: float) -> float:
        """True reference radiance for a blackbody at T_kelvin, in whatever
        units this filter's calibration operates in (band radiance for
        broadband, spectral radiance for mono)."""
        if self.kind == "mono":
            return planck_mono_radiance(T_kelvin, self.wavelength_m)
        return planck_band_radiance(T_kelvin, self.lambda1_um * 1e-6, self.lambda2_um * 1e-6)

    def describe(self) -> str:
        if self.kind == "mono":
            return f"{self.name} (mono, {self.wavelength_um:g} um)"
        return f"{self.name} (broadband, {self.lambda1_um:g}-{self.lambda2_um:g} um)"

    def to_dict(self) -> dict:
        return {
            "name": self.name, "kind": self.kind,
            "lambda1_um": self.lambda1_um, "lambda2_um": self.lambda2_um,
            "wavelength_um": self.wavelength_um,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "FilterDef":
        return cls(name=d["name"], kind=d.get("kind", "broadband"),
                    lambda1_um=d.get("lambda1_um", BAND_LAMBDA1 * 1e6),
                    lambda2_um=d.get("lambda2_um", BAND_LAMBDA2 * 1e6),
                    wavelength_um=d.get("wavelength_um"))


DEFAULT_BROADBAND_FILTER = FilterDef(name="Broadband", kind="broadband")


@dataclass
class EnergyRadianceCalibration:
    coeffs: np.ndarray          # polynomial coeffs (highest power first), radiance = poly(counts)
    degree: int
    r2_linear: float
    rmse: float                 # radiance units (W m^-2 sr^-1 broadband, W m^-3 sr^-1 mono), on the calibration points
    energy_counts: np.ndarray
    radiance_refs: np.ndarray
    temps_c: np.ndarray
    filter_def: FilterDef = field(default_factory=lambda: DEFAULT_BROADBAND_FILTER)
    valid: bool = True

    @classmethod
    def from_references(cls,
                        energy_counts: Sequence[float],
                        temps_c: Sequence[float],
                        lam1: float = BAND_LAMBDA1,
                        lam2: float = BAND_LAMBDA2,
                        r2_linear_threshold: float = 0.9995,
                        filter_def: Optional[FilterDef] = None) -> "EnergyRadianceCalibration":
        e = np.asarray(energy_counts, dtype=np.float64)
        t = np.asarray(temps_c, dtype=np.float64)
        if e.size != t.size:
            raise ValueError("energy_counts and temps_c must have the same length")
        if e.size < 2:
            raise ValueError("need at least 2 reference points")
        if np.unique(e).size < e.size:
            raise ValueError("duplicate energy-count readings; references must differ")

        # filter_def wins over the legacy lam1/lam2 kwargs (kept for
        # backward compatibility with existing broadband callers).
        if filter_def is None:
            filter_def = FilterDef(name="Broadband", kind="broadband",
                                    lambda1_um=lam1 * 1e6, lambda2_um=lam2 * 1e6)

        # True reference radiance of each blackbody reference, in the units
        # appropriate for this filter (band radiance vs. spectral radiance).
        r = np.array([filter_def.reference_radiance(Ti + 273.15) for Ti in t])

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
                   rmse=rmse, energy_counts=e, radiance_refs=r, temps_c=t,
                   filter_def=filter_def)

    def apply(self, energy):
        """Map energy counts (scalar or ndarray) to radiance (band radiance
        for broadband filters, spectral radiance for mono filters)."""
        return np.polyval(self.coeffs, np.asarray(energy, dtype=np.float64))

    def report(self) -> str:
        lines = []
        model = "linear" if self.degree == 1 else f"degree-{self.degree} polynomial"
        lines.append(f"Energy->radiance calibration [{self.filter_def.describe()}] "
                     f"({self.energy_counts.size} pts, {model} fit)")
        lines.append(f"  linear R^2 = {self.r2_linear:.6f}   fit RMSE = {self.rmse:.4g}")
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

    def to_dict(self) -> dict:
        return {
            "coeffs": self.coeffs.tolist(),
            "degree": self.degree,
            "r2_linear": self.r2_linear,
            "rmse": self.rmse,
            "energy_counts": self.energy_counts.tolist(),
            "radiance_refs": self.radiance_refs.tolist(),
            "temps_c": self.temps_c.tolist(),
            "filter_def": self.filter_def.to_dict(),
            "valid": self.valid,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "EnergyRadianceCalibration":
        return cls(
            coeffs=np.asarray(d["coeffs"], dtype=np.float64),
            degree=int(d["degree"]),
            r2_linear=float(d["r2_linear"]),
            rmse=float(d["rmse"]),
            energy_counts=np.asarray(d["energy_counts"], dtype=np.float64),
            radiance_refs=np.asarray(d["radiance_refs"], dtype=np.float64),
            temps_c=np.asarray(d["temps_c"], dtype=np.float64),
            filter_def=FilterDef.from_dict(d["filter_def"]),
            valid=bool(d.get("valid", True)),
        )

# OptrisIR: ESCA — User Manual

Version 1.0.0 · University of Basel · Paul Hiret

A Python/PySide6 graphical interface for Optris infrared cameras: live
thermal imaging, ROI analysis, emissivity correction, filter-aware
radiometric calibration, and scientific data export.

**Contact**: Paul Hiret — [paul.hiret@unibas.ch](mailto:paul.hiret@unibas.ch)
— University of Basel

---

## Table of contents

1. [Requirements](#1-requirements)
2. [First launch and camera connection](#2-first-launch-and-camera-connection)
3. [Main window tour](#3-main-window-tour)
4. [Live view, capture, and recording](#4-live-view-capture-and-recording)
5. [Display modes: Temperature / Radiance / Energy](#5-display-modes-temperature--radiance--energy)
6. [Display scale and palette](#6-display-scale-and-palette)
7. [ROI tools](#7-roi-tools)
8. [Filters and calibration](#8-filters-and-calibration)
9. [Emissivity tools](#9-emissivity-tools)
10. [Saving and exporting data](#10-saving-and-exporting-data)
11. [Logging](#11-logging)
12. [Light / Dark theme](#12-light--dark-theme)
13. [Troubleshooting](#13-troubleshooting)
14. [Appendix A — Calculation reference](#appendix-a--calculation-reference)
15. [Appendix B — File format reference](#appendix-b--file-format-reference)

---

## 1. Requirements

- Windows 10/11
- An Optris camera with the `libirimager` Direct SDK, connected by USB
- Python 3.9+ with `PySide6`, `numpy`, `h5py`, `opencv-python`, `matplotlib`,
  and optionally `tifffile` (falls back to a colored TIFF if not installed)
- Each camera needs its own calibration folder under `sdk/Califiles_SN<serial>/`

---

## 2. First launch and camera connection

On first launch, the app copies its bundled `sdk/` folder into
`%APPDATA%\Optris_IR_ESCA\sdk\` (a writable, per-user location — this avoids
needing administrator rights, even if the app itself was installed for all
users). Camera selection edits `<serial>`/`<calipath>` in that copy of
`generic.xml`, never in the read-only install location.

To connect:

![Camera menu — instrument selector](screenshots/09_camera_menu_instrument.png)

1. Open the **Camera** menu. The **Instrument** dropdown at the top
   (auto-populated from the `Califiles_SN*` folders it finds) selects which
   camera serial to use.
2. Click **Connect**, just below it. The status-bar indicator (bottom-right
   of the main window) turns green and reads "Connected".
3. The instrument dropdown locks while connected — **Disconnect** first to
   switch cameras.

If a compiled energy-bridge DLL (`optris_energy_bridge.dll`) is present next
to `libirimager.dll`, the app uses it automatically and also gets the real
measured energy buffer (see [§8](#8-filters-and-calibration)); otherwise it
falls back to the plain temperature-only connection.

---

## 3. Main window tour

![Main window — Temperature mode](screenshots/01_main_window_temperature.png)

- **Menu bar**: File, Camera, Tools, View, Help.
- **Camera menu**: instrument selection + Connect/Disconnect (see
  [§2](#2-first-launch-and-camera-connection)), plus Capture/Live/Record.
- **Toolbar** (top): Live / Capture / Record as one-click icons, then a
  **Save ▾** and **Open ▾** icon button, each opening a dropdown of every
  save/open format, and a **Recompute** icon (see [§10](#10-saving-and-exporting-data)).
- **Left**: the live/loaded image, with a Matplotlib navigation toolbar
  (pan/zoom/cursor readout) above it, and a frame slider below it for
  scrubbing through a recording.
- **Right sidebar**: three compact panels —
  - **Parameters** — emissivity, transmissivity, temperature range, display
    mode, color palette, and the active filter (see [§8](#8-filters-and-calibration)).
  - **Display scale (caxis)** — auto-scaling or a fixed min/max colorbar range.
  - **Measurements** — mean temperature/radiance/energy over the full frame
    or the current ROI, plus ROI shortcuts.
- **Status bar** (bottom): transient log messages on the left, and two small
  permanent indicators on the right — connection state (red/green) and
  recording state (gray/orange).
- **Tools menu**: opens two popup dialogs that used to be permanent sidebar
  panels — **Emissivity tools** ([§9](#9-emissivity-tools)) and
  **Calibration manager** ([§8](#8-filters-and-calibration)). Both are
  non-modal, so you can keep interacting with the live image (e.g. dragging
  an ROI) while they're open.

---

## 4. Live view, capture, and recording

- **Start/Stop Live** (toolbar or `Space`): starts the display timer at a
  fixed frame rate and shows the incoming frames continuously.
- **Capture** (toolbar or `C`): grabs a single frame as the "current" frame
  (usable even without live running).
- **Record toggle** (toolbar or `R`): while live, every displayed frame is
  appended to `self.frames`, buildling up a sequence you can later save as
  an `.h5` or `.irdata` dataset, scrub through with the slider, or export as
  an AVI.

---

## 5. Display modes: Temperature / Radiance / Energy

The **Mode** dropdown in Parameters switches what the image (and the
colorbar, and Mean-value field) shows:

| Mode | What it shows | Screenshot |
|---|---|---|
| **Temperature** | Corrected object temperature (°C) | ![Temperature](screenshots/01_main_window_temperature.png) |
| **Radiance** | Measured or derived radiance (calibration-dependent units) | ![Radiance](screenshots/02_main_window_radiance.png) |
| **Energy** | Raw detector energy counts (uint16), only available via the energy bridge | ![Energy](screenshots/03_main_window_energy.png) |

The exact math behind Temperature and Radiance depends on whether a
calibration is built for the active filter and whether that filter is
broadband or mono — see [§8](#8-filters-and-calibration) and
[Appendix A](#appendix-a--calculation-reference) for the full derivation.

---

## 6. Display scale and palette

- **Auto** (default): the colorbar rescales to the current frame's min/max
  every update.
- Untick **Auto** to fix **Min**/**Max** manually, or click **Freeze from
  frame** to snapshot the current frame's range as the fixed scale.
- **Palette**: any Matplotlib colormap (turbo, inferno, magma, plasma,
  viridis, jet, hot, gray).

---

## 7. ROI tools

![ROI selection](screenshots/04_roi_selection.png)

- **Draw a ROI**: click-drag a rectangle directly on the image. All mean
  values (Temperature/Radiance/Energy) switch to that region.
- **Clear ROI** (or `X`): reverts to full-frame statistics.
- **Add ROI to list**: saves the current rectangle under an auto-generated
  name.
- **ROI list...** (Measurements panel or View menu): a table of every saved
  ROI, with per-row **Select**/**Delete**, inline rename, and a **Refresh**
  button that recomputes mean temperature, mean radiance, and emissivity
  (auto-picking the TC/Planck or BB-radiance method based on the current
  display mode) for every saved ROI at once.

---

## 8. Filters and calibration

### Concept

The energy bridge exposes the camera's raw detector signal (**energy
buffer**, uint16 counts) — the radiometric quantity the SDK itself would
otherwise convert into temperature internally. A **filter** describes what
that raw signal actually represents:

- **Broadband** — the camera's native, unfiltered response, integrated over
  a spectral band (default 7.5–13 µm). This is the default filter, always
  present, and cannot be deleted.
- **Mono** — a single-wavelength (narrowband) filter placed in front of the
  camera. Its calibration and temperature math use monochromatic Planck's
  law at that one wavelength instead of a band integral (see
  [Appendix A](#appendix-a--calculation-reference)).

Each filter has its own independent calibration, saved to disk per camera
serial (see [Appendix B](#appendix-b--file-format-reference)), so switching
the **Active filter** dropdown in Parameters instantly switches which
calibration is applied to Radiance/Temperature — no need to rebuild anything
when you swap back and forth.

Saved filters and calibrations are **loaded automatically** from disk at
startup and again every time you click **Connect** (which re-reads them for
the camera selected in the Camera dropdown). Only the calibrations saved for
that camera's serial are visible; another camera's calibrations are never
applied.

### Building a calibration

Open **Tools → Calibration manager...**:

![Calibration manager](screenshots/06_calibration_manager_dialog.png)

1. **New filter...** to define a filter if you haven't already (name, kind,
   band or wavelength):

   ![New filter dialog](screenshots/07_new_filter_dialog.png)

   Pick it in the **Active filter** dropdown (Parameters box) once created.
2. Point the camera (through the filter, if mono) at a blackbody at a known
   temperature. Enter that temperature in **BB Temp (°C)**.
3. Click **Grab reference @ T (ROI/full)** — records the mean energy count
   over the current ROI (or the whole frame if no ROI is set) at that
   temperature. This requires the **energy bridge**: frames acquired without
   it have no energy buffer, and the button refuses with a warning. The
   reference points themselves are kept in memory only — they are written
   to disk when you build the calibration, not before.
4. Repeat step 2–3 for at least 2 (ideally 3–5) different blackbody
   temperatures spanning your range of interest.
5. Click **Build calibration**. The fit (linear, or quadratic if a line
   isn't good enough — see [Appendix A](#appendix-a--calculation-reference))
   is reported with its R² and residuals, and is **automatically saved to
   disk** for this camera + filter.
6. **Clear points** discards the in-progress reference points and unloads
   the built calibration for the active filter **for the current session
   only**, reverting Radiance to the temperature-derived fallback. It does
   **not** delete the saved calibration file: the previous calibration is
   loaded again at the next startup or **Connect**. To replace it, build a
   new calibration (this overwrites the file). To remove it permanently,
   delete the filter (**Delete filter**, which deletes its file), or — for
   the built-in Broadband filter, which can't be deleted — delete
   `Broadband.json` from the calibration store
   ([Appendix B.3](#b3-calibration-store)) while the app is closed.

Until a filter has a calibration, Radiance mode falls back to a
temperature-derived in-band Planck estimate rather than a real measurement
— the calibration status label makes this explicit.

---

## 9. Emissivity tools

Open **Tools → Emissivity tools...**:

![Emissivity tools](screenshots/05_emissivity_tools_dialog.png)

Two independent ways to back out a target's real emissivity, both filter-aware:

- **Thermocouple / Planck** (top half): enter the true temperature read from
  a contact thermocouple, click **Compute emissivity (Planck...)**. Needs no
  radiometric calibration for a broadband filter (the camera's own
  calibration constants cancel out); for a mono filter it needs that
  filter's calibration to be built first.
- **Blackbody radiance input** (bottom half): enter a known blackbody
  radiance value (or click **Fill BB radiance from T** to compute it
  automatically from a source temperature, using the active filter's
  physics) and click **Compute emissivity (Blackbody radiance input)**.
  Works uncalibrated for a broadband filter (via the temperature-derived
  fallback radiance); for a mono filter it needs that filter's calibration.

Both methods account for the transmissivity (τ) spin box the same way, so
they give the same ε for the same target.

See [Appendix A](#appendix-a--calculation-reference) for the exact formulas.

---

## 10. Saving and exporting data

Every format below is reachable from the **File** menu and from the
toolbar's **Save ▾**/**Open ▾** dropdown icons.

| Format | Contents | Notes |
|---|---|---|
| **Save/Open .h5** | `raw_u16`, `temp_c_wo_emi` (+ display settings as attrs) | Lightweight, kept for backward compatibility |
| **Save/Open unified dataset (.irdata)** | `raw_u16`, `energy_u16`, `temp_c_wo_emi`, plus the **derived** `radiance`/`temperature_corrected`, plus the exact filter + calibration used (as JSON attrs) | The recommended format — see below |
| **Save CSV** (Temp corrected / RAW / Temp woEmi / Energy) | Single current frame, one array per file | Simple, universal |
| **Save TIFF (single frame)** | Scientific float32 TIFF (or 8-bit colored fallback) | For ImageJ/Fiji-style tools |
| **Export AVI** | Colormap-rendered video of the whole recording | For quick visual review, not quantitative |

### Why `.irdata` and "Recompute from active calibration"

Because raw energy counts are always preserved alongside the derived
radiance/temperature, a `.irdata` recording can be **reprocessed later** if
you improve or rebuild a filter's calibration, without redoing the
acquisition.

**What opening a `.irdata` does.** Opening the file restores the filter and
calibration that were active when it was saved, so it displays exactly what
it displayed then:

- the file's filter becomes the active filter (if no filter of that name
  exists for the current camera, it is added to the dropdown for this
  session only — it is not saved to disk);
- the file's calibration **replaces, in memory**, the calibration of the
  filter with the same name. Your saved calibration file on disk is not
  touched.

**Reprocessing with your current saved calibration.** Because of the above,
clicking **Recompute from active calibration** straight after opening a file
just re-applies the file's *own* calibration and gives back the same
numbers. To use the newer calibration saved on disk instead:

1. Open the `.irdata` file.
2. Make sure the right camera is selected in the Camera dropdown, then
   click **Connect**. This re-loads that camera's saved filters and
   calibrations from disk, replacing the one taken from the file. The
   recording stays loaded; the camera does not need to be plugged in (if it
   isn't, dismiss the connection error — the calibrations were reloaded
   before the connection attempt).
3. Check the calibration status label in the Calibration manager shows the
   calibration you expect, and that the correct filter is active.
4. Click **Recompute from active calibration** (File menu or toolbar icon).
   `radiance`/`temperature_corrected` are regenerated from the stored
   `energy_u16`.
5. Save the result as a new `.irdata` if you want to keep it. The new file
   records the calibration that was actually used.

Recompute needs the stored energy buffer: recordings saved without the
energy bridge cannot be reprocessed.

### MATLAB compatibility

Both `.h5` and `.irdata` files are plain HDF5 (via `h5py`) — MATLAB's
`h5read`/`h5info`/`h5readatt` open them natively, no conversion needed. The
calibration/filter metadata in `.irdata` is stored as JSON strings, decodable
in MATLAB with the built-in `jsondecode`.

---

## 11. Logging

Every logged event is written to a daily file at
`%APPDATA%\Optris_IR_ESCA\logs\Optris_IR_ESCA_YYYYMMDD.log`, and flashed
briefly in the status bar. Access the folder directly via **Help → Open log
folder**.

**Automatic cleanup**: on every app startup, log files older than **30
days** are deleted automatically, so the logs folder never grows without
bound. This is a simple age-based cutoff (no manual action needed); a file
that doesn't match the expected daily-log naming pattern falls back to its
filesystem modified-date instead of being skipped.

---

## 12. Light / Dark theme

**View → Light mode / Dark mode** switches both the color palette and a
matching stylesheet, sourced from the **University of Basel** Qt design
system (`styles/basel-light.qss` / `styles/basel-dark.qss`): mint
(`#A5D7D2`) as the shared accent for focus/hover/pressed/selection states,
anthracite (`#2D373C`) as the primary text/chrome color in Light (near-white
in Dark), and Georgia for section headings against a Helvetica Neue body
font. Light is the default on launch.

![Dark theme](screenshots/08_dark_theme.png)

---

## 13. Troubleshooting

- **`ERROR [OpFlag.cpp:410] ImagerError_FlagTooShort` in the console** —
  comes from Optris's own `libirimager.dll`, not this app (it isn't written
  to the app's log file). It means the camera's automatic shutter/flag
  recalibration cycle (`<autoflag>` in `generic.xml`, minimum interval 15 s)
  was requested again before that interval elapsed — the SDK just skips it
  and retries later. Doesn't affect the live image or measurements.
- **A second camera doesn't connect** — check it has its own
  `sdk/Califiles_SN<serial>/` folder and is selected in the Camera dropdown
  before connecting.
- **Radiance mode looks like raw counts / doesn't change with emissivity** —
  no calibration has been built yet for the active filter; it's showing the
  temperature-derived in-band Planck fallback (Temperature mode is unaffected by this — it
  always uses the emissivity/transmissivity correction). Build a
  calibration ([§8](#8-filters-and-calibration)).
- **Mono filter temperature looks wrong/extreme** — the calibration's
  reference points must be built at temperatures relevant to your working
  range; extrapolating the fit far outside the calibrated range amplifies
  errors, especially with a quadratic fit.

---

## Appendix A — Calculation reference

All formulas below match the implementation in `radiance_calibration.py`
and `main.py` exactly, as of this manual's writing.

### A.1 Band-integrated Planck radiance (broadband filter)

For a blackbody at temperature `T` (kelvin), in-band radiance over
`[λ₁, λ₂]`:

```
B(λ, T) = c1 / λ⁵ / (exp(c2 / (λ·T)) − 1)      [W·m⁻²·sr⁻¹·m⁻¹]
L_band(T) = ∫_{λ1}^{λ2} B(λ, T) dλ              [W·m⁻²·sr⁻¹]   (trapezoidal, 1024 points)

c1 = 2·h·c²,   c2 = h·c / k_B
h = 6.62607015e-34 J·s,  c = 2.99792458e8 m/s,  k_B = 1.380649e-23 J/K
```

Default band: `λ1 = 7.5 µm`, `λ2 = 13.0 µm` (configurable per broadband filter).

### A.2 Monochromatic Planck radiance (mono filter)

Same `B(λ, T)` formula, evaluated at a single wavelength (not integrated):

```
L_mono(T) = c1 / λ⁵ / (exp(c2 / (λ·T)) − 1)     [W·m⁻³·sr⁻¹]
```

Note the different units from A.1 (spectral radiance per unit wavelength,
not integrated band radiance) — a mono filter's calibration fits energy
counts to *this* quantity, not W·m⁻²·sr⁻¹.

### A.3 Inverting Planck's law (mono filter temperature)

Given a measured spectral radiance `L` at wavelength `λ`, solved in closed form:

```
T = c2 / (λ · ln(c1/(λ⁵·L) + 1))
```

This is the standard single-wavelength ("monochromatic pyrometer")
inversion — used only when the active filter is `mono` and it has a valid
calibration.

### A.4 Energy → radiance calibration fit

Given N reference points `(energy_counts_i, T_i)` from a blackbody:

1. Compute the true reference radiance for each point using A.1 (broadband
   filter) or A.2 (mono filter): `r_i = Ref(T_i)`.
2. Fit a **line** `r = a·counts + b` (least squares) and compute its R².
3. **Keep the line** if `R² ≥ 0.9995` or fewer than 3 points are available;
   otherwise **re-fit as a quadratic** `r = a·counts² + b·counts + c`.
4. Report R², RMSE, and per-point residuals so you can see which reference
   point (if any) is off.

`cal.apply(energy)` evaluates this fitted polynomial on new energy counts to
get calibrated radiance.

### A.5 Radiance and temperature in `_bundle_view` (what the app actually displays)

Let `eps`/`tau` be the emissivity/transmissivity spin box values, `cal` the
active filter's calibration (if built and valid), `energy` the current
frame's energy buffer.

**Radiance:**
```
if cal is valid and energy available:
    radiance = cal.apply(energy) / tau                      # real measured
else:
    radiance = Ref_band(T_sdk_broadband + 273.15) / tau      # fallback (A.1)
```

The fallback uses the active filter's band (the default 7.5–13 µm band
when a mono filter is active, for display only). It is in the same units
as `Ref(T)` [W m⁻² sr⁻¹], so the blackbody emissivity method (A.7) stays
consistent without a calibration.

**Temperature:**
```
if active filter is mono AND cal is valid:
    L_bb_equiv = cal.apply(energy) / (eps · tau)
    T = invert_planck_mono(L_bb_equiv, wavelength)  − 273.15      # Appendix A.3
else:
    T_k = T_sdk_broadband + 273.15
    corr = (eps · tau)^0.25
    T = T_k / corr  − 273.15                                      # Stefan-Boltzmann-style correction
```

`T_sdk_broadband` is the camera SDK's own emissivity=1 thermal channel
(`temp_c_wo_emi`) — the camera's internal Planck-based temperature
computation, always reported as if emissivity/transmissivity were 1.

### A.6 Emissivity — Thermocouple/Planck method

```
L_true = Ref(T_true)                    # A.1 or A.2, T_true = thermocouple reading
L_cam  = Ref(T_cam_eps1)                # broadband filter: camera's own eps=1 reading
       = mean(cal.apply(energy))        # mono filter: calibrated measured radiance directly
eps = L_cam / (tau · L_true)
```

The detector sees `tau · eps · Ref(T_true)`, hence the `tau` — the same
correction the blackbody method gets through A.5's `/ tau`.

For a broadband filter this needs no calibration at all — the same band
integral is applied to both sides, so the camera's internal calibration
constants cancel out. For a mono filter, the calibrated energy buffer stands
in directly (there is no equivalent "broadband channel" once a filter
narrows the spectral response).

### A.7 Emissivity — Blackbody radiance method

```
eps = measured_radiance_in_ROI / BB_radiance
```

Where `measured_radiance_in_ROI` comes from A.5, and `BB_radiance` is either
typed in directly or filled automatically via **Fill BB radiance from T**,
which computes `Ref(T_source)` (A.1/A.2) for the active filter.

---

## Appendix B — File format reference

### B.1 Legacy `.h5`

Top-level attrs: `emissivity`, `transmission`, `mode`, `palette`,
`scale_auto`, `scale_min`, `scale_max`, `roi` (int32[4], optional).

Datasets: `temp_c_wo_emi` (N,H,W float64), `raw_u16` (N,H,W uint16, optional).

### B.2 Unified `.irdata`

Same attrs as B.1, plus: `format` (`"OptrisIR_ESCA_irdata_v1"`),
`camera_serial`, `active_filter` (JSON string of the `FilterDef`),
`calibration` (JSON string of the `EnergyRadianceCalibration`, or empty if
none was active).

Datasets: `temp_c_wo_emi`, `raw_u16` (optional), `energy_u16` (optional),
`radiance` (derived, N,H,W float64), `temperature_corrected` (derived,
N,H,W float64).

### B.3 Calibration store

One JSON file per camera serial + filter name, at
`%APPDATA%\Optris_IR_ESCA\calibrations\SN<serial>\<filter_name>.json`:

```json
{
  "filter": {"name": "...", "kind": "broadband|mono",
             "lambda1_um": 7.5, "lambda2_um": 13.0, "wavelength_um": null},
  "calibration": {"coeffs": [...], "degree": 1, "r2_linear": 0.999,
                  "rmse": 0.01, "energy_counts": [...], "radiance_refs": [...],
                  "temps_c": [...], "filter_def": {...}, "valid": true}
}
```

`"calibration"` is `null` until a calibration has actually been built for
that filter.

---

## Author & contact

Paul Hiret — University of Basel — 2026
Contact: [paul.hiret@unibas.ch](mailto:paul.hiret@unibas.ch)

Licensed under CC BY-NC 4.0 (see [README.md](../README.md) and `LICENSE`).

# OptrisIR_ESCA

A Python-based graphical user interface (GUI) for **Optris infrared cameras**, developed for research and laboratory use at the **University of Basel**.

This application provides a workflow for thermal imaging, including live view, recording, multi-ROI analysis, emissivity correction, scientific data export, and visualization tools.

## Installer

A compiled and compressed installer is available as OptrisIR_ESCA_setup.exe

## Camera and SDK

the SDK headers and library need to be download from: https://github.com/Optris/irdirectsdk_downloads/tree/main 
When download the structure is given below.

## License

This project is licensed under the **Creative Commons Attribution–NonCommercial 4.0 International (CC BY-NC 4.0)** license.

Commercial use is not permitted without explicit permission from the author.


---

## ✨ Features

- 🔴 **Live thermal imaging**
- 📸 **Single-frame capture**
- 🎥 **Video recording & AVI export**
- 🔍 **Zoom / pan / cursor readout** (Matplotlib toolbar)
- 📐 **ROI selection** with live statistics
- 📋 **ROI list** — save multiple named ROIs and reuse them
- 📷 **Multi-camera support** — pick the instrument from the Camera menu, no manual XML editing
- 🌡️ **Emissivity & transmissivity correction**
- 🔬 **Two emissivity estimation methods** — thermocouple/Planck (Temperature mode) and blackbody radiance input (Radiance mode)
- 🌈 **Three display modes** — Temperature, Radiance, and raw **Energy** (detector counts)
- ⚡ **Real measured radiance** via an optional C++ energy bridge (see below)
- 🎯 **Filters & calibration manager** — broadband and mono (single-wavelength) filters, each with its own persisted energy→radiance calibration (Tools menu)
- 💽 **Unified `.irdata` recordings** — energy + radiance + temperature + the exact calibration used, saved together so a recording can be reprocessed later if calibration improves ("Recompute from active calibration")
- 🎨 **Multiple color palettes** (Matplotlib colormaps)
- 📊 **Dynamic colorbar (auto / fixed scale)**
- 💾 **Export formats**:
  - CSV (RAW, temperature without emissivity, corrected temperature, energy)
  - HDF5 datasets (legacy `.h5` and unified `.irdata`)
  - Scientific TIFF (float32)
- 🎓 **University of Basel styling** — a dedicated Qt design system (mint/anthracite, Georgia headings), Light/Dark, with a custom app icon and an animated startup splash screen
- 🧭 **Menu bar** (File / Camera / Tools / View / Help) + a compact icon toolbar
- 📄 **Full local user manual** (Markdown + PDF, with screenshots and the underlying calculations) — see [docs/USER_MANUAL.md](docs/USER_MANUAL.md)
- 🧹 **Automatic log cleanup** — daily logs older than 30 days are pruned on every startup
- 📦 **Portable paths** (works across computers)
- 🪟 **Windows executable support (PyInstaller)**

---

## 🖥️ System Requirements

- **Windows 10 / 11**
- **Python 3.9+**
- Optris camera with **libirimager SDK**
- USB connection (Direct SDK mode)

---

## 📦 Python Dependencies

Install required packages with:

```bash
pip install PySide6 numpy h5py opencv-python matplotlib tifffile

IRCameraPython/
│
├── main.py
├── icon.ico
├── splash_bg.png
├── README.md
├── LICENSE
│
└── sdk/
    ├── generic.xml
    ├── Formats.def
    ├── Califiles_SNxxxx/
    └── x64/
        └── libirimager.dll

```

---

## 📷 Multiple cameras

If you have more than one Optris camera, each one needs its own calibration
folder under `sdk/`, named after its serial number:

```
sdk/
├── generic.xml
├── Califiles_SN25102049/
├── Califiles_SN17112139/
└── ...
```

The **Instrument** dropdown at the top of the **Camera** menu is filled in
automatically from these `Califiles_SN*` folders — no need to open
`generic.xml` by hand. Pick the camera you want to use, then click
**Connect** (just below it in the same menu): the app rewrites the
`<serial>` and `<calipath>` entries in `sdk/generic.xml` for you (all other
settings and comments in that file are left untouched) before initializing
the SDK. The dropdown is locked while a camera is connected — **Disconnect**
first to switch. Connection and recording state are shown as small
indicators in the status bar at the bottom of the window.

---

## 📐 ROI tools

- **Draw a ROI**: left-click and drag a rectangle on the image. Mean
  temperature/radiance over that region update live.
- **Clear ROI**: removes the active rectangle and reverts measurements to the
  full frame.
- **Add ROI to list**: saves the currently drawn ROI under an auto-generated
  name (`ROI 1`, `ROI 2`, ...).
- **ROI list...** (button or *View* menu): opens a window listing every saved
  ROI, where you can:
  - **Select** a ROI to make it active again (redraws it on the image),
  - **Delete** a ROI,
  - rename a ROI by editing its name directly in the table,
  - **Refresh** to recompute, for every saved ROI at once, the mean
    temperature, mean radiance, and emissivity (see below).

---

## 🔬 Emissivity tools

Two independent ways to back out the real emissivity of a target, both
available from **Tools → Emissivity tools...** and, per-ROI, from the ROI
list — and both filter-aware (see *Filters & calibration* below):

- **Thermocouple / Planck** (`ε (Planck)`): enter the true temperature read
  from a contact thermocouple. The app compares the camera's own
  emissivity=1 reading in the ROI against the true temperature, both
  converted through Planck's law over the active filter's band (or, for a
  mono filter, its single wavelength), and derives
  `ε = Ref(T_camera@ε=1) / Ref(T_true)`. For a broadband filter this needs no
  radiometric calibration — it works with any camera.
- **Blackbody radiance input** (`ε (BB)`): enter a known blackbody radiance
  value directly (or auto-fill it from a source temperature) and the app
  divides the measured radiance in the ROI by it.

In the **ROI list**, the method used for the `eps` column is picked
automatically from the app's current display mode: **Temperature** mode uses
the thermocouple/Planck method, **Radiance**/**Energy** mode uses the
blackbody radiance method. The column also shows which method was applied.

---

## 🎯 Filters & calibration

Open **Tools → Calibration manager...** to build an energy→radiance
calibration for the active filter:

- **Broadband** — the camera's native, unfiltered response over a spectral
  band (default 7.5–13 µm). Always present, can't be deleted.
- **Mono** — a single-wavelength (narrowband) filter; temperature comes from
  inverting Planck's law at that one wavelength instead of a band integral.

Point the camera at a blackbody at a known temperature, grab a reference
point, repeat for a few temperatures, then build the calibration (linear fit,
falling back to quadratic if a line isn't good enough). Each filter's
calibration is saved to disk per camera serial and applies automatically
whenever that filter is selected again. Full walkthrough with screenshots
and the exact formulas: [docs/USER_MANUAL.md](docs/USER_MANUAL.md).

---

## ⚡ Real measured radiance (energy bridge)

By default, "radiance" is derived mathematically from the camera's
temperature reading. For real measured radiometric data (the actual
detector energy signal, not a temperature-derived estimate), the app can use
an optional C++ bridge (`optris_energy_bridge.dll`) that exposes the SDK's
energy buffer, plus the calibration above to convert raw counts to physical
units. Building and wiring up the bridge is documented separately in
[INTEGRATION.md](INTEGRATION.md). If the bridge DLL isn't present, the app
falls back to the temperature-only connection automatically.

---

## 💽 Saving and reprocessing

- **`.h5`** — lightweight, raw + temperature only (backward compatible).
- **`.irdata`** — the recommended unified format: raw energy, radiance,
  temperature, and the exact filter + calibration used, all in one file.
  Because the raw energy is always kept, a recording can be **reprocessed**
  later with an improved calibration via **Recompute from active
  calibration**, without needing the camera again.
- CSV (per-frame: temperature, raw, energy), scientific TIFF, and AVI export
  are also available from the toolbar's **Save ▾** menu.

---

## 📖 User Manual

A full local manual — every feature, screenshots, and the underlying
calculations (Planck radiance, calibration fitting, emissivity formulas) —
is available at:

👉 [docs/USER_MANUAL.md](docs/USER_MANUAL.md) (also as [docs/USER_MANUAL.pdf](docs/USER_MANUAL.pdf))

You can also open it from within the app via:

Help → User manual

## 📄 Logging

Application logs are written to:

%APPDATA%\Optris_IR_ESCA\logs\

(one log file per day; files older than 30 days are deleted automatically
on each startup)

Accessible from the menu:

Help → Open log folder

---

## 🩺 Troubleshooting

- **`ERROR [OpFlag.cpp:410] ImagerError_FlagTooShort` in the console** — this
  comes from Optris's own `libirimager.dll`, not from this app (it isn't
  written to the app's log file). It means the camera's automatic
  shutter/flag recalibration cycle (`<autoflag>` in `generic.xml`, minimum
  interval 15 s by default) was requested again before that interval had
  elapsed — usually from fast internal chip-temperature drift. The SDK just
  skips that cycle and retries later; it does not affect the live image or
  measurements, and is safe to ignore.
- **A second camera doesn't connect** — check it has its own
  `sdk/Califiles_SN<serial>/` calibration folder (see *Multiple cameras*
  above) and select it from the **Camera** menu's Instrument dropdown before
  connecting.
- **Radiance mode looks like raw counts** — no calibration has been built
  yet for the active filter; see *Filters & calibration* above.

---

## 📦 Packaging as Windows Executable

The application can be bundled using PyInstaller.

Example (one-folder build):

pyinstaller --noconfirm --clean ^
  --name OptrisIR_GUI ^
  --windowed ^
  --icon icon.ico ^
  --add-data "sdk;sdk" ^
  --add-data "splash_bg.png;." ^
  --add-data "icon.ico;." ^
  --add-data "docs;docs" ^
  --add-binary "sdk\\x64\\libirimager.dll;sdk\\x64" ^
  main.py

## ⚖️ License

This project is licensed under the
Creative Commons Attribution–NonCommercial 4.0 International (CC BY-NC 4.0) license.

✔️ Free for academic & non-commercial use

❌ Commercial use requires explicit permission

See the LICENSE
 file for full terms.

## 👤 Author

Paul Hiret
University of Basel
2026
Contact: [paul.hiret@unibas.ch](mailto:paul.hiret@unibas.ch)

## 🧠 Disclaimer

This software is provided as-is for research purposes.
The author assumes no responsibility for incorrect measurements, misuse, or hardware damage.

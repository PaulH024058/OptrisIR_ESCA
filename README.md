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
- 📷 **Multi-camera support** — switch cameras from a dropdown, no manual XML editing
- 🌡️ **Emissivity & transmissivity correction**
- 🔬 **Two emissivity estimation methods** — thermocouple/Planck (Temperature mode) and blackbody radiance input (Radiance mode)
- ⚡ **Real measured radiance** via an optional C++ energy bridge (see below)
- 🎨 **Multiple color palettes** (Matplotlib colormaps)
- 📊 **Dynamic colorbar (auto / fixed scale)**
- 💾 **Export formats**:
  - CSV (RAW, temperature without emissivity, corrected temperature)
  - HDF5 datasets
  - Scientific TIFF (float32)
- 🌓 **Light / Dark mode**
- 🧭 **Menu bar** (File / Camera / View / Help)
- 📄 **Integrated user manual link**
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
├── splash.png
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

The **Camera** dropdown in the *Connection* panel is filled in automatically
from these `Califiles_SN*` folders — no need to open `generic.xml` by hand.
Pick the camera you want to use, then click **Connect**: the app rewrites the
`<serial>` and `<calipath>` entries in `sdk/generic.xml` for you (all other
settings and comments in that file are left untouched) before initializing
the SDK. The dropdown is locked while a camera is connected — disconnect
first to switch.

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
available in the *Emissivity tools* panel and, per-ROI, from the ROI list:

- **Thermocouple / Planck** (`ε (Planck)`): enter the true temperature read
  from a contact thermocouple. The app compares the camera's own
  emissivity=1 reading in the ROI against the true temperature, both
  converted through Planck's law integrated over the camera's spectral band
  (7.5–14 µm), and derives `ε = PlanckBand(T_camera@ε=1) / PlanckBand(T_true)`.
  This needs no radiometric calibration — it works with any camera.
- **Blackbody radiance input** (`ε (BB)`): enter a known blackbody radiance
  value directly (e.g. from a calibrated reference source) and the app
  divides the measured radiance in the ROI by it.

In the **ROI list**, the method used for the `eps` column is picked
automatically from the app's current display mode: **Temperature** mode uses
the thermocouple/Planck method, **Radiance** mode uses the blackbody
radiance method. The column also shows which method was applied.

---

## ⚡ Real measured radiance (energy bridge)

By default, "radiance" is derived mathematically from the camera's
temperature reading. For real measured radiometric data (the actual
detector energy signal, not a temperature-derived estimate), the app can use
an optional C++ bridge (`optris_energy_bridge.dll`) that exposes the SDK's
energy buffer, plus an N-point calibration to convert raw counts to
W·m⁻²·sr⁻¹. Building and wiring up the bridge is documented separately in
[INTEGRATION.md](INTEGRATION.md). If the bridge DLL isn't present, the app
falls back to the temperature-only connection automatically.

---

## 📖 User Manual

A detailed user procedure is available here:

👉 IRCamera Imager UB – User Procedure
https://www.notion.so/paulhiret/IRCamera-Imager-UB-User-Procedure-2735aa0ff72f80b58024c86f0eb73271

You can also access it from within the app via:

Help → User manual

## 📄 Logging

Application logs are written to:

%APPDATA%\Optris IR GUI\logs\


(one log file per day)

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
  above) and select it from the Camera dropdown before connecting.

---

## 📦 Packaging as Windows Executable

The application can be bundled using PyInstaller.

Example (one-folder build):

pyinstaller --noconfirm --clean ^
  --name OptrisIR_GUI ^
  --windowed ^
  --icon icon.ico ^
  --add-data "sdk;sdk" ^
  --add-data "splash.png;." ^
  --add-data "icon.ico;." ^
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

## 🧠 Disclaimer

This software is provided as-is for research purposes.
The author assumes no responsibility for incorrect measurements, misuse, or hardware damage.

// optris_energy_bridge.cpp
// -----------------------------------------------------------------------------
// Minimal C++ -> C bridge that exposes the Optris C++ IRImager ENERGY buffer
// (the real measured radiometric signal) to a ctypes client, because the flat
// C API (libirimager.dll / evo_irimager_*) has NO energy accessor -- it only
// returns temperature that the SDK already computed from energy internally.
//
// Build (Windows, x64, MSVC) against the SAME Direct SDK your camera uses:
//   cl /LD /EHsc /std:c++14 optris_energy_bridge.cpp ^
//      /I "<SDK>\include" "<SDK>\lib\x64\libirimager.lib" ^
//      /Fe:optris_energy_bridge.dll
//   (or use the CMakeLists provided)
//
// One connection only: this bridge OWNS the camera connection. Do not also
// connect via the flat C API at the same time -- a single USB camera cannot be
// opened twice. This bridge returns BOTH the temperature frame (same uint16
// encoding as the C API: t = (raw-1000)/10) AND the energy frame.
//
// API verified against Direct SDK 8.9.3 docs/examples:
//   IRDeviceParamsReader::readXML, IRDevice::IRCreateDevice, IRImager::init,
//   dev->startStreaming/getFrame/getRawBufferSize, imager.process,
//   imager.getEnergyBuffer, imager.getTemperatureTableParameters.
// The thermal frame is captured via setThermalFrameCallback (OO examples,
// e.g. irimagerShowOOP). If your header names it differently, adjust that line.
// -----------------------------------------------------------------------------

#include <cstring>
#include <string>
#include <vector>
#include <mutex>
#if defined(_WIN32)
  #include <windows.h>
#endif

#include "IRDevice.h"
#include "IRImager.h"
#include "IRLogger.h"

using namespace evo;

// The SDK's readXML expects const Tchar*, where Tchar is char OR wchar_t
// depending on whether the SDK was built Unicode. Convert a UTF-8 char* path
// to the right type at compile time.
namespace {
template <typename T> struct XmlArg;
template <> struct XmlArg<char> {
    std::string s;
    explicit XmlArg(const char* p) : s(p ? p : "") {}
    const char* get() const { return s.c_str(); }
};
template <> struct XmlArg<wchar_t> {
    std::wstring s;
    explicit XmlArg(const char* p) {
#if defined(_WIN32)
        if (p) {
            int n = MultiByteToWideChar(CP_UTF8, 0, p, -1, nullptr, 0);
            if (n > 0) { s.resize(n - 1); MultiByteToWideChar(CP_UTF8, 0, p, -1, &s[0], n); }
        }
#endif
    }
    const wchar_t* get() const { return s.c_str(); }
};
} // namespace

#if defined(_WIN32)
  #define OEB_API extern "C" __declspec(dllexport)
#else
  #define OEB_API extern "C" __attribute__((visibility("default")))
#endif

namespace {

struct Bridge {
    IRDevice*       dev = nullptr;
    IRImager        imager;
    IRDeviceParams  params;

    unsigned int    w = 0, h = 0;
    std::vector<unsigned char>  raw;       // UVC raw buffer
    std::vector<unsigned short> thermal;   // latest temperature frame (uint16)
    std::vector<unsigned short> energy;    // latest energy frame (uint16)
    bool            thermalReady = false;
    std::mutex      mtx;
};

Bridge* g = nullptr;

// Thermal-frame callback: stash the temperature frame. 'arg' is the Bridge*
// we pass to imager.process(raw, arg).
void __CALLCONV onThermal(unsigned short* data, unsigned int w, unsigned int h,
                          IRFrameMetadata /*meta*/, void* arg) {
    Bridge* b = static_cast<Bridge*>(arg);
    if (!b) return;
    const size_t n = static_cast<size_t>(w) * h;
    if (b->thermal.size() != n) b->thermal.resize(n);
    std::memcpy(b->thermal.data(), data, n * sizeof(unsigned short));
    b->thermalReady = true;
}

} // namespace

// Returns 0 on success.
OEB_API int oeb_init(const char* xml_config) {
    if (g) return 0;  // already initialised
    IRLogger::setVerbosity(IRLOG_ERROR, IRLOG_OFF);

    Bridge* b = new Bridge();
    XmlArg<Tchar> xml(xml_config);
    if (!IRDeviceParamsReader::readXML(xml.get(), b->params)) {
        delete b; return -1;
    }
    b->dev = IRDevice::IRCreateDevice(b->params);
    if (!b->dev) { delete b; return -2; }

    if (!b->imager.init(&b->params, b->dev->getFrequency(), b->dev->getWidth(),
                        b->dev->getHeight(), b->dev->controlledViaHID())) {
        delete b->dev; delete b; return -3;
    }
    b->w = b->imager.getWidth();
    b->h = b->imager.getHeight();
    if (b->w == 0 || b->h == 0) { delete b->dev; delete b; return -4; }

    b->imager.setThermalFrameCallback(onThermal);   // OO callback registration

    if (b->dev->startStreaming() != 0) { delete b->dev; delete b; return -5; }

    b->raw.resize(b->dev->getRawBufferSize());
    b->thermal.resize(static_cast<size_t>(b->w) * b->h);
    b->energy.resize(static_cast<size_t>(b->w) * b->h);

    // Initial shutter cycle for a clean baseline.
    b->imager.forceFlagEvent(1000.0);
    g = b;
    return 0;
}

OEB_API int oeb_get_size(int* w, int* h) {
    if (!g) return -1;
    if (w) *w = static_cast<int>(g->w);
    if (h) *h = static_cast<int>(g->h);
    return 0;
}

// Grab one frame; fill caller-provided buffers (each w*h uint16). Either pointer
// may be null if that frame is not wanted. Returns 0 on success.
OEB_API int oeb_grab(unsigned short* thermal_out, unsigned short* energy_out) {
    if (!g) return -1;
    std::lock_guard<std::mutex> lock(g->mtx);

    double ts = 0.0;
    const size_t n = static_cast<size_t>(g->w) * g->h;

    for (int attempt = 0; attempt < 64; ++attempt) {
        if (g->dev->getFrame(g->raw.data(), &ts) != IRIMAGER_SUCCESS)
            continue;
        g->thermalReady = false;
        g->imager.process(g->raw.data(), g);     // fires onThermal -> g->thermal
        // Energy is a pull accessor valid right after process().
        if (g->imager.getEnergyBuffer(g->energy.data()) != 0)
            continue;                            // not ready (e.g. flag cycle)
        if (!g->thermalReady)
            continue;

        if (thermal_out) std::memcpy(thermal_out, g->thermal.data(), n * sizeof(unsigned short));
        if (energy_out)  std::memcpy(energy_out,  g->energy.data(),  n * sizeof(unsigned short));
        return 0;
    }
    return -2;  // no valid frame within attempts
}

// Optris energy<->temperature model parameters (single-wavelength Planck with a
// junction). Lets the client understand/relate energy to radiance analytically.
OEB_API int oeb_get_temp_table(double* t1, double* t3, double* tJunct,
                               double* e1, double* e3, double* eJunct,
                               double* lambda, double* lambda2) {
    if (!g) return -1;
    short se1 = 0, se3 = 0, seJunct = 0;     // SDK returns energies as short
    bool ok = g->imager.getTemperatureTableParameters(t1, t3, tJunct,
                                                       &se1, &se3, &seJunct,
                                                       lambda, lambda2);
    if (!ok) return -2;
    if (e1)     *e1     = static_cast<double>(se1);
    if (e3)     *e3     = static_cast<double>(se3);
    if (eJunct) *eJunct = static_cast<double>(seJunct);
    return 0;
}

OEB_API int oeb_set_radiation_parameters(float emissivity, float transmissivity,
                                         float tAmbient_c) {
    if (!g) return -1;
    g->imager.setRadiationParameters(emissivity, transmissivity, tAmbient_c);
    return 0;
}

OEB_API int oeb_set_temp_range(int tmin, int tmax) {
    if (!g) return -1;
    return g->imager.setTempRange(tmin, tmax) ? 0 : -2;
}

OEB_API int oeb_force_flag() {
    if (!g) return -1;
    g->imager.forceFlagEvent(0.0f);
    return 0;
}

OEB_API void oeb_terminate() {
    if (!g) return;
    if (g->dev) { g->dev->stopStreaming(); delete g->dev; }
    delete g;
    g = nullptr;
}
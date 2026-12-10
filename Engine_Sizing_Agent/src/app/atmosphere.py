"""U.S. Standard Atmosphere 1976, 0-155,000 ft (geopotential layers to 47 km).

Gives ambient static temperature and pressure from pressure altitude, so a
user can state a flight condition as Mach + altitude instead of T0. A
hot or cold day is modelled the usual way: the temperature is offset by
delta_T while the pressure stays at its standard value for that altitude.
"""

from math import exp

_R_EARTH_M = 6356766.0
_G0 = 9.80665
_R_AIR = 287.05287  # J/(kg K)
_FT_TO_M = 0.3048
_K_TO_R = 1.8
_PA_TO_PSIA = 1.0 / 6894.757

# (base geopotential altitude m, base temperature K, lapse rate K/m, base pressure Pa)
_LAYERS = [
    (0.0, 288.15, -0.0065, 101325.0),
    (11000.0, 216.65, 0.0, 22632.06),
    (20000.0, 216.65, 0.001, 5474.889),
    (32000.0, 228.65, 0.0028, 868.0187),
]
_TOP_M = 47000.0


def standard_atmosphere(altitude_ft: float, delta_T_F: float = 0.0) -> dict:
    """Return T (deg R), P (psia), speed of sound (ft/s) and density ratio.

    altitude_ft is geometric pressure altitude. delta_T_F shifts the
    temperature only (e.g. +40 F for a hot day).
    """
    if altitude_ft < -1000 or altitude_ft > 155000:
        raise ValueError("altitude_ft must be between -1,000 and 155,000 ft")
    z = altitude_ft * _FT_TO_M
    h = _R_EARTH_M * z / (_R_EARTH_M + z)  # geopotential altitude
    if h > _TOP_M:
        raise ValueError("altitude above the modelled atmosphere")
    base = _LAYERS[0]
    for layer in _LAYERS:
        if h >= layer[0]:
            base = layer
    hb, Tb, L, Pb = base
    T = Tb + L * (h - hb)
    if L == 0.0:
        P = Pb * exp(-_G0 * (h - hb) / (_R_AIR * Tb))
    else:
        P = Pb * (T / Tb) ** (-_G0 / (_R_AIR * L))
    T_R = T * _K_TO_R + delta_T_F
    a_fps = (1.4 * 1716.49 * T_R) ** 0.5
    return {
        "altitude_ft": altitude_ft,
        "delta_T_F": delta_T_F,
        "T0_R": T_R,
        "P0_psia": P * _PA_TO_PSIA,
        "speed_of_sound_ft_per_sec": a_fps,
        "theta": T_R / 518.67,
        "delta": P * _PA_TO_PSIA / 14.696,
    }

"""Controlled vocabulary: analyte codes, pools, methods, ratings, units, plausibility ranges."""
from __future__ import annotations

import re

ANALYTES: frozenset[str] = frozenset({
    # chemistry
    "pH", "EC", "OM", "OC", "C_inorganic", "N", "NO3_N", "P", "K", "Ca", "Mg", "Na", "S",
    "Fe", "Mn", "Zn", "Cu", "B", "Mo", "Co", "Se", "Si", "Al", "H",
    "CEC", "base_saturation", "acidity_exch",
    "CaCO3_total", "CaCO3_active",
    # ratios
    "CN_ratio", "CS_ratio", "Mg_K_ratio", "SOC_SOM_ratio",
    # physical
    "sand", "silt", "clay", "fraction_lt16um", "bulk_density",
    "plant_available_water", "field_capacity", "irrigation_point", "wilting_point",
    "crumbling_score", "slaking_score", "wind_erosion_risk", "OM_breakdown_rate",
    # biological
    "microbial_biomass", "microbial_activity", "fungal_biomass", "bacterial_biomass",
    "fungal_bacterial_ratio",
    # escape hatch
    "unmapped",
})

POOLS: tuple[str, ...] = (
    "total", "extractable", "exchangeable", "plant_available", "soil_stock",
    "supplying_capacity", "saturation", "ratio", "physical", "biological", "other",
)

METHOD_CODES: tuple[str, ...] = (
    "water_1_2", "water_1_1", "water_1_2_5", "cacl2", "kcl", "mehlich3", "mehlich_buffer",
    "olsen", "bray1", "bacl2", "ammonium_acetate", "dtpa_lindsay_norvell", "azomethine_h",
    "kjeldahl", "dumas", "walkley_black", "loss_on_ignition", "bouyoucos", "pipette",
    "calcimeter", "druineau", "nirs", "sum_of_cations", "other",
)

RATINGS: tuple[str, ...] = ("very_low", "low", "optimum", "high", "very_high")

# Factor-1 synonyms only: never rescale a number (DESIGN.md §1).
_UNIT_SYNONYMS: dict[str, str] = {
    "ppm": "mg/kg", "mg/kg": "mg/kg", "mgkg-1": "mg/kg",
    "ppb": "µg/kg", "µg/kg": "µg/kg", "ug/kg": "µg/kg",
    "meq/100g": "cmol(+)/kg", "cmol(+)/kg": "cmol(+)/kg", "cmol/kg": "cmol(+)/kg",
    "cmolc/kg": "cmol(+)/kg", "cmol+/kg": "cmol(+)/kg",
    "mmol+/kg": "mmol(+)/kg", "mmol(+)/kg": "mmol(+)/kg", "mmolc/kg": "mmol(+)/kg",
    "mmol/kg": "mmol/kg", "mmol/l": "mmol/l", "mg/l": "mg/l",
    "‰": "g/kg", "g/kg": "g/kg",
    "%": "%", "%moisture": "%", "vol%": "%", "%vol": "%", "%(v/v)": "%", "%(w/w)": "%", "%m/m": "%",
    "mmhos/cm": "dS/m", "ds/m": "dS/m", "ms/cm": "dS/m", "µs/cm": "µS/cm", "us/cm": "µS/cm",
    "kg/ha": "kg/ha", "g/ha": "g/ha",
    "lb/a": "lb/acre", "lb/acre": "lb/acre", "lbs/a": "lb/acre", "lbs/acre": "lb/acre",
    "mg/100g": "mg/100g",
    "kg/m3": "kg/m3", "kg/m³": "kg/m3", "g/cm3": "g/cm3", "g/cm³": "g/cm3",
    "mm": "mm", "cm": "cm",
    "1": "1", "": "1", "-": "1", "score": "1", "ratio": "1", "meq/meq": "1", "ph": "1",
}

_ELEMENT_BETWEEN = re.compile(r"^(kg|g|mg|µg|ug|mmol\+?|mmol)\s+[A-Z][A-Za-z0-9]*\s*/")


def normalize_unit(raw: str | None) -> str | None:
    """Map a printed unit to its canonical factor-1 synonym. None = unknown unit."""
    if raw is None:
        return "1"
    s = " ".join(raw.split())
    s = _ELEMENT_BETWEEN.sub(r"\1/", s)  # "kg N/ha" -> "kg/ha", "mg P2O5/100 g" -> "mg/100 g"
    key = s.replace(" ", "").lower()
    return _UNIT_SYNONYMS.get(key)


# Units each analyte may carry (normalized). A unit outside its set sends the value to review.
_CONC = {"mg/kg", "g/kg", "µg/kg", "mg/100g", "mmol/kg", "mmol/l", "mg/l", "%"}
_EXCH = {"cmol(+)/kg", "mmol(+)/kg"}
_AREA = {"kg/ha", "g/ha", "lb/acre"}
ELEMENT_ANALYTES = frozenset({"N", "P", "K", "Ca", "Mg", "Na", "S", "Fe", "Mn", "Zn", "Cu", "B", "Mo", "Co",
                              "Se", "Si", "Al", "H"})
ALLOWED_UNITS: dict[str, set[str]] = {
    **{e: _CONC | _EXCH | _AREA for e in ELEMENT_ANALYTES},
    "NO3_N": _CONC | _AREA,
    "pH": {"1"},
    "EC": {"dS/m", "µS/cm"},
    **{a: {"%", "g/kg", "kg/ha"} for a in ("OM", "OC", "C_inorganic", "CaCO3_total", "CaCO3_active")},
    **{a: {"%", "g/kg"} for a in ("sand", "silt", "clay", "fraction_lt16um")},
    "CEC": _EXCH, "acidity_exch": _EXCH, "base_saturation": {"%"},
    **{a: {"1"} for a in ("CN_ratio", "CS_ratio", "Mg_K_ratio", "SOC_SOM_ratio", "fungal_bacterial_ratio",
                          "crumbling_score", "slaking_score", "wind_erosion_risk")},
    "bulk_density": {"kg/m3", "g/cm3"},
    "plant_available_water": {"mm", "cm", "%"},
    **{a: {"%"} for a in ("field_capacity", "irrigation_point", "wilting_point", "OM_breakdown_rate")},
    **{a: {"mg/kg", "µg/kg", "g/kg"} for a in ("microbial_biomass", "microbial_activity", "fungal_biomass",
                                               "bacterial_biomass")},
}

# (analyte, normalized unit) -> (min, max). ("*", "%") applies to every percentage.
PLAUSIBLE: dict[tuple[str, str], tuple[float, float]] = {
    ("*", "%"): (0.0, 100.0),
    ("pH", "1"): (0.0, 14.0),
    ("EC", "dS/m"): (0.0, 50.0),
    ("CEC", "cmol(+)/kg"): (0.0, 100.0),
    ("CEC", "mmol(+)/kg"): (0.0, 1000.0),
    ("bulk_density", "kg/m3"): (500.0, 2200.0),
    ("bulk_density", "g/cm3"): (0.5, 2.2),
}

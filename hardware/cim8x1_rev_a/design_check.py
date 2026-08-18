#!/usr/bin/env python3
"""Reproduce Rev A conductance, saturation, and gain calculations."""

from __future__ import annotations

import csv
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[2]
WEIGHTS = PROJECT / "model" / "cim_8x2_float_weights.csv"
G_BASE = 10e-6
G_MAX = 100e-6
RF = 2490.0
VCM = 1.25
INPUT_SPAN = 1.0
FEATURE_SCALE = 0.026226934045553207


def main() -> None:
    with WEIGHTS.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    differential = [float(row["head"]) - float(row["headless"]) for row in rows]
    kg = (G_MAX - G_BASE) / max(abs(value) for value in differential)
    gplus = [G_BASE + kg * max(value, 0.0) for value in differential]
    gminus = [G_BASE + kg * max(-value, 0.0) for value in differential]

    print("i,d,Rplus_ohm,Rminus_ohm")
    for index, (value, gp, gm) in enumerate(zip(differential, gplus, gminus)):
        print(f"{index},{value:.9f},{1 / gp:.1f},{1 / gm:.1f}")

    ip = INPUT_SPAN * sum(gplus)
    im = INPUT_SPAN * sum(gminus)
    outp = VCM - RF * ip
    outn = VCM - RF * im
    analog_per_logit = RF * kg * (INPUT_SPAN / 255.0) / FEATURE_SCALE
    print(f"sum_gplus_uS={sum(gplus) * 1e6:.3f}")
    print(f"sum_gminus_uS={sum(gminus) * 1e6:.3f}")
    print(f"worst_vout_p={outp:.3f}")
    print(f"worst_vout_n={outn:.3f}")
    print(f"analog_volts_per_software_logit={analog_per_logit:.6f}")

    assert len(differential) == 8
    assert 0.2 < outp < VCM
    assert 0.2 < outn < VCM
    assert max(gplus + gminus) <= G_MAX * (1 + 1e-12)
    assert min(gplus + gminus) >= G_BASE * (1 - 1e-12)


if __name__ == "__main__":
    main()

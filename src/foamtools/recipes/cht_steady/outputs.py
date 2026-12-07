"""The quantities every cht-steady case reports, and the function objects behind them."""

from __future__ import annotations

from typing import Any

from foamtools.config.schema import CaseConfig
from foamtools.recipes.base import Output
from foamtools.recipes.cht_steady import radiation
from foamtools.recipes.cht_steady.topology import (
    boundary_region,
    open_boundaries,
    patch_outputs,
    split_boundaries,
)

T_STD = 298.15  # K: OpenFOAM's Tstd, where hConst's sensible enthalpy is zero


def outputs(cfg: CaseConfig) -> list[Output]:
    outs: list[Output] = []
    for name in cfg.regions:
        outs.append(
            Output(f"T_max_{name}", "temperature", "K", f"T_max_{name}",
                   f"**/T_max_{name}/**/volFieldValue.dat", "max(T)", region=name)
        )  # fmt: skip
        outs.append(
            Output(f"T_mean_{name}", "temperature", "K", f"T_mean_{name}",
                   f"**/T_mean_{name}/**/volFieldValue.dat", "volAverage(T)", region=name)
        )  # fmt: skip
    # Transient runs: each region's mean temperature rise rate over the averaging
    # window, for the heat stored (results.compare.energy_balance).
    if cfg.run.transient is not None:
        for name in cfg.regions:
            outs.append(
                Output(f"dTdt_{name}", "temperature_rate", "K/s", f"T_mean_{name}",
                       f"**/T_mean_{name}/**/volFieldValue.dat", "volAverage(T)",
                       region=name, rate=True)
            )  # fmt: skip
    patches = patch_outputs(cfg)
    for name, patch, region, optional in patches:
        outs.append(
            Output(f"T_{name}", "temperature", "K", f"T_{name}",
                   f"**/T_{name}/**/surfaceFieldValue.dat", "areaAverage(T)",
                   region=region, patch=patch, optional=optional)
        )  # fmt: skip
    # Heat flow through each wall patch, positive INTO the region (wallHeatFlux's
    # sign, confirmed on composite_wall). One function object per region. A patch
    # left with no faces carries no heat. wallHeatFlux subtracts the radiative flux qr
    # on every patch it reports, so with radiation these include it (radiating_gap,
    # radiating_channel). On an open boundary this is the heat conducted (and, with
    # radiation, radiated) through it (Q_cond_<name>); see below for the heat the air
    # carries.
    opened = set(open_boundaries(cfg))
    split = split_boundaries(cfg)
    for name, patch, region, optional in patches:
        qname = f"Q_cond_{name}" if name in opened and name not in split else f"Q_{name}"
        outs.append(
            Output(qname, "heat_flow", "W", f"Q_{region}",
                   f"**/Q_{region}/**/wallHeatFlux.dat", "integral",
                   region=region, patch=patch, optional=optional,
                   missing_value=0.0 if optional else None)
        )  # fmt: skip
    # stl mode: each region's meshed volume, from its checkMesh log, so a part that
    # lost volume in meshing (rounded edges, a thin fin dropped) shows.
    if not cfg.blocks:
        for name in cfg.regions:
            outs.append(
                Output(f"V_{name}", "volume", "m3", "", f"log.checkMesh.{name}",
                       "Total volume", region=name, optional=True)
            )  # fmt: skip
    # Open boundaries: the mass flow out through each (m_<name>, kg/s), and the heat
    # the flow carries in through it (H_<name> = -sum(phi h), phi positive outwards;
    # h is the solver's sensible enthalpy, zero at 298.15 K). H_amb_<name> = h_a
    # sum(phi), h_a the ambient air's h: Q_<name> takes H + H_amb = -sum(phi (h - h_a)),
    # the heat carried relative to ambient air, which doesn't depend on h's datum while
    # the net mass flow isn't zero (it swings with a plume: +-2e-5 kg/s on an enclosure,
    # 0.5 W at h 25 kJ/kg). In steady runs these are means over the last write interval
    # (steady_mean): the plume swings them from one iteration to the next.
    for name in sorted(opened):
        region = boundary_region(cfg, cfg.boundaries[name])
        optional = not cfg.blocks  # an stl domain face may lie outside the fluid
        mat = cfg.materials[cfg.regions[region].material]
        h_a = mat.cp_J_per_kgK * (cfg.physics.ambient.T_K - T_STD)  # type: ignore[attr-defined]
        outs.append(
            Output(f"m_{name}", "mass_flow", "kg/s", f"m_{name}",
                   f"**/m_{name}/**/surfaceFieldValue.dat", "sum(phi)",
                   region=region, patch=name, optional=optional,
                   missing_value=0.0 if optional else None, steady_mean=True)
        )  # fmt: skip
        outs.append(
            Output(f"H_{name}", "heat_flow", "W", f"H_{name}",
                   f"**/H_{name}/**/surfaceFieldValue.dat", "weightedSum(h)",
                   region=region, patch=name, optional=optional,
                   missing_value=0.0 if optional else None, scale=-1.0, steady_mean=True)
        )  # fmt: skip
        outs.append(
            Output(f"H_amb_{name}", "heat_flow", "W", f"m_{name}",
                   f"**/m_{name}/**/surfaceFieldValue.dat", "sum(phi)",
                   region=region, patch=name, optional=optional,
                   missing_value=0.0 if optional else None, scale=h_a, steady_mean=True)
        )  # fmt: skip
    # Radiation (0.12.0): the radiative part of Q_cond_<name> on each open boundary,
    # positive into the region (qr is positive into the boundary), reported on its own.
    # Not added into Q_<name>: wallHeatFlux already includes it in Q_cond_<name>
    # (radiating_channel: Q_cond_inlet went from -0.339 mW to -0.661 mW with radiation,
    # Q_rad_inlet -0.322 mW; adding it again put the balance 9 % out).
    radiating = cfg.physics.radiation is not None and cfg.physics.radiation.model != "off"
    if radiating:
        for name in sorted(opened):
            region = boundary_region(cfg, cfg.boundaries[name])
            optional = not cfg.blocks
            outs.append(
                Output(f"Q_rad_{name}", "heat_flow", "W", f"Q_rad_{name}",
                       f"**/Q_rad_{name}/**/surfaceFieldValue.dat", "areaIntegrate(qr)",
                       region=region, patch=name, optional=optional,
                       missing_value=0.0 if optional else None, scale=-1.0,
                       steady_mean=True)
            )  # fmt: skip
            # Q_cond_<name> (wallHeatFlux, written at write times only) holds the
            # radiation at that one iteration; Q_<name> swaps it for the mean:
            # + Q_rad_last_<name> (that iteration's, sign undone) + Q_rad_<name> (mean).
            # The radiation out of an enclosure's plume face swung 6.98-7.01 W.
            outs.append(
                Output(f"Q_rad_last_{name}", "heat_flow", "W", f"Q_rad_{name}",
                       f"**/Q_rad_{name}/**/surfaceFieldValue.dat", "areaIntegrate(qr)",
                       region=region, patch=name, optional=optional,
                       missing_value=0.0 if optional else None, scale=1.0)
            )  # fmt: skip
    # A boundary's heat flow: the sum over regions (stl mode with solids), plus on
    # open boundaries the heat the air carries.
    for bname in [n for n in cfg.boundaries if n in split or n in opened]:
        parts = tuple(f"Q_{p}" for p in split[bname]) if bname in split else (f"Q_cond_{bname}",)
        if bname in opened:
            parts += (f"H_{bname}", f"H_amb_{bname}")
            if radiating:
                parts += (f"Q_rad_last_{bname}", f"Q_rad_{bname}")
        outs.append(Output(f"Q_{bname}", "heat_flow", "W", "", "", "", parts=parts))
    return outs


def function_object(o: Output, every_step: bool = False) -> dict[str, Any]:
    """``every_step``: heat flow computed every iteration (for stop_when_settled), not
    only at write times."""
    if o.function_object.startswith(("T_max_", "T_mean_")):
        return {
            "type": "volFieldValue",
            "libs": ["fieldFunctionObjects"],
            "region": o.region,
            "regionType": "all",
            "operation": "max" if o.function_object.startswith("T_max_") else "volAverage",
            "fields": ["T"],
            "writeFields": False,
            "writeControl": "timeStep",
            "writeInterval": 1,
            "log": False,
        }
    if o.function_object.startswith("T_"):
        return {
            "type": "surfaceFieldValue",
            "libs": ["fieldFunctionObjects"],
            "region": o.region,
            "regionType": "patch",
            "name": o.patch,
            "operation": "areaAverage",
            "fields": ["T"],
            "writeFields": False,
            "writeControl": "timeStep",
            "writeInterval": 1,
            "log": False,
            # a patch with no faces must not stop the run (stl mode, see Output)
            **({"errors": "warn"} if o.optional else {}),
        }
    if o.function_object.startswith(("m_", "H_", "Q_rad_")):
        flux: dict[str, Any] = {"operation": "sum", "fields": ["phi"]}
        if o.function_object.startswith("Q_rad_"):
            flux = {"operation": "areaIntegrate", "fields": ["qr"]}
        if o.function_object.startswith("H_"):
            # sum(phi h), as the energy equation's convection term on the patch
            flux = {"operation": "weightedSum", "weightField": "phi", "fields": ["h"]}
        return {
            "type": "surfaceFieldValue",
            "libs": ["fieldFunctionObjects"],
            "region": o.region,
            "regionType": "patch",
            "name": o.patch,
            **flux,
            "writeFields": False,
            "writeControl": "timeStep",
            "writeInterval": 1,
            "log": False,
            **({"errors": "warn"} if o.optional else {}),
        }
    if o.function_object.startswith("Q_"):
        return {
            "type": "wallHeatFlux",
            "libs": ["fieldFunctionObjects"],
            "region": o.region,
            "executeControl": "timeStep" if every_step else "writeTime",
            "writeControl": "writeTime",
        }
    raise AssertionError(o.function_object)


def settle_spec(cfg: CaseConfig, outs: list[Output]) -> str:
    """system/settle: the series foam-remote.sh watches to stop the run once settled.

    One line per series: the output file, the patch (wallHeatFlux files hold a row per
    patch; ``-`` otherwise), the value's column and the limit. The run stops once every
    series has varied (max - min) by less than its limit over the last ``window``
    iterations, one write interval: then verify's drift test (change over one write
    interval) passes too. A range, not the change between two points, so a damped
    oscillation passing back through an earlier value doesn't count as settled. From
    full runs: heated_cavity (Nu settles as a damped oscillation) settles at 2942 of
    5000 iterations, air_gap at 5657 of 12000, buoyant_annulus at 3729 of 5000; each
    watched value is then within 0.17 of its limit of its final value.

    Watched: every T and Q output except stl interfaces (each region's T max and mean
    cover those regions) and ones a condition fixes (T on a fixed-temperature boundary,
    Q through an adiabatic one, unless it bounds a radiating fluid: that wall's damped
    qr settles slowly, 0.13.2). stl domain faces, which may not exist after meshing, are
    marked ``optional``: the watcher counts a series with no file or no rows as settled
    (0.13.3; before, they weren't watched, and an enclosure radiation run stopped while
    its open-face radiation still moved 0.15 W per window and its mounting wall's heat
    0.16 W).

    ``mean`` series (open-face flows, ``steady_mean``: they swing with a plume, 0.9 W
    from one iteration to the next on that run) settle when the means of the window's
    two halves differ by less than the limit; verify's drift for them is half that
    difference.

    Done outside OpenFOAM because OpenFOAM's own runTimeControl ``average`` condition
    re-stores each value's window every iteration: on air_gap it took an iteration
    from 0.6 ms to 25 ms. (Its running-mean variant remembers the start-up transient, so
    where it stops depends on when it started.)
    """
    settled = cfg.run.convergence.stop_when_settled
    assert settled is not None
    lines = [
        "# Written by foamtools. foam-remote.sh stops the run (stopAt writeNow) once",
        "# every series below has varied by less than its limit over the last `window`",
        "# iterations (mean: the means of its two halves differ by less than the limit;",
        "# optional: no file or no rows counts as settled). Regenerate rather than edit.",
        f"window {cfg.run.write_every}",
        "# file  patch  column  limit  [mean] [optional]",
    ]
    for o in outs:
        if not o.function_object or _constant(cfg, o):
            continue
        if o.optional and o.patch not in cfg.boundaries:
            continue  # an stl interface
        assert o.region is not None
        folder = f"postProcessing/{o.region}/{o.function_object}/0"
        if o.quantity == "mass_flow" or o.name.startswith(("H_amb_", "Q_rad_last_")):
            continue  # the heat it carries (H_<name>) is watched
        if o.function_object.startswith(("H_", "Q_rad_")):  # Time weightedSum(h) / qr
            line = f"{folder}/surfaceFieldValue.dat - 2 {settled.Q_W:g}"
        elif o.quantity == "heat_flow":  # Time patch min max integral
            line = f"{folder}/wallHeatFlux.dat {o.patch} 5 {settled.Q_W:g}"
        else:
            region_wide = o.function_object.startswith(("T_max_", "T_mean_"))
            kind = "volFieldValue" if region_wide else "surfaceFieldValue"  # not "T_m": mounting
            line = f"{folder}/{kind}.dat - 2 {settled.T_K:g}"
        flags = (["mean"] if o.steady_mean else []) + (["optional"] if o.optional else [])
        lines.append(" ".join([line, *flags]))
    return "\n".join(lines) + "\n"


def _constant(cfg: CaseConfig, o: Output) -> bool:
    """True for an output the boundary condition fixes: T on a fixed-temperature
    boundary; Q through an adiabatic or empty one, or through a solid's piece of an open
    domain face (adiabatic there). Not an adiabatic wall of a radiating fluid: it conducts
    back what it absorbs, through a damped qr (0.13.2), so its Q only settles to zero."""
    b = cfg.boundaries.get(o.patch) if o.patch else None
    if b is None:  # a region-wide output or an interface
        return False
    c = b.condition
    fixed_T = c.type == "fixed_temperature" or (c.type == "wall" and c.T_K is not None)
    if o.quantity == "temperature":
        return fixed_T
    fluid = o.region in cfg.fluids()
    if c.type == "empty" or (c.type == "open" and not fluid):
        return True
    if c.type == "adiabatic" or (c.type == "wall" and c.T_K is None):
        return not (fluid and radiation.radiating(cfg))
    return False

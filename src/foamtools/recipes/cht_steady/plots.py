"""Cut plots (0.19.0): the temperature on planes through the model, sampled once at the
end of the run and written as small surface files a results-only pull brings back.

One ``surfaces`` function object per region (``plots_<region>``; each region is its own
mesh), with a ``cuttingPlane`` per plane, as tutorial simpleFoam/motorBike's
``system/cuttingPlane`` and the sampledSurfaces.H / sampledCuttingPlane.H usage (v2412).
``writeControl onEnd`` as tutorial pimpleFoam/LES/periodicHill/transient. Values are the
cut cells' own (``sampleScheme cell``, ``interpolate false``): the solver's numbers, no
interpolation. Written as legacy ASCII VTK (vtkSurfaceWriter.H: ``format ascii; legacy
true``), read back by :mod:`foamtools.results.plots`.
"""

from __future__ import annotations

from typing import Any

from foamtools.recipes.cht_steady.schema import ChtSteadyConfig

NORMALS = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}


def plot_function_name(region: str) -> str:
    return f"plots_{region}"


def plot_functions(cfg: ChtSteadyConfig) -> dict[str, Any]:
    if cfg.plots is None or not cfg.plots.planes:
        return {}
    lo, hi = cfg.extent_m()
    centre = [(a + b) / 2 for a, b in zip(lo, hi, strict=True)]
    surfaces = {}
    for p in cfg.plots.planes:
        point = list(centre)
        point["xyz".index(p.normal)] = p.at_m
        surfaces[p.name] = {
            "type": "cuttingPlane",
            "point": point,
            "normal": NORMALS[p.normal],
            "interpolate": False,
        }
    return {
        plot_function_name(region): {
            "type": "surfaces",
            "libs": ["sampling"],
            "region": region,
            "writeControl": "onEnd",
            "surfaceFormat": "vtk",
            "formatOptions": {"vtk": {"format": "ascii", "legacy": True, "precision": 10}},
            "fields": ["T"],
            "sampleScheme": "cell",
            "surfaces": surfaces,
        }
        for region in cfg.regions
    }

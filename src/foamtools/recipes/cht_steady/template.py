"""Dictionaries transcribed from the OpenFOAM v2512 tutorials this recipe derives from.

Base tutorial: heatTransfer/chtMultiRegionSimpleFoam/cpuCabinet (solid regions:
system/v_CPU/fvSchemes, fvSolution; constant/v_CPU/thermophysicalProperties).
Top-level system/fvSchemes and fvSolution: chtMultiRegionSimpleFoam/
multiRegionHeaterRadiation (empty) plus the `SIMPLE {}` of jouleHeatingSolid.
Coupled-wall BC with contact layers on both sides: chtMultiRegionFoam/multiRegionHeater.

Deviations from the tutorials are listed in README.md with their reasons. Change a
value here only with a reason recorded there, and bump the recipe version.
"""

from __future__ import annotations

from typing import Any

# system/<solid>/fvSchemes, as cpuCabinet system/v_CPU/fvSchemes
SOLID_FV_SCHEMES: dict[str, Any] = {
    "ddtSchemes": {"default": "steadyState"},
    "divSchemes": {"default": ("Gauss", "linear")},
    "laplacianSchemes": {"default": ("Gauss", "linear", "limited", 0.33)},
    "interpolationSchemes": {"default": "linear"},
    "snGradSchemes": {"default": ("limited", 0.33)},
    "gradSchemes": {"default": ("Gauss", "linear")},
}


def solid_fv_solution(residual: float) -> dict[str, Any]:
    """system/<solid>/fvSolution, as cpuCabinet system/v_CPU/fvSolution.

    Deviation: residualControl uses the config's residual instead of the tutorial's
    1e-20 (which never stops early), and the linear-solver tolerance is set two
    orders below it so the outer iterations, not the linear solver, decide.
    """
    return {
        "solvers": {
            "h": {
                "solver": "PCG",
                "preconditioner": "DIC",
                "nSweeps": 2,
                "tolerance": residual * 1e-2,
                "relTol": 0.05,
            }
        },
        "SIMPLE": {"residualControl": {"default": residual}},
        "relaxationFactors": {"equations": {"h": 1}},
    }


# Top-level system/fvSchemes: empty sub-dictionaries (multiRegionHeaterRadiation).
TOP_FV_SCHEMES: dict[str, Any] = {
    key: {}
    for key in (
        "ddtSchemes",
        "gradSchemes",
        "divSchemes",
        "laplacianSchemes",
        "interpolationSchemes",
        "snGradSchemes",
    )
}

# Top-level system/fvSolution (jouleHeatingSolid).
TOP_FV_SOLUTION: dict[str, Any] = {"SIMPLE": {}}

# constant/<solid>/thermophysicalProperties thermoType (cpuCabinet).
SOLID_THERMO_TYPE: dict[str, Any] = {
    "type": "heSolidThermo",
    "mixture": "pureMixture",
    "transport": "constIso",
    "thermo": "hConst",
    "equationOfState": "rhoConst",
    "specie": "specie",
    "energy": "sensibleEnthalpy",
}

# Orthotropic solids (0.15.0): conductivity along the global x, y, z axes. No v2412
# tutorial has an anisotropic solid; the entry is read by the solver's
# coordinateSystem::New (checked by running orthotropic_wall_stl).
GLOBAL_AXES: dict[str, Any] = {
    "type": "cartesian",
    "origin": [0.0, 0.0, 0.0],
    "rotation": {"type": "none"},
}

# Coupled solid-solid wall (cpuCabinet v_CPU_to_v_fins, without useImplicit;
# multiRegionHeater adds thicknessLayers/kappaLayers on both sides).
COUPLED_WALL_TYPE = "compressible::turbulentTemperatureRadCoupledMixed"


# -- fluid regions --------------------------------------------------------------------
# From chtMultiRegionSimpleFoam/multiRegionHeaterRadiation, region bottomAir (laminar).
#
# Deviation: equationOfState incompressiblePerfectGas instead of perfectGas. Density
# follows the temperature at a fixed reference pressure (rho = pRef/(R T)), and the
# pressure fields are gauge, near 0. With perfectGas the buoyancy-driven pressure
# differences (~1e-3 Pa in a small cavity) sit on 1e5 Pa of absolute pressure, below
# what double precision resolves; on heated_cavity the p_rgh solver then hit its
# 1000-iteration cap on 94 % of steps and the run took 80x longer, for the same Nu.
# Cost: a sealed volume doesn't pressurise as it heats, so its mean density falls
# with mean temperature instead of staying constant.

FLUID_THERMO_TYPE: dict[str, Any] = {
    "type": "heRhoThermo",
    "mixture": "pureMixture",
    "transport": "const",
    "thermo": "hConst",
    "equationOfState": "incompressiblePerfectGas",
    "specie": "specie",
    "energy": "sensibleEnthalpy",
}

# Deviation: the tutorial uses first-order `bounded Gauss upwind` for U and h. Here
# they are second-order `linearUpwind`, because verification compares against
# second-order benchmark solutions, and first-order upwind adds numerical diffusion
# that would show up as error in the heat transfer.
FLUID_FV_SCHEMES: dict[str, Any] = {
    "ddtSchemes": {"default": "steadyState"},
    "gradSchemes": {"default": ("Gauss", "linear")},
    "divSchemes": {
        "default": "none",
        "div(phi,U)": ("bounded", "Gauss", "linearUpwind", "grad(U)"),
        "div(phi,h)": ("bounded", "Gauss", "linearUpwind", "grad(h)"),
        "div(phi,K)": ("bounded", "Gauss", "linear"),
        "div(((rho*nuEff)*dev2(T(grad(U)))))": ("Gauss", "linear"),
    },
    "laplacianSchemes": {"default": ("Gauss", "linear", "uncorrected")},
    "interpolationSchemes": {"default": "linear"},
    "snGradSchemes": {"default": "uncorrected"},
}


def fluid_fv_solution(residual: float, p_ref: float) -> dict[str, Any]:
    """system/<fluid>/fvSolution, as multiRegionHeaterRadiation system/bottomAir.

    Deviations: residualControl from the config; U and h written as separate entries
    instead of a regex key; the turbulence and radiation entries are left out (laminar,
    no radiation). pRefCell/pRefValue fix the pressure level, which a closed cavity
    needs; pRefValue is gauge (0), see FLUID_THERMO_TYPE.

    Deviation (0.8.0): the U, h and p_rgh linear-solver tolerances are two orders
    below the config's residual, as for solids, instead of the tutorial's fixed 1e-7.
    With 1e-7, once an equation's initial residual fell below it the solver did no
    iterations and the solution froze, still out of energy balance, while every output
    stopped changing (annulus_conduction_gci: frozen from about iteration 6200, Q off by
    up to 0.01 %; heated_cavity_gci: h frozen on 51-88 % of iterations).
    """
    tolerance = residual * 1e-2
    momentum = {
        "solver": "PBiCGStab",
        "preconditioner": "DILU",
        "tolerance": tolerance,
        "relTol": 0.1,
    }
    return {
        "solvers": {
            "rho": {"solver": "PCG", "preconditioner": "DIC", "tolerance": 1e-7, "relTol": 0},
            "p_rgh": {
                "solver": "GAMG",
                "tolerance": tolerance,
                "relTol": 0.01,
                "smoother": "GaussSeidel",
            },
            "U": dict(momentum),
            "h": dict(momentum),
        },
        "SIMPLE": {
            "momentumPredictor": True,
            "nNonOrthogonalCorrectors": 0,
            "pRefCell": 0,
            "pRefValue": p_ref,
            "rhoMin": 0.2,
            "rhoMax": 2,
            "residualControl": {"default": residual},
        },
        "relaxationFactors": {
            "fields": {"rho": 1.0, "p_rgh": 0.7},
            "equations": {"U": 0.3, "h": 0.7},
        },
    }


# -- stl mode: snappyHexMesh ----------------------------------------------------------
# From chtMultiRegionFoam/snappyMultiRegionHeater (v2512) system/snappyHexMeshDict.
# Deviations: no feature-edge file (surfaceFeatureExtract) yet; layers off (as the
# tutorial); feature snapping off for 2D cases, where snapping to the domain/surface
# intersection would bend the empty front and back faces; maxLocalCells raised from
# 100000 to the global limit (serial runs only).

SNAPPY_CASTELLATED: dict[str, Any] = {
    "maxLocalCells": 2000000,
    "maxGlobalCells": 2000000,
    "minRefinementCells": 10,
    "nCellsBetweenLevels": 2,
    "resolveFeatureAngle": 30,
    "allowFreeStandingZoneFaces": False,
}

SNAPPY_SNAP: dict[str, Any] = {
    "nSmoothPatch": 3,
    "tolerance": 1.0,
    "nSolveIter": 30,
    "nRelaxIter": 5,
}

# The tutorial's addLayersControls, kept so the dictionary is complete (addLayers off).
SNAPPY_LAYERS: dict[str, Any] = {
    "relativeSizes": True,
    "layers": {},
    "expansionRatio": 1.3,
    "finalLayerThickness": 1,
    "minThickness": 0.1,
    "nGrow": 0,
    "featureAngle": 30,
    "nRelaxIter": 3,
    "nSmoothSurfaceNormals": 1,
    "nSmoothNormals": 3,
    "nSmoothThickness": 2,
    "maxFaceThicknessRatio": 0.5,
    "maxThicknessToMedialRatio": 1,
    "minMedialAxisAngle": 90,
    "nBufferCellsNoExtrude": 0,
    "nLayerIter": 50,
}

# The tutorial includes etc/caseDicts/meshQualityDict; its values are written out
# here (identical in v2412 and v2512 etc/caseDicts/meshQualityDict; v2512 checked on
# the Mac, 6 Dec 2026),
# plus the tutorial's nSmoothScale and errorReduction.
SNAPPY_QUALITY: dict[str, Any] = {
    "maxNonOrtho": 65,
    "maxBoundarySkewness": 20,
    "maxInternalSkewness": 4,
    "maxConcave": 80,
    "minVol": 1e-13,
    "minTetQuality": 1e-15,
    "minArea": -1,
    "minTwist": 0.02,
    "minDeterminant": 0.001,
    "minFaceWeight": 0.05,
    "minVolRatio": 0.01,
    "minTriangleTwist": -1,
    "minEdgeLength": -1,
    "nSmoothScale": 4,
    "errorReduction": 0.75,
}


def fluid_fv_schemes(snapped: bool) -> dict[str, Any]:
    """FLUID_FV_SCHEMES, with non-orthogonal correction on snapped (stl-mode) meshes.

    From chtMultiRegionFoam/snappyMultiRegionHeater (v2512) bottomAir: `Gauss linear
    corrected` and `corrected`. On blockMesh's orthogonal cells the correction is
    zero, so blocks mode keeps the bottomAir `uncorrected` of multiRegionHeaterRadiation;
    on annulus_conduction (max non-orthogonality 18 deg) `uncorrected` put the heat flow
    0.75 % high.
    """
    schemes = {k: dict(v) if isinstance(v, dict) else v for k, v in FLUID_FV_SCHEMES.items()}
    if snapped:
        schemes["laplacianSchemes"] = {"default": ("Gauss", "linear", "corrected")}
        schemes["snGradSchemes"] = {"default": "corrected"}
    return schemes


# From snappyMultiRegionHeater (v2512) system/surfaceFeatureExtractDict. writeObj off
# (visualisation only).
FEATURE_EXTRACT: dict[str, Any] = {
    "extractionMethod": "extractFromSurface",
    "includedAngle": 150,
    "writeFeatureEdgeMesh": True,
    "writeObj": False,
}


# -- transient runs (run.transient): chtMultiRegionFoam ------------------------------
# From chtMultiRegionFoam/snappyMultiRegionHeater (v2412 checked in WSL; v2512 to be
# checked on the Mac): system/controlDict (maxCo, maxDi, adjustTimeStep,
# writeControl adjustable), system/fvSolution (PIMPLE nOuterCorrectors 1),
# system/bottomAir/fvSolution and system/heater/fvSolution, ddtSchemes Euler.
#
# Deviations, each kept from the steady dictionaries above so that a transient run
# that settles reaches the steady recipe's answer: spatial schemes as the steady ones
# (fluid U and h `Gauss linearUpwind`, without the `bounded` that only steady runs
# use; solids the cpuCabinet schemes); linear-solver tolerances two orders below
# run.convergence.residual instead of the tutorial's 1e-7 (fluid) and 1e-6 (solid),
# for the reason in fluid_fv_solution; regex keys ("(U|h|k|epsilon|R)Final",
# "h.*") written out as one entry per field, without turbulence fields.

TRANSIENT_TOP_FV_SOLUTION: dict[str, Any] = {"PIMPLE": {"nOuterCorrectors": 1}}


def transient_schemes(steady: dict[str, Any]) -> dict[str, Any]:
    """The steady fvSchemes with ddt Euler and `bounded` dropped from div schemes."""
    schemes = {k: dict(v) if isinstance(v, dict) else v for k, v in steady.items()}
    schemes["ddtSchemes"] = {"default": "Euler"}
    schemes["divSchemes"] = {
        k: v[1:] if isinstance(v, tuple) and v[0] == "bounded" else v
        for k, v in schemes["divSchemes"].items()
    }
    return schemes


def solid_fv_solution_transient(residual: float) -> dict[str, Any]:
    """system/<solid>/fvSolution, as snappyMultiRegionHeater system/heater."""
    h = {"solver": "PCG", "preconditioner": "DIC", "tolerance": residual * 1e-2, "relTol": 0.1}
    return {
        "solvers": {"h": h, "hFinal": {**h, "relTol": 0}},
        "PIMPLE": {"nNonOrthogonalCorrectors": 0},
    }


def fluid_fv_solution_transient(residual: float, p_ref: float) -> dict[str, Any]:
    """system/<fluid>/fvSolution, as snappyMultiRegionHeater system/bottomAir.
    pRefValue is gauge (0) as in the steady fluid_fv_solution."""
    tolerance = residual * 1e-2
    rho = {"solver": "PCG", "preconditioner": "DIC", "tolerance": 1e-7, "relTol": 0}
    p_rgh = {"solver": "GAMG", "tolerance": tolerance, "relTol": 0.01, "smoother": "GaussSeidel"}
    momentum = {
        "solver": "PBiCGStab",
        "preconditioner": "DILU",
        "tolerance": tolerance,
        "relTol": 0.1,
    }
    return {
        "solvers": {
            "rho": rho,
            "rhoFinal": dict(rho),
            "p_rgh": p_rgh,
            "p_rghFinal": {**p_rgh, "relTol": 0},
            "U": momentum,
            "UFinal": {**momentum, "relTol": 0},
            "h": dict(momentum),
            "hFinal": {**momentum, "relTol": 0},
        },
        "PIMPLE": {
            "momentumPredictor": True,
            "nCorrectors": 2,
            "nNonOrthogonalCorrectors": 0,
            "pRefCell": 0,
            "pRefValue": p_ref,
        },
        "relaxationFactors": {"equations": {"h": 1, "hFinal": 1, "U": 1, "UFinal": 1}},
    }

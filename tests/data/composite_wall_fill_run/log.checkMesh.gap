/*---------------------------------------------------------------------------*\
| =========                 |                                                 |
| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\    /   O peration     | Version:  2412                                  |
|   \\  /    A nd           | Website:  www.openfoam.com                      |
|    \\/     M anipulation  |                                                 |
\*---------------------------------------------------------------------------*/
Build  : v2412 OPENFOAM=2412 version=v2412
Arch   : "LSB;label=32;scalar=64"
Exec   : checkMesh -region gap
Date   : Dec 07 2026
Time   : 11:19:07
Host   : Andrew-PC
PID    : 765
I/O    : uncollated
Case   : /home/andrew/runs/fill/composite_wall_fill
nProcs : 1
trapFpe: Floating point exception trapping enabled (FOAM_SIGFPE).
fileModificationChecking : Monitoring run-time modified files using timeStampMaster (fileModificationSkew 5, maxFileModificationPolls 20)
allowSystemOperations : Allowing user-supplied system call operations

// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //
Create time

Create mesh for time = 0

Check mesh...

Time = 0

Mesh stats gap
    points:           20
    internal points:  0
    faces:            21
    internal faces:   3
    cells:            4
    faces per cell:   6
    boundary patches: 3
    point zones:      1
    face zones:       2
    cell zones:       3

Overall number of cells of each type:
    hexahedra:     4
    prisms:        0
    wedges:        0
    pyramids:      0
    tet wedges:    0
    tetrahedra:    0
    polyhedra:     0

Checking topology...
    Boundary definition OK.
    Cell to face addressing OK.
    Point usage OK.
    Upper triangular ordering OK.
    Face vertices OK.
    Number of regions: 1 (OK).

Checking patch topology for multiply connected surfaces...
    Patch               Faces    Points     Surface topology
    sides               16       20       ok (non-closed singly connected)  
    gap_to_heater       1        4        ok (non-closed singly connected)  
    gap_to_spreader     1        4        ok (non-closed singly connected)  
    ".*"                18       20       ok (closed singly connected)      


Checking faceZone topology for multiply connected surfaces...
    FaceZone            Faces    Points   Surface topology                  
    gap_to_spreader     1        4        ok (non-closed singly connected)  
    heater_to_gap       1        4        ok (non-closed singly connected)  

Checking basic cellZone addressing...
    CellZone            Cells        Points       Volume       BoundingBox
    heater              0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    gap                 4            20           5.0000005e-10 (0.0099999998 0 0) (0.012 0.0005 0.0005)
    spreader            0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)

Checking basic pointZone addressing...
    PointZone           Points  BoundingBox
    frozenPoints        0       (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)

Checking geometry...
    Overall domain bounding box (0.0099999998 0 0) (0.012 0.0005 0.0005)
    Mesh has 1 geometric (non-empty/wedge) directions (1 0 0)
    Mesh has 1 solution (non-empty) directions (1 0 0)
    All edges aligned with or perpendicular to non-empty directions.
    Boundary openness (0 -8.4747907e-18 -1.1764345e-17) OK.
    Max cell openness = 1.1196256e-16 OK.
    Max aspect ratio = 1 OK.
    Minimum face area = 2.5e-07. Maximum face area = 2.500001e-07.  Face area magnitudes OK.
    Min volume = 1.25e-10. Max volume = 1.2500005e-10.  Total volume = 5.0000005e-10.  Cell volumes OK.
    Mesh non-orthogonality Max: 0 average: 0
    Non-orthogonality check OK.
    Face pyramids OK.
    Max skewness = 1.3332756e-14 OK.
    Coupled point location match (average 0) OK.

Mesh OK.

End


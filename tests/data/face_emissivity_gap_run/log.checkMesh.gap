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
Date   : Dec 09 2026
Time   : 12:44:41
Host   : Andrew-PC
PID    : 548
I/O    : uncollated
Case   : /home/andrew/runs/fg18/face_emissivity_gap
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
    points:           164
    internal points:  0
    faces:            201
    internal faces:   39
    cells:            40
    faces per cell:   6
    boundary patches: 3
    point zones:      1
    face zones:       3
    cell zones:       4

Overall number of cells of each type:
    hexahedra:     40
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
    sides               160      164      ok (non-closed singly connected)  
    gap_to_wall_b       1        4        ok (non-closed singly connected)  
    wall_a_gap_face_gap_to_wall_a1        4        ok (non-closed singly connected)  
    ".*"                162      164      ok (closed singly connected)      


Checking faceZone topology for multiply connected surfaces...
    FaceZone            Faces    Points   Surface topology                  
    wall_a_back         0        0        ok (empty)                        
    wall_a_gap_face     1        4        ok (non-closed singly connected)  
    wall_b_outer        0        0        ok (empty)                        

Checking basic cellZone addressing...
    CellZone            Cells        Points       Volume       BoundingBox
    gap                 40           164          6.2500001e-10 (0.0049999999 0 0) (0.015 0.00025 0.00025)
    wall_a_out          0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    wall_a              0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    wall_b              0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)

Checking basic pointZone addressing...
    PointZone           Points  BoundingBox
    frozenPoints        0       (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)

Checking geometry...
    Overall domain bounding box (0.0049999999 0 0) (0.015 0.00025 0.00025)
    Mesh has 1 geometric (non-empty/wedge) directions (1 0 0)
    Mesh has 1 solution (non-empty) directions (1 0 0)
    All edges aligned with or perpendicular to non-empty directions.
    Boundary openness (0 7.388117e-18 -1.5685795e-17) OK.
    Max cell openness = 1.2476026e-16 OK.
    Max aspect ratio = 1 OK.
    Minimum face area = 6.25e-08. Maximum face area = 6.2500025e-08.  Face area magnitudes OK.
    Min volume = 1.5625e-11. Max volume = 1.5625006e-11.  Total volume = 6.2500001e-10.  Cell volumes OK.
    Mesh non-orthogonality Max: 0 average: 0
    Non-orthogonality check OK.
    Face pyramids OK.
    Max skewness = 4.1465633e-14 OK.
    Coupled point location match (average 0) OK.

Mesh OK.

End


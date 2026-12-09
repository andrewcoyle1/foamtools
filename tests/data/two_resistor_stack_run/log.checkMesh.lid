/*---------------------------------------------------------------------------*\
| =========                 |                                                 |
| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\    /   O peration     | Version:  2412                                  |
|   \\  /    A nd           | Website:  www.openfoam.com                      |
|    \\/     M anipulation  |                                                 |
\*---------------------------------------------------------------------------*/
Build  : v2412 OPENFOAM=2412 version=v2412
Arch   : "LSB;label=32;scalar=64"
Exec   : checkMesh -region lid
Date   : Dec 09 2026
Time   : 22:09:08
Host   : Andrew-PC
PID    : 489
I/O    : uncollated
Case   : /home/andrew/runs/tr4/two_resistor_stack
nProcs : 1
trapFpe: Floating point exception trapping enabled (FOAM_SIGFPE).
fileModificationChecking : Monitoring run-time modified files using timeStampMaster (fileModificationSkew 5, maxFileModificationPolls 20)
allowSystemOperations : Allowing user-supplied system call operations

// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //
Create time

Create mesh for time = 0

Check mesh...

Time = 0

Mesh stats lid
    points:           2222
    internal points:  0
    faces:            4110
    internal faces:   1890
    cells:            1000
    faces per cell:   6
    boundary patches: 5
    point zones:      1
    face zones:       2
    cell zones:       4

Overall number of cells of each type:
    hexahedra:     1000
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
    hot                 100      202      ok (non-closed singly connected)  
    ends                20       44       ok (non-closed singly connected)  
    sides               2000     2222     ok (non-closed singly connected)  
    lid_to_filler       60       122      ok (non-closed singly connected)  
    chip_top_lid_to_chip40       82       ok (non-closed singly connected)  
    ".*"                2220     2222     ok (closed singly connected)      


Checking faceZone topology for multiply connected surfaces...
    FaceZone            Faces    Points   Surface topology                  
    chip_bottom         0        0        ok (empty)                        
    chip_top            40       82       ok (non-closed singly connected)  

Checking basic cellZone addressing...
    CellZone            Cells        Points       Volume       BoundingBox
    board               0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    chip                0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    filler              0            0            0            (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)
    lid                 1000         2222         9.999999e-10 (0 0.0020000001 0) (0.01 0.003 0.0001)

Checking basic pointZone addressing...
    PointZone           Points  BoundingBox
    frozenPoints        0       (1e+150 1e+150 1e+150) (-1e+150 -1e+150 -1e+150)

Checking geometry...
    Overall domain bounding box (0 0.0020000001 0) (0.01 0.003 0.0001)
    Mesh has 2 geometric (non-empty/wedge) directions (1 1 0)
    Mesh has 2 solution (non-empty) directions (1 1 0)
    All edges aligned with or perpendicular to non-empty directions.
    Boundary openness (-4.471247e-19 -1.5053198e-17 5.425113e-17) OK.
    Max cell openness = 8.2718144e-17 OK.
    Max aspect ratio = 1.000001 OK.
    Minimum face area = 9.99999e-09. Maximum face area = 1e-08.  Face area magnitudes OK.
    Min volume = 9.99999e-13. Max volume = 1e-12.  Total volume = 9.999999e-10.  Cell volumes OK.
    Mesh non-orthogonality Max: 0 average: 0
    Non-orthogonality check OK.
    Face pyramids OK.
    Max skewness = 1.0408341e-13 OK.
    Coupled point location match (average 0) OK.

Mesh OK.

End


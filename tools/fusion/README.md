# Fusion export: one STL per body

`FoamtoolsExport/` is a Fusion script that writes every visible solid body of the open
design as its own binary STL, in metres, in the root component's coordinates, plus
`fusion_export.json` (each body's name, component, triangle count, Fusion's volume and
bounds). `foamtools geometry import` reads that folder.

## Install (once)

In Fusion: **Utilities > Scripts and Add-Ins**, the **+** button, **Script or add-in
from device**, then pick the `FoamtoolsExport` folder in this repo. It then appears in
the Scripts list; select it and **Run**.

## Use

1. Show the bodies that are regions (solids that conduct heat); hide the rest (fasteners,
   labels, the air). Hidden and open (surface) bodies are skipped and listed. Or leave
   everything shown and pick the regions with `--only` in step 3: a whole assembly with
   a vendor board exported 1404 bodies in a few seconds.
2. Run the script and choose an empty folder.
3. Check and convert:

   ```powershell
   foamtools geometry import C:\export --out project\geometry --only lid_v3 --only 'fin_*' --name lid_v3=lid --config-dir project
   ```

   It checks every body is closed, outward-facing and within 1 % of Fusion's volume,
   renames bodies (`--name old=new`, names as the manifest gives them), writes
   `<name>.stl` (ASCII, metres, solid named after the region) and prints a `regions:`
   block to paste into the config, with STL paths relative to `--config-dir`.

Nothing is written unless every body passes, in either step.

## How it works, and what to check the first time

- Bodies are meshed with Fusion's mesh calculator (`BRepBody.meshManager`), whose
  coordinates are always centimetres, whatever units the document shows; the script
  writes metres. No STL export dialog or unit setting is involved.
- Mesh fineness: `setQuality(HighQualityTriangleMesh)`, a surface tolerance of the
  body's bounding-box diagonal / 8192 (0.02 mm on a 150 mm part). Set
  `SURFACE_TOLERANCE_MM` at the top of the script to choose it instead.
- A body inside a component is read through its proxy, which reports geometry in the
  root component's context. Each mesh's centre of mass (or bounding box) is compared
  with the body's; if they differ, the occurrence's transform is applied and checked
  again, and if they still differ the export stops without writing anything. The
  manifest's `placement` says which happened (`as meshed` or `occurrence transform
  applied`).
- Names: a body's name in lower case with `_` for anything else; a second body with
  the same name gets its component's name in front.

The script was written against the Fusion API reference (Dec 2026) and is tested
against a stand-in for that API (`tests/test_geometry_import.py`). First run inside
Fusion (Personal, Windows), 8 Dec 2026: an enclosure assembly, 1404 bodies written, 522
open surface bodies from a vendor STEP skipped, every body `as meshed` (proxies are in
the root's coordinates). Five enclosure parts matched STLs exported by hand to 0.01 mm
in position, and their meshes Fusion's volumes to 0.06 %.

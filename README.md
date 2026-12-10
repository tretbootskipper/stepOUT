# StepOUT

**SubD modelling in Blender, exact NURBS out.** StepOUT is a Blender add-on that turns a Subdivision Surface modifier stack (Mirror, Bevel, Subdivision, Boolean, Solidify) into NURBS surfaces and writes them to a STEP file, without a detour through Rhino or another CAD package.

![A concept watch converted with StepOUT, packed: each colour is one NURBS surface](docs/img/watch_packed.jpg)

Website: **https://tretbootskipper.github.io/stepOUT/**

## Why

Industrial designers like to model free-form shapes in Blender with a modifier stack. As soon as a client needs CAD data, the model has to go to Rhino (ToNURBS) and back. StepOUT does that conversion inside Blender:

- **Exact where it can be.** Regular areas of a Catmull-Clark surface are bicubic B-splines. StepOUT computes them from the cage before the Subdivision modifier, so they are the same surface Blender shows, not a fitted copy. Only at poles (vertices with 3 or 5+ edges) is the surface approximated: typically within 0.0001 mm, at most 0.001 mm on very irregular cages. If a fit cannot reach that, the exact sub-patches are kept instead.
- **Your stack, rebuilt in CAD.** Mirror, Boolean, Solidify and Bevel after the Subdivision modifier are redone on the NURBS bodies in OpenCascade, so a Boolean pocket becomes a real NURBS pocket.
- **Seams where you want them.** A packed surface that runs all the way around a ring closes on itself and has a seam. StepOUT puts that seam on a chosen side of the part (default −Y, the back in Blender's front view), on the iso-curve that lies flattest in a world plane x, y or z = const. The surface is only re-parametrised, so geometry and number of surfaces stay the same.
- **Packed or unpacked, per object.** Packed merges regular regions into a few large surfaces. Unpacked gives one NURBS surface per cage face, which is easier to edit further in a NURBS application.
- **STEP for the client.** AP214, millimetres, one named part per object.

A concept watch (16 parts with Bevel, Mirror, Subdivision and Boolean modifiers) in Blender and as NURBS:

| Blender SubD | Packed: 2,088 surfaces | Unpacked: 10,587 surfaces |
| --- | --- | --- |
| ![SubD](docs/img/watch_subd.jpg) | ![Packed](docs/img/watch_packed.jpg) | ![Unpacked](docs/img/watch_unpacked.jpg) |

The STEP file of the watch opened in Rhino 7 (4 surfaces, 61 polysurfaces), shaded and with an environment map:

| Rhino 7, shaded | Rhino 7, environment map (Matcap) |
| --- | --- |
| ![Rhino shaded](docs/img/rhino_shaded.jpg) | ![Rhino environment map](docs/img/rhino_matcap.jpg) |

The demo handset in [`examples`](examples):

| Blender SubD | Packed: 48 surfaces | Unpacked: 273 surfaces |
| --- | --- | --- |
| ![SubD](docs/img/subd.png) | ![Packed](docs/img/packed.png) | ![Unpacked](docs/img/unpacked.png) |

## Install

1. Download `stepout_1.3.0.zip` from the [`dist`](dist) folder.
2. In Blender: **Edit → Preferences → Add-ons → Install from Disk**, choose the zip and enable **StepOUT - SubD to NURBS / STEP**.
3. Expand the add-on in the preferences and click **Install OpenCascade**. This downloads [cadquery-ocp](https://pypi.org/project/cadquery-ocp/) 8.0.1 (about 130 MB including dependencies) into Blender's user scripts folder. Blender is blocked for a few minutes while pip runs.
4. Open the sidebar in the 3D viewport (N) and switch to the **StepOUT** tab.

Tested with Blender 5.1 on Windows. Blender 4.2 or newer with Python 3.11 to 3.13 should work wherever cadquery-ocp wheels exist (Windows, Linux, macOS).

If you already have OpenCascade somewhere else, enter that folder as **OpenCascade folder** in the add-on preferences instead.

## Use

1. Select the objects you want to convert.
2. Click **NURBS Preview**. StepOUT converts them, shows the NURBS surfaces in the collection *StepOUT Preview* (one colour per surface, borders as wire) and lists the objects below the button.
3. In the list, untick **Packed** for objects you want unpacked. The preview of that object updates on its own. Clicking a row selects the object in the viewport; selecting an object in the viewport highlights its row.
4. Click **Export STEP**. It exports the selected objects, or every object in the list if nothing is selected, each with its own Packed setting.
5. **Clear Preview** removes the preview and shows the originals again.

Below the list, **Copy message** copies the message of the selected entry and **Copy report** the whole report, with StepOUT and Blender versions. Paste it into an issue if a model does not convert.

Below the list, **Seam side** sets the seam side for the selected object; *Global* uses the value from the settings.

The export is also available under **File → Export → STEP (.step) via StepOUT**. The Packed and Seam side settings are stored per object in the .blend file and also shown under *Object Properties → StepOUT*.

Try it with [`examples/demo_handset.blend`](examples): the two STEP files next to it are the packed and the unpacked result.

### Settings

| Setting | What it does | Default |
| --- | --- | --- |
| Seam side | Where the seam of closed (ring-shaped) packed surfaces goes: +X, −X, +Y, −Y, +Z, −Z or *Off* (where the merge starts, as before 1.3.0). If the side runs along the ring axis, the next axis is used (Y → X → Z, X → Y → Z, Z → Y → X, same sign) and the report says so. Can be overridden per object | −Y |
| Pole refinement levels | Catmull-Clark levels around poles before the rest is closed with ACC patches | 3 |
| Fit tolerance | Target deviation of the surfaces fitted at poles; more samples are used until it is met, fits above 10× the tolerance are replaced by exact sub-patches | 0.0001 mm |
| Sewing tolerance | Tolerance for sewing next to fitted surfaces | 0.001 mm |
| Unsupported | What happens with objects that cannot become NURBS: *As mesh (faceted)*, *Ignore modifier* or *Skip object* | As mesh |
| Preview accuracy | Tessellation of the preview only; the export stays exact | 0.05 mm |
| Hide originals | Hide the originals while the preview is shown | on |
| Write 2D trim curves | Some CAD applications use them; Rhino does not. The file gets 20–60% larger | off |

Blender units are written 1:1 as millimetres.

## Supported modifiers

Anything before the Subdivision modifier is fine, because StepOUT reads the cage from Blender's own evaluation. After the Subdivision modifier:

| Modifier | Behaviour |
| --- | --- |
| Mirror | Reflected in OpenCascade, halves fused |
| Boolean (object operand) | Difference, Union and Intersect in OpenCascade. The cutter is converted with its own stack. Open shells are capped temporarily, so the result matches Blender |
| Solidify (Simple, with rim, offset −1 or +1) | Exact normal offset of the NURBS shell. Always converted packed |
| Bevel (limit Angle or None) | 1 segment becomes a chamfer, more segments a fillet |
| Smooth by Angle, Weighted Normal, Triangulate, particles | Ignored, they do not change the shape |
| Displace, Boolean with a collection, Bevel by weight, anything else | Fallback, see *Unsupported* |

Objects without a Subdivision modifier (plain meshes, text) are written as planar facets.

## How it works

1. **Read the cage.** Blender evaluates the stack up to the Subdivision modifier, in world coordinates.
2. **Regular faces, exact.** A quad with four regular corners and quad neighbours gives an exact bicubic patch from its 4×4 control points. Open boundaries use phantom points and follow Blender's *Boundary Smooth* setting.
3. **Refine poles.** Faces at poles, triangles and n-gons are subdivided locally, up to three levels; every sub-face that becomes regular is exact again.
4. **Close the rest.** What remains at a pole is closed with ACC patches (Loop & Schaefer, *Approximating Catmull-Clark Subdivision Surfaces with Bicubic Patches*, 2008), which meet their neighbours without gaps.
5. **Merge.** Packed: rectangles of regular faces become one C2 B-spline surface with the minimum number of control points. Both modes: the sub-patches of each irregular face are fitted into one surface through a grid of exact points with known parameters (17×17, up to 49×49 where needed), and the fit is checked against exact points between the samples.
6. **Place seams.** A packed region that closes on itself becomes a closed surface. Its seam is moved, exactly, to the chosen side: the patch columns are re-ordered and the surface is cut by knot insertion at the iso-curve that lies flattest in a world plane, among those on that side. The report gives the largest remaining distance of a seam from its plane. If a later operation (Boolean, Bevel, Solidify) fails with the moved seams, the object is converted again with the seams left in place, with a note.
7. **Sew and rebuild the stack.** OpenCascade sews the faces into solids and redoes Mirror, Boolean, Solidify and Bevel.
8. **Check and write.** Every result must contain faces and pass OpenCascade's checks before it is written to STEP. Parts whose faces and shells are valid but which fail the final solid check are exported and marked *NURBS!* in the list, so you can look at them in your CAD application.

## Limitations

- Crease values are not evaluated yet. Sharp edges should come from support loops or a Bevel before the Subdivision modifier.
- A conversion blocks Blender until it is done (a 20-part assembly takes about 50 s).
- Rhino does not reliably read the compact tessellated meshes of STEP AP242, so fallback meshes are written as planar facets, which makes large meshes heavy.

## Project layout

| Path | Contents |
| --- | --- |
| `stepout/` | The add-on: `__init__.py` (Blender UI), `core.py` (subdivision maths, no OpenCascade), `occ.py` (OpenCascade geometry and STEP), `preview.py` (viewport preview) |
| `dist/` | Installable zip |
| `examples/` | Demo .blend and its STEP results |
| `docs/` | Website (GitHub Pages) |

## Licence

StepOUT is free software under the [GNU General Public License v3.0 or later](LICENSE), like Blender itself. It uses [OpenCascade](https://dev.opencascade.org/) through [cadquery-ocp](https://github.com/CadQuery/OCP) (LGPL 2.1), which is installed separately.

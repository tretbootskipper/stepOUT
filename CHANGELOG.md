# Changelog

## 1.2.3 – 2026-12-09

- Fix (GitHub issue, glider model): on long, thin cage faces with several poles the merged pole surface could overshoot wildly (wings turned into large twisted flaps). Pole faces are now fitted with the known sample parameters instead of chord-length parametrisation.
- The pole fit is now checked against exact points at the same parameters, on and between the samples. Previously the check projected onto the nearest surface point and could miss an overshooting fit.
- Adaptive sampling: 17×17 points, then 25, 33 and 49 per direction until the fit is within 2× the fit tolerance. Fits above 10× the tolerance are replaced by the exact sub-patches of that cage face.
- The report shows the maximum pole fit deviation per object and notes when sub-patches were kept.

## 1.2.2 – 2026-12-06

- Fix: polygon cutters whose parts touch along an edge (for example letters of engraved text) were not closed after sewing, so the Boolean failed and the whole object fell back to dense facets. Meshes are now split at non-manifold edges and sewn island by island.
- A cutter that is still open after sewing is reported by name in the message.

## 1.2.1 – 2026-12-06

- Fix: Boolean on an open shell with a non-planar opening failed with a TypeError (TopExp_Explorer) while building the temporary cap.
- Fix: a curved temporary cap could stay in the result after the Boolean, closing the open shell. The cap is now followed through sewing and removed; if that fails, the object falls back with a clear message.
- *Copy message* and *Copy report* buttons below the object list; unexpected errors include the last lines of the Python traceback.

## 1.2.0 – 2026-12-06

- Packed / Unpacked per object, stored in the .blend file. Unpacked gives one NURBS surface per cage face.
- Object list below the preview with Packed checkbox, face count and result icon. Changing Packed recomputes that object's preview.
- *All packed* / *All unpacked* buttons.
- List and viewport highlight each other.
- Export uses each object's Packed setting and exports the list when nothing is selected.
- Objects with Solidify after Subdivision are always converted packed, with a note.
- *Install OpenCascade* button in the add-on preferences; OpenCascade folder defaults to Blender's user scripts folder.
- Preview accuracy default 0.05 mm (much faster preview; export unchanged).
- Preview collection is linked to the current scene if it already exists in another scene.
- Website and README: screenshots of the exported STEP file in Rhino 7 (shaded and environment map).

## 1.1.0 – 2026-12-06

- Whole add-on in English: panel, settings, tooltips, report, messages, code comments.
- Preview collection *StepOUT Preview*, edge objects `*_NURBS_Edges`. *Clear Preview* also removes previews from older versions.

## 1.0.0 – 2026-12-05

- Solidify and Bevel after the Subdivision modifier rebuilt as NURBS.
- 2D trim curves omitted by default (Rhino does not need them; files 20–60% smaller).
- Inside-out cutter parts detected and flipped, mesh cutter normals unified, empty results treated as errors.
- Status *NURBS!* for parts that pass face and shell checks but fail the final solid check.
- Umlauts in STEP part names transliterated.

## 0.1.0 – 2026-12-05

- First add-on: sidebar panel, NURBS preview, STEP export with part names, mesh fallback, per-object report.
- Exact bicubic patches from the cage, open boundaries, adaptive refinement and ACC patches at poles.
- Regular regions merged into C2 B-spline surfaces, pole faces fitted to one surface per cage face.
- Mirror and Boolean after Subdivision in OpenCascade, including Booleans on open shells.

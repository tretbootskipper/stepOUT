# SPDX-License-Identifier: GPL-3.0-or-later
# StepOUT - SubD to NURBS / STEP for Blender
# https://github.com/tretbootskipper/stepOUT

bl_info = {
    "name": "StepOUT - SubD to NURBS / STEP",
    "author": "tretbootskipper",
    "version": (1, 3, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar (N) > StepOUT",
    "description": "Converts Subdivision modifier stacks (incl. Mirror, Boolean, Solidify, Bevel) exactly to NURBS and exports STEP",
    "doc_url": "https://tretbootskipper.github.io/stepOUT/",
    "tracker_url": "https://github.com/tretbootskipper/stepOUT/issues",
    "category": "Import-Export",
}

import os, sys, time
import bpy
from bpy.app.handlers import persistent
from bpy.props import (BoolProperty, IntProperty, FloatProperty, EnumProperty, StringProperty,
                       PointerProperty, CollectionProperty)
from bpy.types import AddonPreferences, PropertyGroup, Operator, Panel, UIList
from bpy_extras.io_utils import ExportHelper

OCP_PACKAGE = "cadquery-ocp==8.0.1.1.0"
PREVIEW_SUFFIX = "_NURBS"
EDGES_SUFFIX = "_NURBS_Edges"
OLD_COLLECTIONS = ("StepOUT Vorschau",)     # left over from versions before 1.1.0
KINDS = ("NURBS", "NURBS!", "Mesh", "skipped", "Error")
ICONS = {"NURBS": "CHECKMARK", "NURBS!": "INFO", "Mesh": "MESH_DATA", "skipped": "CANCEL", "Error": "ERROR"}
_SYNC = {"busy": False}

def default_vendor_path():
    """Default OpenCascade folder inside Blender's user scripts folder."""
    return os.path.join(bpy.utils.user_resource("SCRIPTS"), "stepout_vendor")

def _vendor_path():
    ad = bpy.context.preferences.addons.get(__package__)
    p = ad.preferences.vendor_path if ad and ad.preferences.vendor_path else default_vendor_path()
    return bpy.path.abspath(p)

def occ_available():
    p = _vendor_path()
    return os.path.isdir(os.path.join(p, "OCP"))

def ensure_occ():
    """Append OpenCascade (OCP) to the end of sys.path so Blender's own numpy keeps priority."""
    p = _vendor_path()
    if p and p not in sys.path:
        sys.path.append(p)
    try:
        import OCP  # noqa
    except ImportError as e:
        raise RuntimeError(f"OpenCascade (OCP) not found in {p} - use 'Install OpenCascade' in the add-on preferences ({e})")
    from . import occ, preview
    return occ, preview

def base_name(name):
    """Original object name for a preview object name."""
    for suf in (EDGES_SUFFIX, "_NURBS_Kanten", PREVIEW_SUFFIX):
        if name.endswith(suf):
            return name[:-len(suf)]
    return name

def _redraw():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D": a.tag_redraw()

# ---------------------------------------------------------------- per-object packing
def _refresh_one(scene_name, obj_name):
    """Convert one object again (after its Packed setting changed) and update its preview."""
    scene = bpy.data.scenes.get(scene_name); o = bpy.data.objects.get(obj_name)
    if scene is None or o is None:
        return None
    s = scene.stepout
    occ = preview = None
    try:
        occ, preview = ensure_occ()
        n, sh, kind, msg = occ.convert_selected([o], _settings_of(s))[0]
    except Exception as e:
        n, sh, kind, msg = obj_name, None, "Error", f"{type(e).__name__}: {e}"
    for it in s.items:
        if it.obj == obj_name:
            it.kind, it.msg, it.faces = kind, msg, occ.count_faces(sh) if (occ and sh is not None) else 0
    if sh is not None:
        pv = bpy.data.objects.get(obj_name + PREVIEW_SUFFIX)
        was_sel = bool(pv and pv.select_get())
        preview.show(sh, obj_name + PREVIEW_SUFFIX, lin_defl=s.preview_defl, edges=(kind != "Mesh"))
        pv = bpy.data.objects.get(obj_name + PREVIEW_SUFFIX)
        if pv and was_sel:
            pv.select_set(True); bpy.context.view_layer.objects.active = pv
    _redraw()
    return None

def _packed_update(self, context):
    scene = context.scene if context else None
    if scene is None or not hasattr(scene, "stepout"):
        return
    if any(it.obj == self.name for it in scene.stepout.items) and bpy.data.objects.get(self.name + PREVIEW_SUFFIX):
        sn, on = scene.name, self.name
        bpy.app.timers.register(lambda: _refresh_one(sn, on), first_interval=0.01)

SEAM_ITEMS = [("POS_X", "+X", "Seam on the +X side of closed surfaces"),
              ("NEG_X", "-X", "Seam on the -X side of closed surfaces"),
              ("POS_Y", "+Y", "Seam on the +Y side of closed surfaces"),
              ("NEG_Y", "-Y", "Seam on the -Y side of closed surfaces (back in the front view)"),
              ("POS_Z", "+Z", "Seam on the +Z side of closed surfaces (top)"),
              ("NEG_Z", "-Z", "Seam on the -Z side of closed surfaces (bottom)"),
              ("OFF", "Off", "Leave the seam where the region growing starts (behaviour before 1.3.0)")]
SEAM_DESC = ("Where the seam of closed NURBS surfaces (rings) goes: on the iso-curve that lies furthest towards "
             "this world direction. Exact - geometry and face count do not change. If the direction runs along "
             "the ring axis, the next axis is used and noted in the report")

def _seam_scene_update(self, context):
    for it in self.items:
        o = bpy.data.objects.get(it.obj)
        if o is not None and getattr(o, "stepout_seam_side", "GLOBAL") == "GLOBAL" and bpy.data.objects.get(it.obj + PREVIEW_SUFFIX):
            sn, on = context.scene.name, it.obj
            bpy.app.timers.register(lambda sn=sn, on=on: _refresh_one(sn, on), first_interval=0.01)

# ---------------------------------------------------------------- list <-> viewport highlight
def _index_update(self, context):
    if _SYNC["busy"] or not (0 <= self.index < len(self.items)):
        return
    it = self.items[self.index]
    ob = bpy.data.objects.get(it.obj + PREVIEW_SUFFIX) or bpy.data.objects.get(it.obj)
    vl = context.view_layer
    if ob is None or ob.name not in vl.objects:
        return
    _SYNC["busy"] = True
    try:
        for o in context.selected_objects: o.select_set(False)
        if ob.visible_get(): ob.select_set(True)
        vl.objects.active = ob
    finally:
        _SYNC["busy"] = False

@persistent
def _on_depsgraph(scene, depsgraph):
    if _SYNC["busy"]:
        return
    s = getattr(scene, "stepout", None)
    vl = bpy.context.view_layer
    ob = vl.objects.active if vl else None
    if s is None or ob is None or not len(s.items):
        return
    n = base_name(ob.name)
    for i, it in enumerate(s.items):
        if it.obj == n:
            if s.index != i:
                _SYNC["busy"] = True
                try: s.index = i
                finally: _SYNC["busy"] = False
            return

# ---------------------------------------------------------------- data
class STEPOUT_OT_install_occ(Operator):
    bl_idname = "stepout.install_occ"
    bl_label = "Install OpenCascade"
    bl_description = ("Download and install OpenCascade (" + OCP_PACKAGE + ", about 130 MB incl. dependencies) "
                      "with pip into the OpenCascade folder. Blender is blocked for a few minutes")
    def execute(self, context):
        import subprocess
        target = _vendor_path()
        os.makedirs(target, exist_ok=True)
        py = sys.executable
        try:
            subprocess.run([py, "-m", "ensurepip", "--upgrade"], capture_output=True, timeout=300)
            r = subprocess.run([py, "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
                                "--target", target, OCP_PACKAGE], capture_output=True, text=True, timeout=1800)
        except Exception as e:
            self.report({"ERROR"}, f"pip failed: {e}"); return {"CANCELLED"}
        if r.returncode != 0 or not occ_available():
            self.report({"ERROR"}, "pip failed: " + (r.stderr or r.stdout)[-400:]); return {"CANCELLED"}
        self.report({"INFO"}, f"OpenCascade installed in {target}")
        return {"FINISHED"}

class STEPOUT_Prefs(AddonPreferences):
    bl_idname = __package__
    vendor_path: StringProperty(name="OpenCascade folder", subtype="DIR_PATH", default="",
        description="Folder containing the OpenCascade Python package (cadquery-ocp). Empty = default folder in Blender's user scripts")
    def draw(self, context):
        L = self.layout
        L.prop(self, "vendor_path")
        L.label(text="Used: " + _vendor_path())
        if occ_available():
            L.label(text="OpenCascade found", icon="CHECKMARK")
        else:
            L.label(text="OpenCascade not found", icon="ERROR")
            L.operator("stepout.install_occ", icon="IMPORT")

class STEPOUT_Item(PropertyGroup):
    obj: StringProperty()
    kind: StringProperty()
    msg: StringProperty()
    faces: IntProperty()

class STEPOUT_Settings(PropertyGroup):
    max_level: IntProperty(name="Pole refinement levels", default=3, min=1, max=5,
        description="Catmull-Clark levels around poles before the remainder is closed with ACC")
    fit_tol: FloatProperty(name="Fit tolerance", default=1e-4, min=1e-6, max=0.1, precision=6, unit="LENGTH",
        description="Maximum deviation of the fitted pole faces")
    sew_tol: FloatProperty(name="Sewing tolerance", default=1e-3, min=1e-6, max=0.5, precision=5, unit="LENGTH",
        description="Tolerance for sewing faces next to fitted pole faces")
    fallback: EnumProperty(name="Unsupported", default="MESH", items=[
        ("MESH", "As mesh (faceted)", "Write Blender's final result as planar facets into the STEP file"),
        ("IGNORE", "Ignore modifier", "Leave out unsupported modifiers after Subdivision (smooth NURBS)"),
        ("SKIP", "Skip object", "Do not export the object")],
        description="What happens with objects that cannot be converted to NURBS")
    seam_side: EnumProperty(name="Seam side", default="NEG_Y", items=SEAM_ITEMS, update=_seam_scene_update,
        description=SEAM_DESC)
    preview_defl: FloatProperty(name="Preview accuracy", default=0.05, min=0.0005, max=1.0, precision=4, unit="LENGTH",
        description="Tessellation accuracy of the preview mesh")
    hide_originals: BoolProperty(name="Hide originals", default=True,
        description="Hide the original objects while the preview is shown")
    pcurves: BoolProperty(name="Write 2D trim curves", default=False,
        description="For applications that use 2D trim curves. Rhino does not need them; the file gets about 20-60% larger")
    show_settings: BoolProperty(name="Settings", default=False)
    items: CollectionProperty(type=STEPOUT_Item)
    index: IntProperty(default=0, update=_index_update)
    last_info: StringProperty()

def _settings_of(s):
    return dict(max_level=s.max_level, fit_tol=s.fit_tol, sew_tol=s.sew_tol, fallback=s.fallback, seam_side=s.seam_side)

def _targets(context):
    """Selected objects; preview objects stand for their originals. Nothing selected -> the list."""
    out, seen = [], set()
    for o in context.selected_objects:
        src = bpy.data.objects.get(base_name(o.name))
        if src and src.type in {"MESH", "FONT", "CURVE"} and src.name not in seen:
            seen.add(src.name); out.append(src)
    return out

def _list_objects(context):
    return [bpy.data.objects[it.obj] for it in context.scene.stepout.items if it.obj in bpy.data.objects]

def _run(context, op, objs):
    occ, preview = ensure_occ()
    if not objs:
        op.report({"WARNING"}, "No suitable objects selected"); return None, None
    wm = context.window_manager; wm.progress_begin(0, len(objs))
    t0 = time.time()
    try:
        res = occ.convert_selected(objs, _settings_of(context.scene.stepout), progress=wm.progress_update)
    finally:
        wm.progress_end()
    s = context.scene.stepout
    cnt = {k: sum(1 for r in res if r[2] == k) for k in KINDS}
    s.last_info = f"{len(res)} objects in {time.time() - t0:.1f}s: " + ", ".join(f"{v} {k}" for k, v in cnt.items() if v)
    return res, (occ, preview)

# ---------------------------------------------------------------- operators
class STEPOUT_OT_preview(Operator):
    bl_idname = "stepout.preview"
    bl_label = "NURBS Preview"
    bl_description = "Convert the selected objects and show them as a NURBS preview with a list below"
    bl_options = {"REGISTER"}
    def execute(self, context):
        try:
            res, mods = _run(context, self, _targets(context))
        except RuntimeError as e:
            self.report({"ERROR"}, str(e)); return {"CANCELLED"}
        if res is None: return {"CANCELLED"}
        occ, preview = mods
        s = context.scene.stepout
        known = {it.obj: it for it in s.items}
        _SYNC["busy"] = True
        try:
            for o in context.selected_objects: o.select_set(False)
            for n, sh, kind, msg in res:
                it = known.get(n) or s.items.add()
                it.obj, it.kind, it.msg, it.faces = n, kind, msg, occ.count_faces(sh)
                if sh is None: continue
                preview.show(sh, n + PREVIEW_SUFFIX, lin_defl=s.preview_defl, edges=(kind != "Mesh"))
                if s.hide_originals and n in bpy.data.objects: bpy.data.objects[n].hide_set(True)
        finally:
            _SYNC["busy"] = False
        s.index = next((i for i, it in enumerate(s.items) if it.obj == res[0][0]), 0)
        self.report({"INFO"}, s.last_info); return {"FINISHED"}

class STEPOUT_OT_clear(Operator):
    bl_idname = "stepout.clear_preview"
    bl_label = "Clear Preview"
    bl_description = "Remove the preview objects and the list, show the originals again"
    def execute(self, context):
        from . import preview as pv
        for cname in (pv.COLL,) + OLD_COLLECTIONS:
            c = bpy.data.collections.get(cname)
            if not c: continue
            for o in list(c.objects):
                base = base_name(o.name)
                me = o.data; bpy.data.objects.remove(o, do_unlink=True)
                if me and me.users == 0: bpy.data.meshes.remove(me)
                ob = bpy.data.objects.get(base)
                if ob and ob.name in context.view_layer.objects: ob.hide_set(False)
            if not c.objects: bpy.data.collections.remove(c)
        for m in [m for m in bpy.data.materials if m.name.startswith("StepOUT_") and m.users == 0]:
            bpy.data.materials.remove(m)
        context.scene.stepout.items.clear()
        return {"FINISHED"}

class STEPOUT_OT_set_packed(Operator):
    bl_idname = "stepout.set_packed"
    bl_label = "Set Packed"
    bl_description = "Set Packed or Unpacked for every object in the list"
    packed: BoolProperty(default=True)
    def execute(self, context):
        for o in _list_objects(context):
            if o.stepout_packed != self.packed:
                o.stepout_packed = self.packed     # triggers the preview refresh
        return {"FINISHED"}

class STEPOUT_OT_export(Operator, ExportHelper):
    bl_idname = "stepout.export_step"
    bl_label = "Export STEP"
    bl_description = ("Export as NURBS into one STEP file (millimetres): the selected objects, "
                      "or every object in the list if nothing is selected. Uses each object's Packed setting")
    filename_ext = ".step"
    filter_glob: StringProperty(default="*.step;*.stp", options={"HIDDEN"})
    def execute(self, context):
        objs = _targets(context) or _list_objects(context)
        try:
            res, mods = _run(context, self, objs)
            if res is None: return {"CANCELLED"}
            how, ok = mods[0].write_step([(n, sh) for n, sh, k, m in res], self.filepath, context.scene.stepout.pcurves)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e)); return {"CANCELLED"}
        s = context.scene.stepout
        known = {it.obj: it for it in s.items}
        for n, sh, kind, msg in res:
            if n in known:
                known[n].kind, known[n].msg, known[n].faces = kind, msg, mods[0].count_faces(sh)
        s.last_info += f" | STEP {how}: {'ok' if ok else 'FAILED'}"
        self.report({"INFO"} if ok else {"ERROR"}, s.last_info)
        return {"FINISHED"} if ok else {"CANCELLED"}

def _item_text(it):
    return f"{it.obj}: {it.kind}\n{it.msg}".strip()

class STEPOUT_OT_copy_message(Operator):
    bl_idname = "stepout.copy_message"
    bl_label = "Copy Message"
    bl_description = "Copy the message of the active list entry to the clipboard"
    def execute(self, context):
        s = context.scene.stepout
        if not (0 <= s.index < len(s.items)):
            self.report({"WARNING"}, "No list entry selected"); return {"CANCELLED"}
        context.window_manager.clipboard = _item_text(s.items[s.index])
        self.report({"INFO"}, "Message copied"); return {"FINISHED"}

class STEPOUT_OT_copy_report(Operator):
    bl_idname = "stepout.copy_report"
    bl_label = "Copy Report"
    bl_description = "Copy the whole report (all list entries with their messages) to the clipboard"
    def execute(self, context):
        s = context.scene.stepout
        mod = sys.modules.get(__package__)
        ver = ".".join(str(v) for v in mod.bl_info["version"]) if mod else "?"
        head = f"StepOUT {ver}, Blender {bpy.app.version_string}\n{s.last_info}\n"
        context.window_manager.clipboard = head + "\n".join(_item_text(it) for it in s.items)
        self.report({"INFO"}, f"Report with {len(s.items)} entries copied"); return {"FINISHED"}

# ---------------------------------------------------------------- UI
class STEPOUT_UL_items(UIList):
    bl_idname = "STEPOUT_UL_items"
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        ob = bpy.data.objects.get(item.obj)
        pv = bpy.data.objects.get(item.obj + PREVIEW_SUFFIX)
        selected = bool((pv and pv.select_get()) or (ob and ob.select_get()))
        row = layout.row(align=True)
        row.label(text=item.obj, icon=ICONS.get(item.kind, "DOT"))
        if selected:
            row.label(text="", icon="RESTRICT_SELECT_OFF")
        row.label(text=f"{item.faces} faces")
        sub = row.row(align=True)
        sub.enabled = ob is not None and item.kind.startswith("NURBS")
        if ob is not None:
            sub.prop(ob, "stepout_packed", text="Packed")

class STEPOUT_PT_panel(Panel):
    bl_space_type = "VIEW_3D"; bl_region_type = "UI"; bl_category = "StepOUT"; bl_label = "SubD to NURBS / STEP"
    def draw(self, context):
        s = context.scene.stepout; L = self.layout
        if not occ_available():
            L.label(text="OpenCascade not installed", icon="ERROR")
            L.operator("stepout.install_occ", icon="IMPORT")
            return
        n = len(_targets(context))
        L.label(text=f"{n} object(s) selected", icon="RESTRICT_SELECT_OFF")
        col = L.column(align=True)
        col.operator("stepout.preview", icon="HIDE_OFF")
        col.operator("stepout.clear_preview", icon="TRASH")
        if len(s.items):
            box = L.box()
            box.label(text=s.last_info or "Converted objects")
            box.template_list("STEPOUT_UL_items", "", s, "items", s, "index", rows=6)
            r = box.row(align=True)
            r.operator("stepout.set_packed", text="All packed", icon="CHECKBOX_HLT").packed = True
            r.operator("stepout.set_packed", text="All unpacked", icon="CHECKBOX_DEHLT").packed = False
            if 0 <= s.index < len(s.items):
                it = s.items[s.index]
                if it.kind != "NURBS":
                    first = it.msg.split("\n")[0]
                    for k in range(0, min(len(first), 270), 90):
                        box.label(text=first[k:k + 90])
                ob = bpy.data.objects.get(it.obj)
                if ob is not None:
                    r3 = box.row(align=True)
                    r3.enabled = bool(ob.stepout_packed)
                    r3.prop(ob, "stepout_seam_side", text=f"Seam side ({it.obj})")
                r2 = box.row(align=True)
                r2.operator("stepout.copy_message", text="Copy message", icon="COPYDOWN")
                r2.operator("stepout.copy_report", text="Copy report", icon="TEXT")
        L.operator("stepout.export_step", icon="EXPORT")
        b = L.box()
        b.prop(s, "show_settings", icon="TRIA_DOWN" if s.show_settings else "TRIA_RIGHT", emboss=False)
        if s.show_settings:
            b.prop(s, "seam_side")
            b.prop(s, "max_level"); b.prop(s, "fit_tol"); b.prop(s, "sew_tol"); b.prop(s, "fallback")
            b.prop(s, "preview_defl"); b.prop(s, "hide_originals"); b.prop(s, "pcurves")

class STEPOUT_PT_object(Panel):
    bl_space_type = "PROPERTIES"; bl_region_type = "WINDOW"; bl_context = "object"; bl_label = "StepOUT"
    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type in {"MESH", "FONT", "CURVE"}
    def draw(self, context):
        self.layout.prop(context.object, "stepout_packed")
        r = self.layout.row(); r.enabled = bool(context.object.stepout_packed)
        r.prop(context.object, "stepout_seam_side")

classes = (STEPOUT_OT_install_occ, STEPOUT_Prefs, STEPOUT_Item, STEPOUT_Settings, STEPOUT_OT_preview, STEPOUT_OT_clear,
           STEPOUT_OT_set_packed, STEPOUT_OT_copy_message, STEPOUT_OT_copy_report, STEPOUT_OT_export, STEPOUT_UL_items, STEPOUT_PT_panel, STEPOUT_PT_object)

def menu_export(self, context):
    self.layout.operator(STEPOUT_OT_export.bl_idname, text="STEP (.step) via StepOUT")

def register():
    for c in classes: bpy.utils.register_class(c)
    bpy.types.Scene.stepout = PointerProperty(type=STEPOUT_Settings)
    bpy.types.Object.stepout_packed = BoolProperty(name="Packed", default=True, update=_packed_update,
        description="Packed: regular regions merged into large NURBS surfaces. "
                    "Unpacked: one NURBS surface per cage face, easier to edit in a NURBS application")
    bpy.types.Object.stepout_seam_side = EnumProperty(name="Seam side", default="GLOBAL", update=_packed_update,
        items=[("GLOBAL", "Global", "Use the seam side from the StepOUT settings")] + SEAM_ITEMS,
        description=SEAM_DESC + ". Only packed surfaces can be closed")
    bpy.types.TOPBAR_MT_file_export.append(menu_export)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)

def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    del bpy.types.Object.stepout_seam_side
    del bpy.types.Object.stepout_packed
    del bpy.types.Scene.stepout
    for c in reversed(classes): bpy.utils.unregister_class(c)

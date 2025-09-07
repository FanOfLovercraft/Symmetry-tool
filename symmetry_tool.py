import bpy
import bmesh
import os
import json
from mathutils import Vector
from mathutils.kdtree import KDTree
from collections import deque
from datetime import datetime


# ------------------------------------------------------------------------
# Properties stored in Scene.symmetry_tool
# ------------------------------------------------------------------------
class SYM_Props(bpy.types.PropertyGroup):
    axis: bpy.props.EnumProperty(
        name="Axis",
        description="Axis to enforce symmetry across",
        items=[
            ('X', "X", "Mirror across X-axis"),
            ('Y', "Y", "Mirror across Y-axis"),
            ('Z', "Z", "Mirror across Z-axis"),
        ],
        default='X'
    )
    threshold: bpy.props.FloatProperty(
        name="Threshold",
        description="Tolerance for detecting symmetrical vertices",
        default=0.0001,
        min=1e-6,
        precision=6
    )
    make_groups: bpy.props.BoolProperty(
        name="Create Vertex Groups",
        description="Make vertex groups for left/right/middle/unassigned",
        default=True
    )
    reverse: bpy.props.BoolProperty(
        name="Reverse",
        description="Swap mirror direction (right→left instead of left→right)",
        default=False
    )
    filepath: bpy.props.StringProperty(
        name="JSON File",
        description="Optional: choose symmetry JSON to load (otherwise latest for axis is used)",
        subtype="FILE_PATH"
    )


# ------------------------------------------------------------------------
# Operator: Save symmetry data to JSON
# ------------------------------------------------------------------------
class SYM_OT_SaveData(bpy.types.Operator):
    bl_idname = "symmetry.save_data"
    bl_label = "Save Symmetry Data"
    bl_description = "Analyze mesh symmetry and save to JSON"

    def execute(self, context):
        obj = context.object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object")
            return {'CANCELLED'}

        scene = context.scene
        axis = scene.symmetry_tool.axis
        threshold = scene.symmetry_tool.threshold
        make_groups = scene.symmetry_tool.make_groups

        verts = obj.data.vertices

        # Build KDTree for fast lookup
        tree = KDTree(len(verts))
        for i, v in enumerate(verts):
            tree.insert(v.co, i)
        tree.balance()

        middle = set()
        sym_pairs = []
        assigned = set()

        # Detect symmetrical pairs and middle verts
        for i, v in enumerate(verts):
            if i in assigned:
                continue
            coord = getattr(v.co, axis.lower())
            if abs(coord) < threshold:
                middle.add(i)
                assigned.add(i)
            else:
                mirrored = v.co.copy()
                setattr(mirrored, axis.lower(), -coord)
                _, j, dist = tree.find(mirrored)
                if j != i and j not in assigned and dist < threshold:
                    if getattr(verts[i].co, axis.lower()) <= getattr(verts[j].co, axis.lower()):
                        sym_pairs.append([i, j])
                    else:
                        sym_pairs.append([j, i])
                    assigned.update([i, j])

        all_idxs = set(range(len(verts)))
        unassigned = list(all_idxs - assigned)

        # Optionally assign vertex groups
        if make_groups:
            def assign_group(name, indices):
                vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                if indices:
                    vg.add(indices, 1.0, 'REPLACE')

            left = [i for i, _ in sym_pairs]
            right = [j for _, j in sym_pairs]
            assign_group("SymLeft", left)
            assign_group("SymRight", right)
            assign_group("MiddleVerts", list(middle))
            assign_group("UnassignedVerts", unassigned)

        # Save JSON
        blend_name = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0] or "untitled"
        date_str = datetime.now().strftime("%Y-%m-%d")
        filename = f"{blend_name}_{date_str}_{axis}_symmetry_data.json"
        file_path = bpy.path.abspath(f"//{filename}")

        save_data = {
            "axis": axis,
            "middle": list(middle),
            "sym_pairs": sym_pairs,
            "unassigned": unassigned
        }
        with open(file_path, 'w') as f:
            json.dump(save_data, f, indent=2)

        self.report({'INFO'}, f"Saved symmetry data: {filename} (axis {axis})")
        return {'FINISHED'}


# ------------------------------------------------------------------------
# Operator: Apply symmetry from JSON
# ------------------------------------------------------------------------
class SYM_OT_ApplyData(bpy.types.Operator):
    bl_idname = "symmetry.apply_data"
    bl_label = "Apply Symmetry"
    bl_description = "Load symmetry JSON and enforce symmetry in Edit Mode"

    def execute(self, context):
        obj = context.object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object")
            return {'CANCELLED'}

        if context.mode != 'EDIT_MESH':
            self.report({'ERROR'}, "Must be in Edit Mode")
            return {'CANCELLED'}

        me = obj.data
        scene = context.scene
        axis = scene.symmetry_tool.axis

        # Pick JSON file
        if scene.symmetry_tool.filepath and os.path.exists(scene.symmetry_tool.filepath):
            json_path = scene.symmetry_tool.filepath
        else:
            blend_name = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0]
            folder = bpy.path.abspath("//")
            files = [
                f for f in os.listdir(folder)
                if f.startswith(blend_name) and f.endswith(f"_{axis}_symmetry_data.json")
            ]
            if not files:
                self.report({'ERROR'}, f"No symmetry JSON for axis {axis}")
                return {'CANCELLED'}
            latest = max(files, key=lambda f: os.path.getmtime(os.path.join(folder, f)))
            json_path = os.path.join(folder, latest)

        with open(json_path, "r") as f:
            data = json.load(f)

        pairs = data.get("sym_pairs", [])
        middles = set(data.get("middle", []))
        file_axis = data.get("axis", axis)

        bm = bmesh.from_edit_mesh(me)
        bm.verts.ensure_lookup_table()

        n_middles = n_pairs = n_skipped = 0

        # Snap middle verts
        for idx in middles:
            if 0 <= idx < len(bm.verts):
                setattr(bm.verts[idx].co, file_axis.lower(), 0.0)
                n_middles += 1
            else:
                n_skipped += 1

        # Enforce symmetry
        for left_idx, right_idx in pairs:
            if left_idx >= len(bm.verts) or right_idx >= len(bm.verts):
                n_skipped += 1
                continue

            vl = bm.verts[left_idx].co.copy()
            vr = bm.verts[right_idx].co.copy()

            if scene.symmetry_tool.reverse:
                mirrored = vr.copy()
                setattr(mirrored, file_axis.lower(), -getattr(vr, file_axis.lower()))
                bm.verts[left_idx].co = mirrored
            else:
                mirrored = vl.copy()
                setattr(mirrored, file_axis.lower(), -getattr(vl, file_axis.lower()))
                bm.verts[right_idx].co = mirrored

            n_pairs += 1

        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)

        self.report(
            {'INFO'},
            f"Applied symmetry ({file_axis}) | Middles: {n_middles}, Pairs: {n_pairs}, Skipped: {n_skipped}"
        )
        return {'FINISHED'}


# ------------------------------------------------------------------------
# UI Panel
# ------------------------------------------------------------------------
class SYM_PT_MainPanel(bpy.types.Panel):
    bl_label = "Symmetry Tool"
    bl_idname = "SYM_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Symmetry"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        props = scene.symmetry_tool

        box = layout.box()
        box.label(text="Save Symmetry Data", icon="EXPORT")
        box.prop(props, "axis")
        box.prop(props, "threshold")
        box.prop(props, "make_groups")
        box.operator("symmetry.save_data", icon="EXPORT")

        box = layout.box()
        box.label(text="Apply Symmetry", icon="IMPORT")
        box.prop(props, "axis")
        box.prop(props, "reverse")
        box.prop(props, "filepath")
        box.operator("symmetry.apply_data", icon="IMPORT")


# ------------------------------------------------------------------------
# Registration
# ------------------------------------------------------------------------
classes = (
    SYM_Props,
    SYM_OT_SaveData,
    SYM_OT_ApplyData,
    SYM_PT_MainPanel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.symmetry_tool = bpy.props.PointerProperty(type=SYM_Props)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.symmetry_tool
import bpy
import bmesh
import os
import json
from mathutils import Vector
from mathutils.kdtree import KDTree
from collections import deque
from datetime import datetime


# ------------------------------------------------------------------------
# Properties stored in Scene.symmetry_tool
# ------------------------------------------------------------------------
class SYM_Props(bpy.types.PropertyGroup):
    axis: bpy.props.EnumProperty(
        name="Axis",
        description="Axis to enforce symmetry across",
        items=[
            ('X', "X", "Mirror across X-axis"),
            ('Y', "Y", "Mirror across Y-axis"),
            ('Z', "Z", "Mirror across Z-axis"),
        ],
        default='X'
    )
    threshold: bpy.props.FloatProperty(
        name="Threshold",
        description="Tolerance for detecting symmetrical vertices",
        default=0.0001,
        min=1e-6,
        precision=6
    )
    make_groups: bpy.props.BoolProperty(
        name="Create Vertex Groups",
        description="Make vertex groups for left/right/middle/unassigned",
        default=True
    )
    reverse: bpy.props.BoolProperty(
        name="Reverse",
        description="Swap mirror direction (right→left instead of left→right)",
        default=False
    )
    filepath: bpy.props.StringProperty(
        name="JSON File",
        description="Optional: choose symmetry JSON to load (otherwise latest for axis is used)",
        subtype="FILE_PATH"
    )


# ------------------------------------------------------------------------
# Operator: Save symmetry data to JSON
# ------------------------------------------------------------------------
class SYM_OT_SaveData(bpy.types.Operator):
    bl_idname = "symmetry.save_data"
    bl_label = "Save Symmetry Data"
    bl_description = "Analyze mesh symmetry and save to JSON"

    def execute(self, context):
        obj = context.object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object")
            return {'CANCELLED'}

        scene = context.scene
        axis = scene.symmetry_tool.axis
        threshold = scene.symmetry_tool.threshold
        make_groups = scene.symmetry_tool.make_groups

        verts = obj.data.vertices

        # Build KDTree for fast lookup
        tree = KDTree(len(verts))
        for i, v in enumerate(verts):
            tree.insert(v.co, i)
        tree.balance()

        middle = set()
        sym_pairs = []
        assigned = set()

        # Detect symmetrical pairs and middle verts
        for i, v in enumerate(verts):
            if i in assigned:
                continue
            coord = getattr(v.co, axis.lower())
            if abs(coord) < threshold:
                middle.add(i)
                assigned.add(i)
            else:
                mirrored = v.co.copy()
                setattr(mirrored, axis.lower(), -coord)
                _, j, dist = tree.find(mirrored)
                if j != i and j not in assigned and dist < threshold:
                    if getattr(verts[i].co, axis.lower()) <= getattr(verts[j].co, axis.lower()):
                        sym_pairs.append([i, j])
                    else:
                        sym_pairs.append([j, i])
                    assigned.update([i, j])

        all_idxs = set(range(len(verts)))
        unassigned = list(all_idxs - assigned)

        # Optionally assign vertex groups
        if make_groups:
            def assign_group(name, indices):
                vg = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                if indices:
                    vg.add(indices, 1.0, 'REPLACE')

            left = [i for i, _ in sym_pairs]
            right = [j for _, j in sym_pairs]
            assign_group("SymLeft", left)
            assign_group("SymRight", right)
            assign_group("MiddleVerts", list(middle))
            assign_group("UnassignedVerts", unassigned)

        # Save JSON
        blend_name = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0] or "untitled"
        date_str = datetime.now().strftime("%Y-%m-%d")
        filename = f"{blend_name}_{date_str}_{axis}_symmetry_data.json"
        file_path = bpy.path.abspath(f"//{filename}")

        save_data = {
            "axis": axis,
            "middle": list(middle),
            "sym_pairs": sym_pairs,
            "unassigned": unassigned
        }
        with open(file_path, 'w') as f:
            json.dump(save_data, f, indent=2)

        self.report({'INFO'}, f"Saved symmetry data: {filename} (axis {axis})")
        return {'FINISHED'}


# ------------------------------------------------------------------------
# Operator: Apply symmetry from JSON
# ------------------------------------------------------------------------
class SYM_OT_ApplyData(bpy.types.Operator):
    bl_idname = "symmetry.apply_data"
    bl_label = "Apply Symmetry"
    bl_description = "Load symmetry JSON and enforce symmetry in Edit Mode"

    def execute(self, context):
        obj = context.object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object")
            return {'CANCELLED'}

        if context.mode != 'EDIT_MESH':
            self.report({'ERROR'}, "Must be in Edit Mode")
            return {'CANCELLED'}

        me = obj.data
        scene = context.scene
        axis = scene.symmetry_tool.axis

        # Pick JSON file
        if scene.symmetry_tool.filepath and os.path.exists(scene.symmetry_tool.filepath):
            json_path = scene.symmetry_tool.filepath
        else:
            blend_name = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0]
            folder = bpy.path.abspath("//")
            files = [
                f for f in os.listdir(folder)
                if f.startswith(blend_name) and f.endswith(f"_{axis}_symmetry_data.json")
            ]
            if not files:
                self.report({'ERROR'}, f"No symmetry JSON for axis {axis}")
                return {'CANCELLED'}
            latest = max(files, key=lambda f: os.path.getmtime(os.path.join(folder, f)))
            json_path = os.path.join(folder, latest)

        with open(json_path, "r") as f:
            data = json.load(f)

        pairs = data.get("sym_pairs", [])
        middles = set(data.get("middle", []))
        file_axis = data.get("axis", axis)

        bm = bmesh.from_edit_mesh(me)
        bm.verts.ensure_lookup_table()

        n_middles = n_pairs = n_skipped = 0

        # Snap middle verts
        for idx in middles:
            if 0 <= idx < len(bm.verts):
                setattr(bm.verts[idx].co, file_axis.lower(), 0.0)
                n_middles += 1
            else:
                n_skipped += 1

        # Enforce symmetry
        for left_idx, right_idx in pairs:
            if left_idx >= len(bm.verts) or right_idx >= len(bm.verts):
                n_skipped += 1
                continue

            vl = bm.verts[left_idx].co.copy()
            vr = bm.verts[right_idx].co.copy()

            if scene.symmetry_tool.reverse:
                mirrored = vr.copy()
                setattr(mirrored, file_axis.lower(), -getattr(vr, file_axis.lower()))
                bm.verts[left_idx].co = mirrored
            else:
                mirrored = vl.copy()
                setattr(mirrored, file_axis.lower(), -getattr(vl, file_axis.lower()))
                bm.verts[right_idx].co = mirrored

            n_pairs += 1

        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)

        self.report(
            {'INFO'},
            f"Applied symmetry ({file_axis}) | Middles: {n_middles}, Pairs: {n_pairs}, Skipped: {n_skipped}"
        )
        return {'FINISHED'}


# ------------------------------------------------------------------------
# UI Panel
# ------------------------------------------------------------------------
class SYM_PT_MainPanel(bpy.types.Panel):
    bl_label = "Symmetry Tool"
    bl_idname = "SYM_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Symmetry"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        props = scene.symmetry_tool

        box = layout.box()
        box.label(text="Save Symmetry Data", icon="EXPORT")
        box.prop(props, "axis")
        box.prop(props, "threshold")
        box.prop(props, "make_groups")
        box.operator("symmetry.save_data", icon="EXPORT")

        box = layout.box()
        box.label(text="Apply Symmetry", icon="IMPORT")
        box.prop(props, "axis")
        box.prop(props, "reverse")
        box.prop(props, "filepath")
        box.operator("symmetry.apply_data", icon="IMPORT")


# ------------------------------------------------------------------------
# Registration
# ------------------------------------------------------------------------
classes = (
    SYM_Props,
    SYM_OT_SaveData,
    SYM_OT_ApplyData,
    SYM_PT_MainPanel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.symmetry_tool = bpy.props.PointerProperty(type=SYM_Props)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.symmetry_tool

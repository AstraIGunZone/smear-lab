# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender adapter for Smear Lab: one editable motion smear from two sampled poses."""

from array import array
from hashlib import blake2b

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Matrix, Vector

from .smear_math import has_motion, smear_vertices


_FMIN = -1048574
_FMAX = 1048574
_COL = "smear_lab_collection"
_OBJ = "smear_lab_generated"
_KIND = "_smear_lab_kind"
_OUTPUT = "motion_smear_v1"
_GROUP = "output_collection_v1"
_MESH = "output_mesh_v1"
_ACTION = "visibility_action_v1"
_SRC = "smear_lab_source"
_FIRST = "smear_lab_frame"


class SmearError(ValueError):
    """An actionable error for the artist; no output should be left behind."""


def _active_source(context):
    obj = context.view_layer.objects.active
    if context.mode != 'OBJECT':
        raise SmearError("Switch to Object Mode to generate a smear.")
    if not obj or obj.type != 'MESH' or not obj.select_get():
        raise SmearError("Select one animated mesh object, not its armature or collection.")
    selection = context.selected_objects
    if len(selection) != 1 or selection[0] != obj:
        raise SmearError("Select only the one mesh you want to smear.")
    if _managed(obj):
        raise SmearError("Select the original animated mesh, not its generated smear.")
    if context.scene.library and not context.scene.override_library:
        raise SmearError("Use a local scene to store the generated mesh.")
    return obj


def _managed(obj):
    # Two markers, not the object's name. Kept or unrelated objects survive clearing.
    return obj.get(_KIND) == _OUTPUT and bool(obj.get(_OBJ))


def _output_collections(scene):
    return [
        col for col in scene.collection.children
        if col.get(_KIND) == _GROUP and bool(col.get(_COL))
    ]


def _shared_collection(col, scene):
    # A collection may have more than one parent, or be used as an instance.
    # Never clear another scene or silently change the contents of an instance.
    if col.library or col.users > 1:
        return True
    return any(
        other != scene and col in list(other.collection.children_recursive)
        for other in bpy.data.scenes
    )


def _own_collection(scene):
    for col in _output_collections(scene):
        if not _shared_collection(col, scene):
            return col, False
    # A user-created collection of the same name receives no special treatment.
    col = bpy.data.collections.new("Smear Lab")
    try:
        col[_COL] = True
        col[_KIND] = _GROUP
        scene.collection.children.link(col)
    except Exception:
        bpy.data.collections.remove(col)
        raise
    return col, True


def _matching(scene, source, frame):
    for col in _output_collections(scene):
        if not _shared_collection(col, scene):
            for obj in col.objects:
                if _managed(obj) and obj.get(_SRC) == source and obj.get(_FIRST) == frame:
                    yield col, obj


def _topology(mesh):
    """Compare ordered connectivity, not only vertex counts, before matching points."""
    h = blake2b(digest_size=16)
    for collection, prop, n in (
        (mesh.edges, "vertices", len(mesh.edges) * 2),
        (mesh.loops, "vertex_index", len(mesh.loops)),
        (mesh.polygons, "loop_total", len(mesh.polygons)),
    ):
        if n:
            vals = array('i', [0]) * n
            collection.foreach_get(prop, vals)
            h.update(vals)
    return len(mesh.vertices), len(mesh.edges), len(mesh.loops), len(mesh.polygons), h.digest()


def _world_vertices(mesh, matrix):
    if not len(mesh.vertices):
        raise SmearError("The evaluated mesh has no vertices at one of the sampled frames.")
    return [tuple(matrix @ v.co) for v in mesh.vertices]


def _sample(context, source, frame):
    context.scene.frame_set(frame)
    dg = context.evaluated_depsgraph_get()
    evaluated = source.evaluated_get(dg)
    mesh = evaluated.to_mesh()
    if mesh is None:
        raise SmearError("Blender could not evaluate the selected mesh.")
    try:
        return _world_vertices(mesh, evaluated.matrix_world), _topology(mesh)
    finally:
        evaluated.to_mesh_clear()


def _anchor(context, source, frame):
    context.scene.frame_set(frame)
    dg = context.evaluated_depsgraph_get()
    evaluated = source.evaluated_get(dg)
    wm = evaluated.matrix_world.copy()
    mats = [slot.material.original if slot.material else None for slot in evaluated.material_slots]
    color = tuple(evaluated.color)
    mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=dg)
    if mesh is None:
        raise SmearError("Blender could not create the editable snapshot.")
    return mesh, wm, mats, color


def _transform_for_output(world):
    # An unparented Blender object cannot store shear. Use an ordinary object
    # transform and bake any remaining shear into the new vertices. For a
    # singular source scale an invertible, translation-only basis also works.
    loc, rot, scale = world.decompose()
    basis = Matrix.LocRotScale(loc, rot, scale)
    try:
        inv = basis.inverted()
    except ValueError:
        basis = Matrix.Translation(world.to_translation())
        inv = basis.inverted()
    return basis, inv


def _detail_islands(mesh, coordinates):
    """Return vertex indices of small, disconnected islands, relative to the
    largest *connected* island, not the overall mesh width. A sprinkle of
    equally sized disconnected particles should never all become 'details'.
    Works on evaluated mesh indices; it doesn't assume base topology.
    """
    count = len(coordinates)
    if count < 2:
        return []
    roots = list(range(count))
    sizes = [1] * count

    def root(v):
        while roots[v] != v:
            roots[v] = roots[roots[v]]
            v = roots[v]
        return v

    endpoints = array('i', [0]) * (2 * len(mesh.edges))
    mesh.edges.foreach_get("vertices", endpoints)
    ends = iter(endpoints)
    for a, b in zip(ends, ends):
        a, b = root(a), root(b)
        if a != b:
            if sizes[a] < sizes[b]:
                a, b = b, a
            roots[b] = a
            sizes[a] += sizes[b]
    ids = [root(i) for i in range(count)]
    if sizes[ids[0]] == count:
        return []
    bounds = {}
    for component, (x, y, z) in zip(ids, coordinates):
        box = bounds.get(component)
        if box is None:
            bounds[component] = [x, y, z, x, y, z]
        else:
            box[0] = min(x, box[0])
            box[1] = min(y, box[1])
            box[2] = min(z, box[2])
            box[3] = max(x, box[3])
            box[4] = max(y, box[4])
            box[5] = max(z, box[5])
    # AABB diagonal in world units; rotation, scale and thin but long
    # trailing feathers are better respected than a vertex-count cutoff.
    diag_sq = {k: sum((hi-lo)**2 for lo, hi in zip(box[:3], box[3:]))
               for k, box in bounds.items()}
    threshold = max(diag_sq.values()) * (0.22 ** 2)
    small = {k for k, length in diag_sq.items() if length < threshold}
    return [i for i, component in enumerate(ids) if component in small]


def _feature_weights(mesh, source, coordinates, settings):
    name = settings.pin_group
    weights = None
    if name:
        group = source.vertex_groups.get(name)
        if group is None:
            raise SmearError(f'Pin group "{name}" is not on this mesh. Pick a group or clear Pin Group.')
        idx = group.index
        # Read the anchor's actual evaluated deform layer (also supports
        # stable evaluated Subsurf/Mirror); base indices need not match.
        weights = [next((entry.weight for entry in vert.groups if entry.group == idx), 0.0)
                   for vert in mesh.vertices]
        if not any(value > 0.0 for value in weights):
            raise SmearError(f'Pin group "{name}" has no positive weights on the evaluated mesh.')
    details = _detail_islands(mesh, coordinates) if settings.protect_details else []
    if details:
        if weights is None:
            weights = [0.0] * len(coordinates)
        for i in details:
            weights[i] = 1.0
    return weights, len(details)


def _prune_static_surfaces(mesh, anchor, points):
    """Output only the changing shell. Never edit/hide the source.

    Pinning a copied eye to its old position isn't enough: its coincident
    polygons would still be rendered twice. Remove all fully stationary
    faces on the generated mesh, including protected disconnected pieces;
    keep bridges with *any* moved corner, so soft masks attach naturally.
    Stationary surfaces are already provided by the live source object.
    """
    if not len(mesh.polygons):
        raise SmearError("Graphic Trail needs mesh faces. Use Classic Snapshot for a wire mesh.")
    spans = [max(p[k] for p in anchor) - min(p[k] for p in anchor) for k in range(3)]
    # Relative to the performer, NOT its distance from the world origin.
    tolerance_sq = max(max(spans) * 2e-7, 1e-12) ** 2
    moving = [sum((a-b)**2 for a, b in zip(p, q)) > tolerance_sq
              for p, q in zip(anchor, points)]
    static = {poly.index for poly in mesh.polygons if not any(moving[i] for i in poly.vertices)}
    if len(static) == len(mesh.polygons):
        raise SmearError("No trail remains. Increase Strength, loosen the pin group, or turn off Protect Small Islands.")
    if not static:
        return 0
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[i] for i in static], context='FACES')
        # Also remove loose remnants; an omitted eye shouldn't survive in
        # output bounds, Edit Mode, or a later export as a wire/point cloud.
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.update()
    return len(static)


def _set_world_vertices(mesh, points, inverse):
    coords = array('f')
    for point in points:
        coords.extend(inverse @ Vector(point))
    mesh.vertices.foreach_set("co", coords)
    mesh.update()


def _apply_materials(obj, materials):
    # new_from_object retains UVs, polygon material indices and data slots.
    # Copy effective OBJECT-linked overrides to the independent output as well.
    for i, material in enumerate(materials):
        if i >= len(obj.material_slots):
            obj.data.materials.append(material)
        elif obj.material_slots[i].material != material:
            slot = obj.material_slots[i]
            slot.link = 'OBJECT'
            slot.material = material


def _curves(action):
    # 4.2/4.3 legacy and later slotted Actions. This Action is unique to our
    # output and only contains visibility tracks.
    used = False
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                for curve in bag.fcurves:
                    used = True
                    yield curve
    if not used:
        yield from getattr(action, "fcurves", ())


def _visibility(obj, first, last):
    # A hidden first/last key also controls F-curve extrapolation outside
    # the range. Boolean properties themselves are discrete on every version.
    keys = ((first - 1, True), (first, False), (last + 1, True))
    for frame, hidden in keys:
        for prop in ('hide_viewport', 'hide_render'):
            setattr(obj, prop, hidden)
            if not obj.keyframe_insert(data_path=prop, frame=frame, group="Smear Window"):
                raise SmearError("Blender could not key the smear's visibility.")
    action = obj.animation_data.action
    action.name = obj.name + " • Visibility"
    action[_KIND] = _ACTION
    for curve in _curves(action):
        curve.extrapolation = 'CONSTANT'
        for key in curve.keyframe_points:
            key.interpolation = 'CONSTANT'
        curve.update()


def _discard_object(obj, *, force=False):
    # Drop only the object we own; preserve linked mesh/action users.
    if not force and (len(obj.users_collection) or obj.users):
        return
    mesh = obj.data
    action = obj.animation_data.action if obj.animation_data else None
    bpy.data.objects.remove(obj, do_unlink=force)
    if mesh and mesh.users == 0 and mesh.get(_KIND) == _MESH:
        bpy.data.meshes.remove(mesh)
    if action and action.users == 0 and action.get(_KIND) == _ACTION:
        bpy.data.actions.remove(action)


def _unlink_output(col, obj):
    col.objects.unlink(obj)
    _discard_object(obj)


def _validated_range(settings):
    a, b, first = settings.start_frame, settings.end_frame, settings.smear_frame
    if a >= b:
        raise SmearError("Pose A must be earlier than Pose B.")
    if not a <= first <= b:
        raise SmearError("Choose a Smear Frame between Pose A and Pose B, inclusive.")
    last = first + settings.duration - 1
    if last > _FMAX:
        raise SmearError("The end of the smear is outside Blender's frame range.")
    return a, b, first, last


def _generate(context, source, settings):
    scene = context.scene
    a, b, first, last = _validated_range(settings)
    saved_frame, saved_subframe = scene.frame_current, scene.frame_subframe
    obj = mesh = col = None
    new_col = False
    committed = False
    try:
        a_points, signature = _sample(context, source, a)
        b_points, sig_b = _sample(context, source, b)
        if sig_b != signature:
            raise SmearError("The evaluated mesh topology changes between poses. Use stable vertex/edge/face order.")
        if not has_motion(a_points, b_points):
            raise SmearError("No motion between Pose A and Pose B. Pick two different poses.")
        mesh, matrix, mats, color = _anchor(context, source, first)
        mesh[_KIND] = _MESH
        if _topology(mesh) != signature:
            raise SmearError("The mesh topology at the Smear Frame does not match the two poses.")
        anchor = _world_vertices(mesh, matrix)
        graphic = settings.profile == 'TAPERED'
        if graphic and not settings.replace_existing:
            # The anchor frame is active here, so visibility F-curves reflect
            # the frame being generated (not an unrelated prior playhead).
            # A full legacy duplicate would put a second face straight back
            # into the shot even though the new shell is correctly pinned.
            for _collection, old in _matching(scene, source, first):
                if (old.get('smear_lab_profile', 'CLASSIC') == 'CLASSIC'
                        and (not old.hide_render or not old.hide_viewport)):
                    raise SmearError("A full-mesh smear already plays here. Enable Replace same frame or remove the old result first.")
        pinned, detail_count = _feature_weights(mesh, source, anchor, settings) if graphic else (None, 0)
        points = smear_vertices(a_points, b_points, settings.strength, anchor_points=anchor,
                                profile=settings.profile, pin_weights=pinned)
        basis, inv = _transform_for_output(matrix)
        _set_world_vertices(mesh, points, inv)
        removed = _prune_static_surfaces(mesh, anchor, points) if graphic else 0
        name = f"Smear • {source.name[:34]} • F{first}"
        mesh.name = name + " Mesh"
        obj = bpy.data.objects.new(name, mesh)
        obj.matrix_world = basis
        obj.color = color
        obj[_KIND], obj[_OBJ], obj[_SRC] = _OUTPUT, True, source
        obj[_FIRST] = first
        obj['smear_lab_pose_a'], obj['smear_lab_pose_b'] = a, b
        obj['smear_lab_duration'] = settings.duration
        obj['smear_lab_strength'] = settings.strength
        obj['smear_lab_profile'] = settings.profile
        obj['smear_lab_pin_group'] = settings.pin_group if graphic else ""
        obj['smear_lab_protect_details'] = graphic and settings.protect_details
        obj['smear_lab_auto_pinned_vertices'] = detail_count
        obj['smear_lab_omitted_faces'] = removed
        _apply_materials(obj, mats)
        _visibility(obj, first, last)
        # The previous snapshot remains until every fallible creation step
        # succeeds. Exclude outputs in other scenes and untagged manual work.
        previous = list(_matching(scene, source, first)) if settings.replace_existing else []
        col, new_col = _own_collection(scene)
        col.objects.link(obj)
        for old_col, old in previous:
            _unlink_output(old_col, old)
        committed = True
    finally:
        if not committed:
            if obj is not None:
                _discard_object(obj, force=True)
            elif mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            if new_col and col is not None and not len(col.objects) and not len(col.children):
                bpy.data.collections.remove(col)
        # Re-evaluate newly installed visibility at the exact original time.
        # Selection/active object are not changed anywhere in generation.
        scene.frame_set(saved_frame, subframe=saved_subframe)
    return obj


class SMEARLAB_PG_settings(PropertyGroup):
    start_frame: IntProperty(name="Pose A", description="Earlier frame to sample", default=1, min=_FMIN, max=_FMAX)
    end_frame: IntProperty(name="Pose B", description="Later frame to sample", default=9, min=_FMIN, max=_FMAX)
    smear_frame: IntProperty(name="Smear Frame", description="Anchor the stretched pose here, between A and B", default=5, min=_FMIN, max=_FMAX)
    duration: IntProperty(name="Duration", description="Frames to display the same static smear snapshot", default=1, min=1, max=1024, soft_max=12)
    strength: FloatProperty(name="Strength", description="Fraction of trailing stretch; Graphic Trail skips an empty result at zero", default=1.0, min=0.0, max=2.0, precision=2)
    profile: EnumProperty(
        name="Profile",
        description="Graphic Trail protects leading detail; Classic Snapshot reproduces the original full-mesh stretch",
        items=(('TAPERED', "Graphic Trail", "Preserve the lead pose, taper the trailing silhouette and omit unchanged faces"),
               ('CLASSIC', "Classic Snapshot", "Original full-mesh stretch; may overlap the source")),
        default='TAPERED',
    )
    pin_group: StringProperty(
        name="Pin Group",
        description="Optional vertex group on this mesh: weight 1 protects a feature, 0 leaves it free; fully pinned faces stay on the source only",
        default="",
    )
    protect_details: BoolProperty(
        name="Protect Small Islands",
        description="Pin disconnected details under 22% of the largest island's size, such as separate eyes or buttons; turn off to smear tiny parts",
        default=True,
    )
    replace_existing: BoolProperty(name="Replace same frame", description="Replace prior generated smears for this source and frame, including mesh edits. Use Keep Selected Smear to protect a result", default=False)


class SMEARLAB_OT_set_frame(Operator):
    bl_idname = "smear_lab.set_frame"
    bl_label = "Use Current Frame"
    bl_description = "Set this field to the current timeline frame"
    bl_options = {'REGISTER', 'UNDO'}

    slot: EnumProperty(items=(
        ('START', "Pose A", ""), ('END', "Pose B", ""), ('SMEAR', "Smear Frame", ""),
    ))

    def execute(self, context):
        field = {'START': 'start_frame', 'END': 'end_frame', 'SMEAR': 'smear_frame'}[self.slot]
        setattr(context.scene.smear_lab, field, context.scene.frame_current)
        return {'FINISHED'}


class SMEARLAB_OT_generate(Operator):
    bl_idname = "smear_lab.generate"
    bl_label = "Generate Smear"
    bl_description = "Bake an editable motion smear without changing the source or its animation"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            source = _active_source(context)
            result = _generate(context, source, context.scene.smear_lab)
        except (ValueError, RuntimeError, OverflowError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Created {result.name}. Preview Frame to see it.")
        return {'FINISHED'}


class SMEARLAB_OT_preview(Operator):
    bl_idname = "smear_lab.preview"
    bl_label = "Preview Frame"
    bl_description = "Jump to the first smear frame without changing the animation or selection"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        context.scene.frame_set(context.scene.smear_lab.smear_frame)
        return {'FINISHED'}


class SMEARLAB_OT_select_result(Operator):
    bl_idname = "smear_lab.select_result"
    bl_label = "Select Smear"
    bl_description = "Jump to the smear and select it for editing or keeping"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        active = context.view_layer.objects.active
        frame = context.scene.smear_lab.smear_frame
        if not active:
            self.report({'WARNING'}, "Select the source mesh first.")
            return {'CANCELLED'}
        if _managed(active):
            obj = active
            frame = obj.get(_FIRST, frame)
        else:
            found = list(_matching(context.scene, active, frame))
            if not found:
                self.report({'WARNING'}, "No generated smear for this source at this frame.")
                return {'CANCELLED'}
            obj = found[-1][1]
        context.scene.frame_set(frame)
        if context.view_layer.objects.get(obj.name) != obj or not obj.visible_get(view_layer=context.view_layer):
            self.report({'WARNING'}, "The smear's collection is hidden in this view layer.")
            return {'CANCELLED'}
        for selected in list(context.selected_objects):
            selected.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class SMEARLAB_OT_keep(Operator):
    bl_idname = "smear_lab.keep"
    bl_label = "Keep Selected Smear"
    bl_description = "Keep this editable result and its timing; exclude it from Replace and Clear Generated"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        return context.mode == 'OBJECT' and obj is not None and obj.select_get() and _managed(obj)

    def execute(self, context):
        obj = context.view_layer.objects.active
        if not any(obj.name in col.objects and not _shared_collection(col, context.scene)
                   for col in _output_collections(context.scene)) or len(obj.users_scene) > 1:
            self.report({'WARNING'}, "This smear is shared outside this scene; make a local copy first.")
            return {'CANCELLED'}
        obj[_OBJ] = False
        obj[_KIND] = "kept_motion_smear_v1"
        if _SRC in obj:
            del obj[_SRC]
        self.report({'INFO'}, "Kept this smear. Replace and Clear Generated will leave it alone.")
        return {'FINISHED'}


class SMEARLAB_OT_clear(Operator):
    bl_idname = "smear_lab.clear"
    bl_label = "Clear Generated"
    bl_description = "Remove only unkept Smear Lab results in this scene's own output collections"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        cleared, shared = 0, 0
        for col in _output_collections(context.scene):
            generated = [o for o in col.objects if _managed(o)]
            if _shared_collection(col, context.scene):
                shared += len(generated)
                continue
            for obj in generated:
                _unlink_output(col, obj)
                cleared += 1
        msg = f"Cleared {cleared} generated smear(s)."
        if shared:
            msg += f" Skipped {shared} in shared collections."
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class SMEARLAB_PT_panel(Panel):
    bl_label = "Smear Lab"
    bl_idname = "SMEARLAB_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Smear Lab"

    def draw(self, context):
        ui = self.layout
        settings = context.scene.smear_lab
        try:
            source = _active_source(context)
            reason = None
        except SmearError as exc:
            source, reason = None, str(exc)
        if source:
            ui.label(text=source.name, icon='MESH_DATA')
        elif context.view_layer.objects.active and _managed(context.view_layer.objects.active):
            ui.label(text="Generated smear selected", icon='MESH_DATA')
        else:
            ui.label(text="Select one mesh in Object Mode", icon='INFO')
        poses = ui.box()
        poses.label(text="Sample poses", icon='KEY_HLT')
        for prop, slot in (("start_frame", 'START'), ("end_frame", 'END')):
            row = poses.row(align=True)
            row.prop(settings, prop)
            row.operator("smear_lab.set_frame", text="", icon='TIME').slot = slot
        result = ui.box()
        result.label(text="Smear timing", icon='TIME')
        row = result.row(align=True)
        row.prop(settings, "smear_frame")
        row.operator("smear_lab.set_frame", text="", icon='TIME').slot = 'SMEAR'
        result.prop(settings, "duration")
        shape = ui.box()
        shape.label(text="Trail shape", icon='MOD_SIMPLEDEFORM')
        shape.prop(settings, "profile")
        shape.prop(settings, "strength", slider=True)
        if settings.profile == 'TAPERED':
            shape.prop(settings, "protect_details")
            if source is not None:
                shape.prop_search(settings, "pin_group", source, "vertex_groups", text="Pin Group")
            else:
                field = shape.row()
                field.enabled = False
                field.prop(settings, "pin_group")
        result.prop(settings, "replace_existing")
        if source and not settings.replace_existing and any(_matching(context.scene, source, settings.smear_frame)):
            result.label(text="A smear already uses this frame", icon='INFO')
        timing_error = None
        try:
            _validated_range(settings)
        except SmearError as exc:
            timing_error = str(exc)
        if timing_error:
            ui.label(text="Check Pose A, Pose B and Smear Frame", icon='ERROR')
        row = ui.row()
        row.enabled = reason is None and timing_error is None
        row.scale_y = 1.35
        row.operator("smear_lab.generate", icon='MOD_SIMPLEDEFORM')
        row = ui.row(align=True)
        row.operator("smear_lab.preview", icon='PLAY')
        row.operator("smear_lab.select_result", icon='RESTRICT_SELECT_OFF')
        ui.operator("smear_lab.keep", icon='CHECKMARK')
        ui.separator()
        ui.operator("smear_lab.clear", icon='TRASH')


_CLASSES = (
    SMEARLAB_PG_settings, SMEARLAB_OT_set_frame, SMEARLAB_OT_generate,
    SMEARLAB_OT_preview, SMEARLAB_OT_select_result, SMEARLAB_OT_keep,
    SMEARLAB_OT_clear, SMEARLAB_PT_panel,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.smear_lab = PointerProperty(type=SMEARLAB_PG_settings)


def unregister():
    del bpy.types.Scene.smear_lab
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)

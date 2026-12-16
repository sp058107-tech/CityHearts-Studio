"""Experimental Blender utilities; not a complete reconstruction engine."""
import bpy
from mathutils import Vector

def bounds(obj):
    pts=[obj.matrix_world @ v.co for v in obj.data.vertices]
    if not pts: raise ValueError("Empty mesh")
    return tuple(Vector(tuple(fn(p[i] for p in pts) for i in range(3))) for fn in (min,max))

def align_head(head, body, neck_anchor, head_anchor):
    """Translate using explicitly supplied world-space anatomical anchors."""
    if head == body or head.type != 'MESH' or body.type != 'MESH':
        raise ValueError("Expected separate meshes")
    matrix=head.matrix_world.copy()
    matrix.translation += Vector(neck_anchor)-Vector(head_anchor)
    head.matrix_world=matrix
    return head

def skin_material(name, color, roughness=.48):
    mat=bpy.data.materials.new(name)
    mat.use_nodes=True
    node=mat.node_tree.nodes.get('Principled BSDF')
    node.inputs['Base Color'].default_value=(*color,1)
    node.inputs['Roughness'].default_value=roughness
    node.inputs['Subsurface Weight'].default_value=.08
    return mat

def cloth_fit(garment, body, offset=.005):
    """Optional non-destructive surface fitting; unsuitable for loose garments."""
    if garment == body: raise ValueError("Separate garment required")
    mod=garment.modifiers.new('CH Cloth fit','SHRINKWRAP')
    mod.target=body
    mod.wrap_method='NEAREST_SURFACEPOINT'
    mod.offset=offset
    return mod

def create_rig(anchors):
    """Build unweighted skeleton from explicit world-space joint coordinates."""
    chains=[('pelvis','neck'),('neck','head')]
    for side in ('L','R'):
        chains.extend([(f'shoulder_{side}',f'elbow_{side}'),(f'elbow_{side}',f'wrist_{side}'),(f'hip_{side}',f'knee_{side}'),(f'knee_{side}',f'ankle_{side}')])
    if bpy.context.mode!='OBJECT': raise RuntimeError("Object mode required")
    data=bpy.data.armatures.new('CH Skeleton')
    obj=bpy.data.objects.new('CH Skeleton',data)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active=obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    ends={}
    try:
        for a,b in chains:
            if a not in anchors or b not in anchors: continue
            start,end=Vector(anchors[a]),Vector(anchors[b])
            if (end-start).length<1e-6: continue
            bone=data.edit_bones.new(a+'_'+b)
            bone.head=start
            bone.tail=end
            if a in ends:
                bone.parent=ends[a]
                bone.use_connect=True
            ends[b]=bone
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    return obj

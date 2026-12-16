"""CH-Body prototype: Blender mesh inspection, not a learned reconstruction model.
Run within Blender Python. Does not modify source meshes.
"""
from mathutils import Vector
import bmesh

def inspect_body(obj):
    if obj.type != 'MESH':
        raise ValueError('Expected mesh')
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    if not points:
        raise ValueError('Empty mesh')
    lo = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    height = hi.z-lo.z
    if height <= 1e-8:
        raise ValueError('Invalid vertical extent')
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        return dict(vertices=len(bm.verts), faces=len(bm.faces),
                    boundary_edges=sum(e.is_boundary for e in bm.edges),
                    nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
                    degenerate_faces=sum(f.calc_area()<1e-12 for f in bm.faces),
                    height=height, width=hi.x-lo.x, depth=hi.y-lo.y)
    finally:
        bm.free()

def normalized_landmarks(obj):
    """Estimated rig anchors for upright, Z-up, full-body meshes.
    These are initial guesses, not detected anatomical landmarks.
    """
    pts=[obj.matrix_world @ v.co for v in obj.data.vertices]
    if not pts:
        raise ValueError('Empty mesh')
    lo=Vector(tuple(min(p[i] for p in pts) for i in range(3)))
    hi=Vector(tuple(max(p[i] for p in pts) for i in range(3)))
    h=hi.z-lo.z
    if h<=1e-8:
        raise ValueError('Invalid height')
    center=(lo+hi)/2
    anchors={}
    for name,x,z in [('pelvis',0,.53),('neck',0,.83),('head',0,.93),('shoulder_L',.11,.81),('shoulder_R',-.11,.81),('hip_L',.055,.52),('hip_R',-.055,.52),('knee_L',.055,.28),('knee_R',-.055,.28),('ankle_L',.055,.045),('ankle_R',-.055,.045)]:
        anchors[name]=(center.x+x*h,center.y,lo.z+z*h)
    return anchors

"""Headless tests for the built-in character rig, continuous loops and actual Blender deformation."""
import ast
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "studio" / "studio.py"
if not SOURCE.exists():
    SOURCE = Path(__file__).with_name("studio.py")

def runtime_source():
    tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
    return next(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)
                and n.value.startswith("import bpy") and "CH Skeletal Deformation" in n.value)

# An original synthetic cube, not a human photograph or third-party model.
HEAD_OBJ="""o TestHead
v -0.08 -0.13 -0.10
v 0.08 -0.13 -0.10
v 0.08 0.13 -0.10
v -0.08 0.13 -0.10
v -0.08 -0.13 0.10
v 0.08 -0.13 0.10
v 0.08 0.13 0.10
v -0.08 0.13 0.10
f 1 2 3 4
f 5 8 7 6
f 1 5 6 2
f 2 6 7 3
f 3 7 8 4
f 4 8 5 1
"""
VERIFY=r"""
rig=bpy.data.objects['CH-Rig']; scene=bpy.context.scene
assert rig['ch_body_type']=='builtin'
assert len(rig.data.bones)==19
parts=[o for o in bpy.context.scene.objects if o.type=='MESH' and o.get('ch_part')]
assert len(parts)>=10
for ob in parts:
 assert ob.parent==rig and any(m.type=='ARMATURE' and m.object==rig for m in ob.modifiers),ob.name
 for v in ob.data.vertices:
  assert abs(sum(g.weight for g in v.groups)-1)<1e-5,(ob.name,v.index)
attached=[o for o in bpy.context.scene.objects if o.parent==rig and o.parent_type=='BONE' and o.parent_bone=='head']
assert any(o.name.startswith('Hair_') for o in attached) and any(not o.name.startswith('Hair_') for o in attached)
assert rig.animation_data.action
assert rig.hide_get()==(not params.get('show_rig',False))
assert rig['ch_ground_corrected']
pants=next(o for o in parts if o['ch_part']=='pants')
assert len(pants.data.vertices)>512
# Topological connectivity of the merged garment (both legs and pelvis).
import bmesh
bm=bmesh.new(); bm.from_mesh(pants.data)
seen=set(); stack=[next(iter(bm.verts))]
while stack:
 v=stack.pop()
 if v in seen: continue
 seen.add(v); stack.extend(e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in seen)
assert len(seen)==len(bm.verts),(len(seen),len(bm.verts))
bm.free()
# Slider changes the original rest skeleton, not the pose alone.
ratio=rig.data.bones['pelvis'].head_local.z/float(params['height_cm'])*100
assert abs(ratio-params.get('leg_ratio',.47))<.025,ratio
assert tuple(round(c,3) for c in bpy.data.materials['Body skin estimate'].diffuse_color[:3])==(0.8,0.6,0.4)
for frame in range(1,scene.frame_end+2):
 scene.frame_set(frame); bpy.context.view_layer.update()
 d=bpy.context.evaluated_depsgraph_get()
 floor=min((e.matrix_world @ v.co).z for o in parts if o['ch_part'].startswith('foot.') for e in (o.evaluated_get(d),) for v in e.data.vertices)
 assert abs(floor)<.001,(frame,floor)
scene.frame_set(1); bpy.context.view_layer.update()
first={b.name:b.matrix.copy() for b in rig.pose.bones}
leg=pants
idx=min(leg.data.vertices,key=lambda v:(leg.matrix_world @ v.co).z).index
d=bpy.context.evaluated_depsgraph_get(); first_vertex=(leg.matrix_world @ leg.evaluated_get(d).data.vertices[idx].co).copy()
scene.frame_set(scene.frame_end//4+1); bpy.context.view_layer.update()
second={b.name:b.matrix.copy() for b in rig.pose.bones}
assert any(max(abs(first[k][i][j]-m[i][j]) for i in range(4) for j in range(4))>.001 for k,m in second.items())
if params['motion_preview']=='walk':
 d=bpy.context.evaluated_depsgraph_get()
 v=leg.matrix_world @ leg.evaluated_get(d).data.vertices[idx].co
 assert (v-first_vertex).length>.001
scene.frame_set(scene.frame_end+1); bpy.context.view_layer.update()
assert all(max(abs(first[b.name][i][j]-b.matrix[i][j]) for i in range(4) for j in range(4))<1e-5 for b in rig.pose.bones)
print('CH_RIG_PASS',params['motion_preview'],len(parts),len(rig.data.bones),scene.frame_end)
"""

class MotionTests(unittest.TestCase):
    def setUp(self):
        self.src=runtime_source()
        tree=ast.parse(self.src)
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="motion_keyframes")
        ctx={}
        exec(compile(ast.Module(body=[node],type_ignores=[]),"<motion>","exec"),ctx)
        self.keyframes=ctx["motion_keyframes"]
    def test_periodic_walk_and_idle(self):
        for mode in ("walk","sway"):
            n,frames=self.keyframes(mode,{},1.65)
            self.assertEqual(len(frames),n+1)
            self.assertEqual(frames[0][1:],frames[-1][1:])
            self.assertEqual([f[0] for f in frames],list(range(1,n+2)))
            for prev,nxt in zip(frames,frames[1:]):
                self.assertLess(max(abs(prev[2][bone][axis]-nxt[2][bone][axis])
                    for bone in prev[2] for axis in range(3)),.20)
    def test_controls_and_clamp(self):
        n,frames=self.keyframes("walk",{"cycle":999,"stride":999,"arms":float("nan")},1.65)
        self.assertEqual(n,42)
        self.assertAlmostEqual(frames[0][2]["thigh.L"][0],.4)
        self.assertAlmostEqual(frames[0][2]["thigh.R"][0],-.4)
        self.assertTrue(all(math.isfinite(x) for _,offset,rots in frames
                            for x in (*offset,*(v for rot in rots.values() for v in rot))))
        _,slow=self.keyframes("walk",{"stride":.18,"arms":.08},1.65)
        _,wide=self.keyframes("walk",{"stride":.38,"arms":.30},1.65)
        self.assertGreater(abs(wide[0][2]["thigh.L"][0]),abs(slow[0][2]["thigh.L"][0]))
        self.assertGreater(abs(wide[0][2]["upper_arm.L"][0]),abs(slow[0][2]["upper_arm.L"][0]))
    def run_blender(self,mode,ratio=.47,show_rig=False):
        exe=shutil.which("blender")
        if not exe: self.skipTest("Blender executable unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"test_head.obj").write_text(HEAD_OBJ,encoding="utf-8")
            (p/"runtime.py").write_text(self.src+"\n"+VERIFY,encoding="utf-8")
            params={"height_cm":165,"rig_preview":True,"motion_preview":mode,
                    "leg_ratio":ratio,"show_rig":show_rig,"skin_color":"#cc9966","motion_settings":{"cycle":32,"stride":.30,"arms":.22,"sway":.06}}
            result=subprocess.run([exe,"-b","--factory-startup","--python-exit-code","1","--python",str(p/"runtime.py"),
                    "--",str(p/"test_head.obj"),"--full-body","--hair=short","--params="+json.dumps(params)],
                    capture_output=True,text=True,timeout=120)
            self.assertEqual(result.returncode,0,result.stdout+"\n"+result.stderr)
            self.assertIn("CH_RIG_PASS "+mode+" 19 19",result.stdout)
    def test_blender_builtin_walk(self): self.run_blender("walk")
    def test_blender_builtin_idle(self): self.run_blender("sway",.55,True)

if __name__=="__main__": unittest.main()

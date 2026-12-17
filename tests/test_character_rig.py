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
def open_head_obj():
    # Synthetic, originally generated open-bottom cylinder; never includes the user's model.
    n=24; out=["o OpenHead"]
    for y,rx,rz in [(-.13,.10,.075),(-.08,.08,.065),(.13,.09,.07)]:
        for i in range(n):
            phi=2*math.pi*i/n
            out.append(f"v {rx*math.cos(phi)} {y} {rz*math.sin(phi)}")
    for j in range(2):
        for i in range(n):
            a=j*n+i+1; b=j*n+(i+1)%n+1
            out.append(f"f {a} {a+n} {b+n} {b}")
    out.append("f "+" ".join(str(i) for i in range(2*n+1,3*n+1)))
    return "\n".join(out)+"\n"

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
assert rig['ch_contact_ik']
assert rig['ch_contact_error_m']<.001,rig['ch_contact_error_m']
assert bool(any(o.get('ch_neck_opening_fit') for o in parts))==params.get('expect_opening',False)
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
mode=params['motion_preview']; cycle=scene.frame_end-1 if mode=='forward' else scene.frame_end
previous={}
for frame in range(1,cycle+2):
 scene.frame_set(frame); bpy.context.view_layer.update()
 d=bpy.context.evaluated_depsgraph_get()
 floor=min((e.matrix_world @ v.co).z for o in parts if o['ch_part'].startswith('foot.') for e in (o.evaluated_get(d),) for v in e.data.vertices)
 assert abs(floor)<.001,(frame,floor)
 # Planted foot is fixed in world XY in forward gait (and during turn/idle stance).
 for side in ('L','R'):
  p=rig.matrix_world @ rig.pose.bones['foot.'+side].head
  _,lift,_,stance,_=foot_contact(mode,params['motion_settings'],hi.z-lo.z,cycle,frame-1,side)
  if stance:
   if side in previous and mode in ('forward','turn','sway'):
    assert (p-previous[side]).length<.002,(mode,frame,side,p,previous[side])
   previous[side]=p.copy()
  else: previous.pop(side,None)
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
scene.frame_set(cycle+1); bpy.context.view_layer.update()
assert all(max(abs(first[b.name][i][j]-b.matrix[i][j]) for i in range(4) for j in range(4))<1e-5 for b in rig.pose.bones)
if mode=='forward':
 assert abs(rig.location.y)>0.1
 assert abs(rig.location.y+rig['ch_walk_speed_mps']*cycle/scene.render.fps)<1e-5
print('CH_RIG_PASS',params['motion_preview'],len(parts),len(rig.data.bones),cycle,rig['ch_contact_error_m'])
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
    def run_blender(self,mode,ratio=.47,show_rig=False,open_head=False,fit_neck=True):
        exe=shutil.which("blender")
        if not exe: self.skipTest("Blender executable unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"test_head.obj").write_text(open_head_obj() if open_head else HEAD_OBJ,encoding="utf-8")
            (p/"runtime.py").write_text(self.src+"\n"+VERIFY,encoding="utf-8")
            params={"height_cm":165,"rig_preview":True,"motion_preview":mode,
                    "leg_ratio":ratio,"show_rig":show_rig,"fit_neck_opening":fit_neck,"expect_opening":open_head and fit_neck,"skin_color":"#cc9966","motion_settings":{"cycle":32,"stride":.30,"arms":.22,"sway":.06}}
            result=subprocess.run([exe,"-b","--factory-startup","--python-exit-code","1","--python",str(p/"runtime.py"),
                    "--",str(p/"test_head.obj"),"--full-body","--hair=short","--params="+json.dumps(params)],
                    capture_output=True,text=True,timeout=120)
            self.assertEqual(result.returncode,0,result.stdout+"\n"+result.stderr)
            self.assertIn("CH_RIG_PASS "+mode+" 19 19",result.stdout)
    def test_blender_builtin_walk(self): self.run_blender("walk")
    def test_blender_builtin_idle(self): self.run_blender("sway",.55,True)
    def test_blender_forward(self): self.run_blender("forward")
    def test_blender_turn(self): self.run_blender("turn")
    def test_open_neck_collar(self): self.run_blender("sway",open_head=True)
    def test_open_neck_collar_optout(self): self.run_blender("sway",open_head=True,fit_neck=False)
    def test_offline_design_reference(self):
        tree=ast.parse(SOURCE.read_text(encoding="utf-8"))
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="design_reference_records")
        ctx={}; exec(compile(ast.Module(body=[node],type_ignores=[]),"<design>","exec"),ctx)
        lookup=ctx["design_reference_records"]
        all_records=lookup()
        self.assertGreaterEqual(len(set(r['title'] for r in all_records)),9)
        self.assertTrue(all(r['source_url'].startswith("https://store.steampowered.com/app/") and r['design'] for r in all_records))
        self.assertTrue(all(r['topic']=='動畫與動作' for r in lookup('動畫與動作')))
        self.assertEqual(lookup('不存在'),[])
        # Records are independent objects, not shared mutable cached state.
        all_records[0]['design']='changed'
        self.assertNotEqual(lookup()[0]['design'],'changed')
    def test_contact_plan(self):
        tree=ast.parse(self.src)
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="foot_contact")
        ctx={}; exec(compile(ast.Module(body=[node],type_ignores=[]),"<foot>","exec"),ctx)
        f=ctx["foot_contact"]
        for mode in ("walk","turn","sway"):
            for side in ("L","R"):
                self.assertEqual(f(mode,{},1.65,80,0,side),f(mode,{},1.65,80,80,side))
                samples=[f(mode,{},1.65,80,i,side) for i in range(81)]
                self.assertTrue(all(a[1]>=0 for a in samples))
                self.assertLess(max(abs(a[0]-b[0]) for a,b in zip(samples,samples[1:])),.04)


if __name__=="__main__": unittest.main()

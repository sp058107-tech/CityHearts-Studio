"""Verify pinned CC0 cache, the real shared topology, official skinning and preview."""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'studio.py'
TREE=ast.parse(SOURCE.read_text(encoding='utf-8'))
CONSTANTS={n.targets[0].id:n for n in TREE.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)}
FUNCTIONS={n.name:n for n in TREE.body if isinstance(n,ast.FunctionDef)}

def state():
    ns={'Path':Path}
    nodes=[CONSTANTS[n] for n in ('CH_HUMAN_COMMIT','CH_HUMAN_RAW','CH_HUMAN_SOURCES','CH_HUMAN_RUNTIME')]+[FUNCTIONS[n] for n in ('human_blob_sha','prepare_human_assets')]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SOURCE),'exec'),ns)
    return ns

def fixture_cache(ns):
    payloads={name:('fixture:'+name).encode() for name in ns['CH_HUMAN_SOURCES']}
    ns['CH_HUMAN_SOURCES']={name:(rel,ns['human_blob_sha'](payloads[name])) for name,(rel,_) in ns['CH_HUMAN_SOURCES'].items()}
    by_url={ns['CH_HUMAN_RAW']+rel:payloads[name] for name,(rel,_) in ns['CH_HUMAN_SOURCES'].items()}
    return payloads,by_url

class FaceCanvasTests(unittest.TestCase):
    def test_uv_pixels_and_depth_not_flat_triangle_colors(self):
        import numpy as np
        from PIL import Image
        ns={'np':np,'Image':Image,'Path':Path}
        exec(compile(ast.Module(body=[FUNCTIONS[n] for n in ('render_face_preview','load_preview_atlas')],type_ignores=[]),str(SOURCE),'exec'),ns)
        v=np.array([[-.45,-.45,.3],[.45,-.45,.3],[0,.45,.3],[-.45,-.45,-.3],[.45,-.45,-.3],[0,.45,-.3]])
        f=np.array([[0,1,2],[3,4,5]])
        uv=np.array([[0,0],[1,0],[.5,1],[0,0],[1,0],[.5,1]])
        pix=np.zeros((64,64,3),dtype=np.uint8); pix[:,:,0]=np.arange(64)*4; pix[:,:,1]=np.arange(64)[:,None]*4; pix[:,:,2]=50
        im=np.array(ns['render_face_preview'](v,f,100,100,1,np.array([[255,255,255],[0,0,0]]),(uv,pix,np.array([True,False]))))
        # Visible near triangle has many interpolated colours, far triangle cannot cover it.
        self.assertGreater(len(np.unique(im[55,30:70],axis=0)),30)
        self.assertGreater(im[55,65,0],im[55,35,0])
        self.assertGreater(im[65,50,1],im[30,50,1])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'face.obj'
            Image.fromarray(pix).save(path.parent/'skin.png')
            path.write_text(''.join(f'vt {a} {b}\n' for a,b in uv)+'vt 0.003 0.997\nf 1/1 2/2 3/3\nf 4/7 5/7 6/7\n')
            atlas=ns['load_preview_atlas'](path,v,f)
            self.assertIsNotNone(atlas); self.assertEqual(atlas[2].tolist(),[True,False])
            self.assertIsNone(ns['load_preview_atlas'](path,v,f[::-1]))
class HumanAssetTests(unittest.TestCase):
    def test_cache_download_once_and_shape_specific(self):
        ns=state(); data,by_url=fixture_cache(ns); calls=[]
        def fetch(url):calls.append(url);return by_url[url]
        with tempfile.TemporaryDirectory() as tmp:
            ns['prepare_human_assets'](tmp,'female',fetch=fetch)
            self.assertEqual(len(calls),6)
            self.assertFalse(any('-male-' in x for x in calls))
            ns['prepare_human_assets'](tmp,'female',fetch=fetch)
            self.assertEqual(len(calls),6)
            ns['prepare_human_assets'](tmp,'male',fetch=fetch)
            self.assertEqual(len(calls),9)
            self.assertTrue((Path(tmp)/'SOURCE.txt').is_file())
            # Corrupt a cached file: verify and repair only this asset.
            (Path(tmp)/'base.obj').write_bytes(b'bad')
            ns['prepare_human_assets'](tmp,'male',fetch=fetch)
            self.assertEqual(len(calls),10)
            self.assertEqual((Path(tmp)/'base.obj').read_bytes(),data['base.obj'])
    def test_reject_wrong_hash_and_invalid_profile(self):
        ns=state();fixture_cache(ns)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'驗證失敗'):
                ns['prepare_human_assets'](tmp,'female',fetch=lambda url:b'bad')
            self.assertFalse((Path(tmp)/'base.obj').exists())
            with self.assertRaises(ValueError):
                ns['prepare_human_assets'](tmp,'invalid',fetch=lambda url:b'bad')
    def test_runtime_source_compiles(self):
        compile(state()['CH_HUMAN_RUNTIME'],'ch_human_runtime.py','exec')

VERIFY=r"""
import bmesh
body=bpy.data.objects['CH-Human Body']; outfit=bpy.data.objects['CH Training Outfit']; rig=bpy.data.objects['CH-Human Rig']
assert len(body.data.vertices)==13380 and len(body.data.polygons)==13378
assert all(len(p.vertices)==4 for p in body.data.polygons)
assert len(rig.data.bones)==163 and rig['ch_official_weights']
assert all(name in rig.data.bones for name in ('head','neck01','wrist.L','finger1-1.L','finger5-3.R'))
bm=bmesh.new(); bm.from_mesh(body.data)
assert all(len(e.link_faces)==2 for e in bm.edges)
seen=set(); pending=[next(iter(bm.verts))]
while pending:
 v=pending.pop()
 if v in seen: continue
 seen.add(v); pending.extend(e.other_vert(v) for e in v.link_edges)
assert len(seen)==13380;bm.free()
assert outfit['ch_independent_clothing'] and body['ch_continuous_body']
assert body.data!=outfit.data and len(body.data.uv_layers)==1
for o in [body,outfit,*[x[0] for x in eyeobjects]]:
 assert o.parent==rig and any(m.type=='ARMATURE' and m.object==rig for m in o.modifiers)
 assert all(abs(sum(g.weight for g in v.groups)-1)<1e-5 for v in o.data.vertices)
assert abs(max(v.co.z for v in body.data.vertices)-min(v.co.z for v in body.data.vertices)-height)<.0001
assert len(bpy.context.scene.objects)==5
from mathutils.bvhtree import BVHTree
def mesh_bvh(ob):
 dg=bpy.context.evaluated_depsgraph_get()
 return BVHTree.FromObject(ob.evaluated_get(dg),dg)
def evaluated():
 dg=bpy.context.evaluated_depsgraph_get()
 return [v.co.copy() for v in body.evaluated_get(dg).data.vertices]
a=evaluated()
for frame in (1,13,25):
 scene.frame_set(frame);bpy.context.view_layer.update()
 assert all(math.isfinite(x) for v in evaluated() for x in v)
 assert not mesh_bvh(body).overlap(mesh_bvh(outfit)),('preview suit overlap',frame,gender)
b=evaluated()
scene.frame_set(13);b=evaluated()
assert max((x-y).length for x,y in zip(a,b))>.003
print('CH-HUMAN-QA-OK',gender)
"""

class HumanBlenderTests(unittest.TestCase):
    def test_verified_adult_templates_and_clothes(self):
        blender=shutil.which('blender')
        ns=state()
        assets=Path(os.environ.get('CH_HUMAN_SOURCE',ROOT/'mother_mesh_qa'/'source'))
        if not blender or not all((assets/name).is_file() for name in ns['CH_HUMAN_SOURCES']):
            self.skipTest('requires Blender and pinned CC0 asset cache (CH_HUMAN_SOURCE)')
        for name,(_,digest) in ns['CH_HUMAN_SOURCES'].items():
            self.assertEqual(ns['human_blob_sha']((assets/name).read_bytes()),digest)
        with tempfile.TemporaryDirectory() as tmp:
            script=Path(tmp)/'verify.py';script.write_text(ns['CH_HUMAN_RUNTIME']+'\n'+VERIFY)
            for gender,height in (('female',168),('male',178)):
                args={'preset':gender,'height_cm':height,'motion':'walk'}
                r=subprocess.run([blender,'-b','-t','2','--factory-startup','--python-exit-code','1','--python',str(script),'--',str(assets),json.dumps(args)],capture_output=True,text=True,timeout=100)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertIn('CH-HUMAN-QA-OK '+gender,r.stdout)

class DistinctCharacterTests(unittest.TestCase):
    def test_real_mesh_silhouette_front_side_and_shape(self):
        import numpy as np
        from PIL import Image, ImageDraw
        ns=state(); ns.update(np=np,Image=Image,ImageDraw=ImageDraw)
        assets=Path(os.environ.get('CH_HUMAN_SOURCE',ROOT/'mother_mesh_qa'/'source'))
        if not all((assets/name).is_file() for name in ns['CH_HUMAN_SOURCES']): self.skipTest('requires cached CC0 source')
        exec(compile(ast.Module(body=[FUNCTIONS[n] for n in ('read_human_silhouette','human_silhouette_image')],type_ignores=[]),str(SOURCE),'exec'),ns)
        geo=ns['read_human_silhouette'](assets,'female')
        self.assertEqual(geo[0].shape,(13380,3)); self.assertEqual(geo[1].shape,(13378,4))
        settings=[165,40,34,28,36,1,.47]
        def render(side=False):
            return np.array(ns['human_silhouette_image'](geo,settings,320,600,side))
        a=render(); b=render(True); settings[3]=43; c=render()
        self.assertGreater(np.count_nonzero(a!=b),3000)
        self.assertGreater(np.count_nonzero(a!=c),100)
    def test_long_fringe_sleeveless_mother_with_neutral_bottom(self):
        blender=shutil.which('blender'); ns=state()
        assets=Path(os.environ.get('CH_HUMAN_SOURCE',ROOT/'mother_mesh_qa'/'source'))
        if not blender or not all((assets/name).is_file() for name in ns['CH_HUMAN_SOURCES']): self.skipTest('requires Blender and source')
        with tempfile.TemporaryDirectory() as tmp:
            script=Path(tmp)/'test.py'; script.write_text(ns['CH_HUMAN_RUNTIME']+"""
assert hair_object['ch_hair_style']=='long' and hair_object['ch_hair_fringe']=='straight'
assert any(v.co.z<height*.78 and v.co.y<-height*.025 for v in hair_object.data.vertices)
assert outfit['ch_sleeve']=='sleeveless'
assert not any(abs(p.center.x)>height*.13 and p.center.z>height*.55 for p in outfit.data.polygons)
assert {p.material_index for p in outfit.data.polygons}=={0,1}
assert outfit['ch_interpolated_waist_seam']>0
assert all(abs(sum(g.weight for g in v.groups)-1)<1e-5 for v in outfit.data.vertices)
# Shared seam edges join both material sides instead of stepped face-centroid colors.
from collections import defaultdict
seams=defaultdict(set)
for poly in outfit.data.polygons:
 for edge in poly.edge_keys: seams[tuple(sorted(edge))].add(poly.material_index)
assert sum(len(m)==2 for m in seams.values())>20
assert max(abs(outfit.data.vertices[v].co.z-height*.575) for e,m in seams.items() if len(m)==2 for v in e)<.008
assert robe_object is None
assert len(body.data.vertices)==13380 and len(rig.data.bones)==163
print('DISTINCT-PERSON-OK')
""")
            args={'preset':'female','top_style':'sleeveless','hair_style':'long','hair_fringe':'straight','top_color':'#e5d3bd'}
            r=subprocess.run([blender,'-b','-t','2','--factory-startup','--python-exit-code','1','--python',str(script),'--',str(assets),json.dumps(args)],capture_output=True,text=True,timeout=100)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('DISTINCT-PERSON-OK',r.stdout)

class FaceTransferTests(unittest.TestCase):
    def test_frontal_fit_local_atlas_hair_and_neck_continuity(self):
        import numpy as np
        from PIL import Image
        blender=shutil.which('blender')
        ns=state()
        assets=Path(os.environ.get('CH_HUMAN_SOURCE',ROOT/'mother_mesh_qa'/'source'))
        if not blender or not all((assets/name).is_file() for name in ns['CH_HUMAN_SOURCES']):
            self.skipTest('requires Blender and pinned CC0 asset cache')
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp); face=tmp/'mesh.obj'
            # Synthetic, non-personal frontal surface with known scale/landmarks.
            x=np.linspace(-.10,.10,45); y=np.linspace(-.14,.13,55)
            with face.open('w') as out:
                for yy in y:
                    for xx in x:
                        zz=.045+.030*np.exp(-((xx/.025)**2+((yy+.012)/.038)**2))-.026*(xx/.10)**2
                        out.write(f'v {xx} {yy} {zz}\n')
                for i in range(len(y)-1):
                    for j in range(len(x)-1):
                        a=i*len(x)+j+1; b=a+1; c=a+len(x)
                        out.write(f'f {a} {b} {c+1} {c}\n')
            k=np.tile([0.,0.,.045],(68,1)); k[36:42]=[-.032,.030,.040]; k[42:48]=[.032,.030,.040]
            k[8]=[0,-.082,.045]; k[30]=[0,-.014,.073]
            for j in range(2,8):
                half=.071-.006*(j-2); yy=-.025-.007*(j-2)
                k[j]=[-half,yy,.045];k[16-j]=[half,yy,.045]
            np.save(tmp/'kpt68.npy',k); Image.new('RGB',(128,128),(185,142,117)).save(tmp/'skin.png')
            check="""
import bmesh
assert body['ch_face_fit_vertices']>100,body['ch_face_status']
assert body['ch_face_fit_max_m']<=height*.006
assert body['ch_face_texture']
assert abs(skin.diffuse_color[0]-((185/255+.055)/1.055)**2.4)<.003,skin.diffuse_color[:]
assert len(body.data.vertices)==13380 and len(body.data.polygons)==13378
assert len(body.data.uv_layers)==2
assert body.data.color_attributes.get('CH_FaceBlend') and body.data.color_attributes.get('CH_FacePreview')
assert any(im.packed_file for im in bpy.data.images)
for i,idx in enumerate(ids):
 q=world[idx]; v=body.data.vertices[i].co
 assert abs(v.x-q.x)<=height*.004 and abs(v.z-q.z)<1e-8
 if q.z<height*.871: assert (v-q).length<1e-8
assert any(abs(body.data.vertices[i].co.y-world[idx].y)>1e-5 for i,idx in enumerate(ids))
assert body['ch_face_contour_fit']
assert any(abs(body.data.vertices[i].co.x-world[idx].x)>1e-6 for i,idx in enumerate(ids))
bm=bmesh.new();bm.from_mesh(body.data)
assert all(len(e.link_faces)==2 for e in bm.edges);bm.free()
assert hair_object and hair_object['ch_hair_style']=='updo' and hair_object.parent==rig
assert brow_object and brow_object.parent==rig and len(brow_object.data.polygons)>100
assert all(o.get('ch_detailed_eye') and len(o.data.vertices)>1500 for o,_ in eyeobjects)
assert all({0,1,2,3,4}==set(p.material_index for p in o.data.polygons) for o,_ in eyeobjects)
assert robe_object and robe_object['ch_garment_preset']=='robe' and robe_object.parent==rig
assert all(abs(sum(g.weight for g in v.groups)-1)<1e-5 for v in robe_object.data.vertices)
assert all(abs(sum(g.weight for g in v.groups)-1)<1e-5 for v in hair_object.data.vertices)
assert '融合成功' in scene['ch_human_result']
print('CH-FACE-HAIR-QA-OK')
"""
            script=tmp/'verify.py';script.write_text(ns['CH_HUMAN_RUNTIME']+'\n'+check)
            args={'preset':'female','height_cm':168,'hair_style':'updo','garment_type':'robe','motion':'sway','face_obj':str(face),'face_atlas':str(tmp/'skin.png')}
            r=subprocess.run([blender,'-b','-t','2','--factory-startup','--python-exit-code','1','--python',str(script),'--',str(assets),json.dumps(args)],capture_output=True,text=True,timeout=100)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('CH-FACE-HAIR-QA-OK',r.stdout)
            # Bad landmark orientation must leave the original body intact.
            k[8,1]=.08; np.save(tmp/'kpt68.npy',k)
            script.write_text(ns['CH_HUMAN_RUNTIME']+"""
assert not body.get('ch_face_fit_vertices'),body['ch_face_status']
assert all((body.data.vertices[i].co-world[idx]).length<1e-8 for i,idx in enumerate(ids))
assert '未融合' in scene['ch_human_result']
print('CH-FACE-REJECT-OK')
""")
            r=subprocess.run([blender,'-b','-t','2','--factory-startup','--python-exit-code','1','--python',str(script),'--',str(assets),json.dumps(args)],capture_output=True,text=True,timeout=100)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertIn('CH-FACE-REJECT-OK',r.stdout)

if __name__=='__main__':unittest.main()

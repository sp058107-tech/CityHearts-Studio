"""Widget-independent regression tests for the unified main-window navigation."""
import ast
import queue
import threading
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SOURCE = Path(__file__).with_name("studio.py")
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
NODES = {n.name:n for n in TREE.body if isinstance(n,(ast.ClassDef,ast.FunctionDef))}
PAGES = {
    "body_editor", "body_quality", "generation_center", "core_center", "model_center",
    "core_tasks", "multimedia_center", "image_workflow", "ai_settings",
    "reference_center", "online_reference_center", "reference_memory_center", "design_reference_center",
}


class Var:
    def __init__(self, value=None, **kw): self.val=value
    def get(self): return self.val
    def set(self, value): self.val=value
    def trace_add(self, *args): pass


class Widget:
    next_id=0
    def __init__(self, parent=None, **kw):
        Widget.next_id+=1
        self.id=f"widget{Widget.next_id}"
        self.master=parent
        self.children=[]
        self.kw=kw
        self.bindings={}
        self.entries=[]
        self._selected=None
        self.destroyed=False
        if parent: parent.children.append(self)
    def __str__(self): return self.id
    def bind(self,name,callback,**kw): self.bindings[name]=callback
    def pack(self,**kw): pass
    def grid(self,**kw): pass
    def columnconfigure(self,*a,**kw): pass
    def add(self,child,**kw):
        self.entries.append(str(child))
        if self._selected is None: self._selected=str(child)
    def select(self,child=None):
        if child is not None: self._selected=str(child)
        return self._selected
    def winfo_children(self): return [x for x in self.children if not x.destroyed]
    def destroy(self): self.destroyed=True
    def winfo_exists(self): return not self.destroyed
    def after(self,*a,**kw): pass
    def after_idle(self,*a,**kw): pass
    def configure(self,**kw): self.kw.update(kw)
    def create_window(self,*a,**kw): return 1
    def get_children(self): return []
    def selection(self): return ()
    def selection_set(self,*a): pass
    def curselection(self): return ()
    def insert(self,*a,**kw): pass
    def delete(self,*a,**kw): pass
    def heading(self,*a,**kw): pass
    def column(self,*a,**kw): pass
    def yview(self,*a): pass
    def set(self,*a): pass
    def winfo_width(self): return 600
    def winfo_height(self): return 500
    def create_oval(self,*a,**kw): pass
    def create_line(self,*a,**kw): pass
    def create_text(self,*a,**kw): pass
    def see(self,*a): pass


def descendants(w):
    for c in w.winfo_children():
        yield c
        yield from descendants(c)


def namespace():
    ttk=SimpleNamespace(**{n:Widget for n in ("Frame","Notebook","Label","Button","Scrollbar","Combobox","Checkbutton","Scale","Treeview","Panedwindow","Entry","LabelFrame","Separator")})
    tk=SimpleNamespace(**{n:Widget for n in ("Canvas","Text","Listbox")},StringVar=Var,DoubleVar=Var,BooleanVar=Var)
    calls=[]
    ns=dict(ttk=ttk,tk=tk,queue=queue,Path=Path,say=lambda *a:None,appearance={},mesh=None,load_preview_atlas=lambda *a:None,vertices=None,faces=None,
        hair_style=Var("依照片自動"),mother_preset=Var("女性母模"),tools={},ai_backend=Var("自動選擇"),ai_endpoint=Var(""),ai_model=Var(""),
        auto_blender=Var(True),auto_motion=Var("不播放"),online_state={"revision":0,"status":""},online_references=[],
        CH_PROVIDERS=(),ReferenceStore=lambda:SimpleNamespace(list_assets=lambda:[],root=Path(".")),
        ReferenceMemory=lambda:SimpleNamespace(entries=lambda:[]),
        eye_preview=lambda *a,**kw:calls.append(("eye",a,kw)),
        preview_human_template=lambda *a,**kw:calls.append(("mother",a,kw)),
        gpu_preview=lambda:calls.append(("gpu",(),{})),
        reference_motion_preset=lambda mode:{"learned":False},detect=lambda:None)
    functions=["StudioWorkspace","design_reference_records","preview_selected_mother","finish_auto_preview","start_photo_geometry","poll","run"]+list(PAGES)
    exec(compile(ast.Module(body=[NODES[n] for n in functions],type_ignores=[]),str(SOURCE),"exec"),ns)
    workspace=ns["StudioWorkspace"](Widget()); ns["workspace"]=workspace
    return ns,workspace,calls


class WorkspaceTests(unittest.TestCase):
    def test_top_tab_click_and_lazy_creation(self):
        ns,w,_=namespace(); called=[]
        w.register("人物","體型",lambda page:called.append("body"))
        w.register("AI","服務",lambda page:called.append("ai"))
        w._changed("人物")  # hidden child event must not start a tool
        self.assertEqual(called,[])
        w.book.select(w.groups["人物"][0])
        w.book.bindings["<<NotebookTabChanged>>"](object())
        self.assertEqual(called,["body"])
        w.open("人物","體型"); w.home(); w.open("人物","體型")
        self.assertEqual(called,["body"])
        self.assertEqual(len(w.pages),2); self.assertFalse(w.is_home())

    def test_open_explicit_child_only(self):
        ns,w,_=namespace(); called=[]
        w.register("AI","創作",lambda page:called.append("create"))
        w.register("AI","模型",lambda page:called.append("models"))
        w.open("AI","模型")
        self.assertEqual(called,["models"])
        w._changed("AI")
        self.assertEqual(called,["models"])

    def test_retry_and_refresh(self):
        ns,w,_=namespace(); calls=[]
        def build(page):
            calls.append("build")
            if len(calls)==1: raise RuntimeError("test")
            page.on_show=lambda:calls.append("refresh")
        w.register("AI","服務",build); w.open("AI","服務")
        self.assertIn("無法開啟",w.pages[("AI","服務")][0].children[0].kw["text"])
        w.retry(("AI","服務")); w.home(); w.open("AI","服務")
        self.assertEqual(calls,["build","build","refresh","refresh"])

    def test_all_registered_panels_build_without_toplevel(self):
        ns,w,_=namespace()
        with patch.object(threading.Thread,"start",lambda self:None):
            for n in sorted(PAGES):
                page=Widget()
                ns[n](page)
                self.assertTrue(page.children,n)
                self.assertFalse(any("Toplevel" in ast.unparse(x) for x in ast.walk(NODES[n]) if isinstance(x,ast.Call)),n)

    def test_single_selector_routes_all_detail_modes(self):
        ns,w,calls=namespace(); page=Widget(); ns["body_editor"](page)
        widgets=list(descendants(page))
        mode=next(x.kw["textvariable"] for x in widgets if "獨立眼球" in x.kw.get("values",[]))
        motion=next(x.kw["textvariable"] for x in widgets if "前進步行" in x.kw.get("values",[]))
        button=next(x for x in widgets if x.kw.get("text")=="套用並預覽")
        for selection in ["原始模型（GPU）","獨立眼球","眉毛與睫毛","髮型細節","舊版拼接人物（實驗）"]:
            mode.set(selection); button.kw["command"]()
        self.assertEqual([c[0] for c in calls],["gpu","eye","eye","eye","eye"])
        self.assertEqual(calls[1][1],())
        self.assertEqual(calls[2][1],(True,))
        self.assertEqual(calls[3][1],(True,"short"))
        self.assertTrue(calls[4][2]["full_body"])
        motion.set("站立"); button.kw["command"]()
        self.assertEqual(ns["appearance"]["motion_preview"],"sway")

    def test_mother_preview_routes_preset_without_face(self):
        ns,w,calls=namespace(); page=Widget(); ns["body_editor"](page)
        widgets=list(descendants(page))
        mode=next(x.kw["textvariable"] for x in widgets if "CH-Human 共用母模" in x.kw.get("values",[]))
        gender=next(x.kw["textvariable"] for x in widgets if "男性母模" in x.kw.get("values",[]))
        self.assertEqual(mode.get(),"CH-Human 共用母模")
        button=next(x for x in widgets if x.kw.get("text")=="套用並預覽")
        button.kw["command"]()
        gender.set("男性母模"); button.kw["command"]()
        self.assertEqual([x[0] for x in calls],["mother","mother"])
        self.assertEqual([x[1][0] for x in calls],["female","male"])
        self.assertEqual(calls[0][1][1]["height_cm"],165)

    def test_one_click_completion_uses_mother_not_legacy(self):
        ns,w,calls=namespace()
        ns.update(auto_preview_pending=True,tools={"Blender":"test"},busy=False)
        ns["mother_preset"].set("男性母模"); ns["auto_motion"].set("前進步行")
        ns["appearance"].update(skin_color="#cfa985",bottom_color="#453627")
        ns["finish_auto_preview"](); ns["finish_auto_preview"]()
        self.assertEqual([c[0] for c in calls],["mother"])
        self.assertEqual(calls[0][1][0],"male")
        self.assertEqual(calls[0][1][1]["motion"],"walk")
        self.assertEqual(calls[0][1][1]["bottom_color"],"#453627")

    def test_automatic_texture_and_failure_paths(self):
        for event in [("texture",("face.obj",[],0.1)),("texture_error","failed"),("done","")]:
            ns,w,calls=namespace()
            ns.update(auto_preview_pending=True,tools={"Blender":"test"},busy=True,
                      events=queue.Queue(),root=Widget(),status=Var(),draw=lambda:None)
            ns["events"].put(event); ns["poll"]()
            self.assertEqual([c[0] for c in calls],["mother"])
            self.assertFalse(ns["auto_preview_pending"])

    def test_local_mica_and_updo_pass_to_mother(self):
        ns,w,calls=namespace()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); (p/'mesh.obj').touch(); (p/'kpt68.npy').touch()
            (p/'textured').mkdir(); (p/'textured'/'face.obj').touch(); (p/'textured'/'skin.png').touch()
            ns.update(mesh=p/'mesh.obj',textured=p/'textured'/'face.obj')
            ns["hair_style"].set("盤髮／髮髻")
            ns["preview_selected_mother"]()
            cfg=calls[-1][1][1]
            self.assertEqual(cfg["hair_style"],"updo")
            self.assertEqual(cfg["face_obj"],str(p/'mesh.obj'))
            self.assertEqual(cfg["face_atlas"],str(p/'textured'/'skin.png'))

    def test_mother_rejects_other_person_texture_and_passes_distinct_styles(self):
        ns,w,calls=namespace()
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); (p/'one').mkdir(); (p/'two').mkdir()
            for name in ('one','two'):
                q=p/name; (q/'mesh.obj').touch(); (q/'kpt68.npy').touch()
                (q/'textured').mkdir(); (q/'textured'/'face.obj').touch(); (q/'textured'/'skin.png').touch()
            ns.update(mesh=p/'one'/'mesh.obj',textured=p/'one'/'textured'/'face.obj')
            ns['appearance'].update(garment_type='robe',hair_style='updo')
            ns['preview_selected_mother']()
            ns.update(mesh=p/'two'/'mesh.obj')
            ns['appearance'].clear(); ns['appearance'].update(top_style='sleeveless',hair_style='long',hair_fringe='straight')
            ns['preview_selected_mother']()
            a,b=[c[1][1] for c in calls]
            self.assertIn('face_atlas',a)
            self.assertNotIn('face_atlas',b)
            self.assertNotIn('garment_type',b)
            self.assertEqual(b['hair_style'],'long'); self.assertEqual(b['top_style'],'sleeveless')
    def test_auto_disabled_and_missing_blender(self):
        for enabled,has_blender in [(False,True),(True,False)]:
            ns,w,calls=namespace()
            ns.update(auto_preview_pending=True,tools={"Blender":"test"} if has_blender else {})
            ns["auto_blender"].set(enabled); ns["finish_auto_preview"]()
            self.assertFalse(calls); self.assertFalse(ns["auto_preview_pending"])

    def test_mica_start_failure_still_routes_to_mother(self):
        ns,w,calls=namespace()
        ns.update(auto_preview_pending=False,tools={"Blender":"test"},busy=False)
        def fail():
            ns["busy"]=True
            raise ValueError("fixture")
        ns["generate_face"]=fail
        ns["start_photo_geometry"]()
        self.assertEqual([c[0] for c in calls],["mother"])
        self.assertFalse(ns["busy"])

    def test_menu_registration_and_no_legacy_sidebar_buttons(self):
        labels=set()
        for n in ast.walk(TREE):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=="Button":
                if n.args and isinstance(n.args[0],ast.Name) and n.args[0].id in ("left","bar"):
                    labels.update(k.value.value for k in n.keywords if k.arg=="text" and isinstance(k.value,ast.Constant))
        self.assertTrue(labels.isdisjoint({"GPU 立體預覽","獨立眼球預覽","眉毛睫毛預覽","人物體型","3D 髮型預覽","AI 經驗庫","CH-Reference 資源中心"}))
        for n in TREE.body:
            if isinstance(n,ast.For) and "workspace.register" in ast.unparse(n):
                registered={e.elts[2].id for e in n.iter.elts}
                self.assertEqual(registered,PAGES)
                break
        else: self.fail("Tab registry missing")


class PhotoDropTests(unittest.TestCase):
    def test_unicode_drop_and_cleanup(self):
        import ctypes
        ns={};exec(compile(ast.Module(body=[NODES['read_windows_drop']],type_ignores=[]),str(SOURCE),'exec'),ns)
        filenames=[r'C:\相片 資料夾\角色 1.PNG',r'C:\照片\圖.webp']
        class Shell:
            finished=[]
            def DragQueryFileW(self,handle,index,out,length):
                if index==0xffffffff:return len(filenames)
                if out is None:return len(filenames[index])
                out.value=filenames[index];return len(out.value)
            def DragFinish(self,handle):self.finished.append(handle)
        sh=Shell(); self.assertEqual(ns['read_windows_drop'](sh,77,ctypes.create_unicode_buffer),filenames);self.assertEqual(sh.finished,[77])
        class Failure(Shell):
            def DragQueryFileW(self,*a):raise RuntimeError('invalid HDROP')
        with self.assertRaises(RuntimeError):ns['read_windows_drop'](Failure(),88,ctypes.create_unicode_buffer)
        self.assertEqual(sh.finished,[77,88])

    def test_import_validation_multiple_and_busy(self):
        notices=[]; imported=[]
        ns={'Path':Path,'PHOTO_SUFFIXES':('.jpg','.jpeg','.png','.webp','.bmp'),'busy':False,
            'messagebox':SimpleNamespace(showinfo=lambda *a:notices.append(a),showwarning=lambda *a:notices.append(a),showerror=lambda *a:notices.append(a)),
            'set_source_photo':lambda path:imported.append(path) or True}
        exec(compile(ast.Module(body=[NODES['import_photo_paths']],type_ignores=[]),str(SOURCE),'exec'),ns)
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'照片 1.PNG'; q=Path(folder)/'照片 2.webp'; p.touch();q.touch(); bad=Path(folder)/'not-photo.txt';bad.touch()
            self.assertFalse(ns['import_photo_paths']([bad]));self.assertEqual(imported,[])
            self.assertTrue(ns['import_photo_paths']([bad,p,p]));self.assertEqual(imported,[p])
            self.assertFalse(ns['import_photo_paths']([p,q],choose_one=lambda _:None))
            self.assertTrue(ns['import_photo_paths']([p,q],choose_one=lambda ps:ps[-1]));self.assertEqual(imported,[p,q])
            ns['busy']=True;self.assertFalse(ns['import_photo_paths']([p]));self.assertEqual(imported,[p,q])

    def test_new_photo_resets_manual_color_and_invalid_source_is_non_destructive(self):
        from PIL import Image,ImageOps
        from unittest.mock import Mock
        preview=Mock(); old='old.png'; dummy=object(); ns={'Path':Path,'Image':Image,'ImageOps':ImageOps,'ImageTk':SimpleNamespace(PhotoImage=lambda im:dummy),'preview':preview,'photo':old,'photo_revision':7,
            'PHOTO_SUFFIXES':('.png','.jpg'),'auto_preview_pending':True,'photo_pick_target':('hair_color',7),'manual_colors':{'hair_color':'#ff0000'},'appearance':{'hair_style':'long'},'clear_generated_face':Mock(),
            'hair_style':Var('長髮'),'workspace':SimpleNamespace(sync_person=Mock()),'reset_online_references':Mock(),'status':Var(),'say':lambda *_:None}
        exec(compile(ast.Module(body=[NODES['set_source_photo']],type_ignores=[]),str(SOURCE),'exec'),ns)
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'新照片.png';Image.new('RGB',(90,100),'#123456').save(p)
            with self.assertRaises(ValueError):ns['set_source_photo'](Path(folder)/'missing.png')
            self.assertEqual(ns['photo'],old);self.assertEqual(ns['photo_revision'],7)
            self.assertTrue(ns['set_source_photo'](p));self.assertEqual(ns['photo'],p);self.assertEqual(ns['photo_revision'],8)
            self.assertEqual(ns['appearance'],{});self.assertEqual(ns['manual_colors'],{});self.assertIsNone(ns['photo_pick_target']);self.assertFalse(ns['auto_preview_pending']);ns['clear_generated_face'].assert_called_once()

if __name__=="__main__": unittest.main()

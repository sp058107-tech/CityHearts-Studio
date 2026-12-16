"""Headless regression tests for session-only online references (requires Pillow)."""
import ast
import io
import json
import queue
import threading
import tempfile
import sqlite3
import subprocess
import shutil
import sys
import time
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageOps

SOURCE = Path(__file__).resolve().parents[1] / "studio" / "studio.py"
if not SOURCE.exists():  # also support an isolated scratch copy
    SOURCE = Path(__file__).with_name("studio.py")

def load_reference_functions():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    names = {"reset_online_references", "reference_https", "reference_opener",
             "reference_thumbnail", "reference_inference", "auto_reference_search", "reference_topics",
             "reference_style_options", "reference_design_options", "reference_text", "reference_record",
             "ReferenceMemory", "reference_memory_context", "reference_motion_expected", "reference_motion_analysis", "reference_motion_preset",
             "reference_resolve_video", "reference_ffmpeg", "reference_video_bytes", "reference_video_sheet", "reference_motion_inference"}
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef,ast.ClassDef)) and n.name in names]
    ns = dict(threading=threading, Image=Image, ImageOps=ImageOps, json=json,
              online_references=[], online_state={"status":"", "revision":0},
              online_cancel=threading.Event(), events=queue.Queue(), busy=False,
              reference_memory_lock=threading.Lock(), reference_ffmpeg_lock=threading.Lock(), reference_ffmpeg_attempted=False,
              Path=Path, sqlite3=sqlite3, time=time, subprocess=subprocess, shutil=shutil, sys=sys)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SOURCE),"exec"),ns)
    return ns

class Response(io.BytesIO):
    def __init__(self,body,url,content_type="image/png",content_length=None):
        super().__init__(body)
        self.url=url
        self.headers=Message()
        self.headers["Content-Type"]=content_type
        if content_length is not None:
            self.headers["Content-Length"]=str(content_length)
    def geturl(self): return self.url

class Opener:
    def __init__(self,response): self.response=response; self.request=None
    def open(self,request,timeout):
        self.request=request
        return self.response

def make_png(size=(900,600)):
    b=io.BytesIO()
    Image.new("RGB",size,"red").save(b,format="PNG")
    return b.getvalue()

class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.ns=load_reference_functions()
        self.url="https://upload.wikimedia.org/wikipedia/commons/test.png"
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/"knowledge.sqlite3"
        self.memory_class=self.ns["ReferenceMemory"]
        self.ns["ReferenceMemory"]=lambda: self.memory_class(self.db)
        def no_decoder(cancel): raise RuntimeError("mock unavailable decoder")
        self.ns["reference_ffmpeg"]=no_decoder
    def test_allowed_host(self):
        f=self.ns["reference_https"]
        self.assertTrue(f(self.url,"upload.wikimedia.org"))
        for u in (self.url.replace("https","http"),"https://upload.wikimedia.org.evil.invalid/x",
                  "https://upload.wikimedia.org:444/x","https://@upload.wikimedia.org/x",
                  "https://evil@upload.wikimedia.org/x","https://["):
            self.assertFalse(f(u,"upload.wikimedia.org"),u)
    def test_thumbnail_in_memory(self):
        opener=Opener(Response(make_png(),self.url))
        self.ns["reference_opener"]=lambda **kw:opener
        with patch.object(Path,"write_bytes",side_effect=AssertionError("disk write")), \
             patch("builtins.open",side_effect=AssertionError("disk open")):
            jpg=self.ns["reference_thumbnail"]({"thumbnail":self.url})
        with Image.open(io.BytesIO(jpg)) as im:
            self.assertEqual(im.format,"JPEG")
            self.assertEqual(im.size,(512,341))
    def test_thumbnail_rejects_invalid_content(self):
        for response in (Response(make_png(),self.url,"text/html"),
                         Response(make_png(),"https://evil.invalid/x"),
                         Response(b"x",self.url,content_length=5*1024*1024),
                         Response(b"x"*(4*1024*1024+1),self.url),
                         Response(b"not an image",self.url),
                         Response(make_png((3000,2100)),self.url)):
            self.ns["reference_opener"]=lambda **kw:Opener(response)
            with self.assertRaises((ValueError,OSError)):
                self.ns["reference_thumbnail"]({"thumbnail":self.url})
    def test_local_inference(self):
        endpoint="http://127.0.0.1:1234/v1"
        payload={"choices":[{"message":{"content":json.dumps({"usable":True,"observed_style":"long_sleeve","design_feature":"loose","observations":"長袖外觀","limitations":"局部遮擋"})}}]}
        opener=Opener(Response(json.dumps(payload).encode(),endpoint,"application/json"))
        self.ns["reference_opener"]=lambda local=False:opener if local else self.fail("not local")
        result=self.ns["reference_inference"](b"image","上衣",endpoint,"vision-model","long sleeve shirt")
        self.assertEqual(result["observations"],"長袖外觀")
        msg=json.loads(opener.request.data)["messages"][0]["content"]
        self.assertEqual(msg[1]["image_url"]["url"],"data:image/jpeg;base64,aW1hZ2U=")
        self.assertEqual(opener.request.full_url,endpoint+"/chat/completions")
    def test_external_endpoint_blocked(self):
        self.ns["reference_opener"]=lambda **kw:self.fail("must not connect")
        for url in ("https://remote.invalid/v1","http://127.0.0.1.evil.invalid/v1","http://x@localhost/v1","http://@localhost/v1"):
            with self.assertRaises(ValueError):
                self.ns["reference_inference"](b"x","髮型",url,"model","short hair")
    def test_bad_inference_json(self):
        for value in ({"usable":"true","observations":"x"},{"usable":True,"observations":None},[],None):
            raw={"choices":[{"message":{"content":json.dumps(value)}}]}
            self.ns["reference_opener"]=lambda **kw:Opener(Response(json.dumps(raw).encode(),"http://localhost/v1","application/json"))
            with self.assertRaises(ValueError):
                self.ns["reference_inference"](b"x","站姿","http://localhost/v1","model","human standing pose")
    def fake_search(self,query,limit,video=False):
        name=str(abs(hash(query)))
        good={"title":name,"source_url":"https://commons.wikimedia.org/wiki/File:"+name,
              "asset_url":self.url+"?"+name,"thumbnail":self.url,
              "license":"CC0","mime":"video/webm" if video else "image/png"}
        return [good,dict(good,asset_url=good["asset_url"]+"-duplicate"),
                dict(good,asset_url=good["asset_url"]+"-blocked",license="CC BY-SA"),
                dict(good,asset_url="https://other.invalid/x")]
    def test_pipeline_filters_and_limits(self):
        calls=[]
        self.ns["search_commons"]=self.fake_search
        self.ns["reference_thumbnail"]=lambda item:b"thumbnail"
        def inference(jpeg,topic,endpoint,model,query):
            calls.append(topic)
            expected,options=self.ns["reference_style_options"](topic,query)
            return {"usable":True,"observed_style":expected or options[0],"design_feature":"unknown","observations":"可見","limitations":""}
        self.ns["reference_inference"]=inference
        # Run worker synchronously, asserting no local files are opened.
        with patch.object(threading.Thread,"start",lambda t:t.run()), \
             patch("builtins.open",side_effect=AssertionError("disk open")):
            self.ns["auto_reference_search"]({"hair_style":[],"top_style":"short_sleeve"},"http://localhost/v1","model")
        events=[]
        while not self.ns["events"].empty(): events.append(self.ns["events"].get_nowait())
        _,items,status=[e[1] for e in events if e[0]=="reference"][-1]
        self.assertEqual(len(items),12)
        self.assertEqual(calls,["髮型","上衣","下身服裝","站姿"])
        self.assertEqual(sum("preview" in i for i in items),4)
        self.assertTrue(all("analysis" not in i for i in items if i["media_type"]=="影片"))
        self.assertIn("新分析 4 張",status)
        self.assertIn("新學習 4 類",status)
    def test_memory_persistence_and_exact_repeat(self):
        search_calls=[]; inference_calls=[]
        def search(q,limit,video=False):
            search_calls.append(q)
            return self.fake_search(q,limit,video)
        def infer(jpeg,topic,endpoint,model,q):
            inference_calls.append(q)
            expected,options=self.ns["reference_style_options"](topic,q)
            return {"usable":True,"observed_style":expected or options[0],"design_feature":"wavy" if topic=="髮型" else None,"observations":"通用特徵","limitations":""}
        def run(data):
            with patch.object(threading.Thread,"start",lambda t:t.run()):
                self.ns["auto_reference_search"](data,"http://localhost/v1","model")
            ev=[]
            while not self.ns["events"].empty(): ev.append(self.ns["events"].get_nowait())
            return [e[1] for e in ev if e[0]=="reference"][-1]
        self.ns["search_commons"]=search
        self.ns["reference_thumbnail"]=lambda item:b"DO_NOT_PERSIST_MEDIA"
        self.ns["reference_inference"]=infer
        video_calls=[]
        self.ns["reference_ffmpeg"]=lambda cancel:"ffmpeg"
        def video_bytes(item,cancel):
            video_calls.append(item["topic"]); return b"DO_NOT_PERSIST_VIDEO","matroska"
        self.ns["reference_video_bytes"]=video_bytes
        self.ns["reference_video_sheet"]=lambda raw,fmt,exe:(b"DO_NOT_PERSIST_SHEET",8)
        self.ns["reference_motion_inference"]=lambda sheet,count,topic,endpoint,model:self.motion_record(topic)
        data={"hair_style":"short","top_style":"short_sleeve","bottom_style":"pants"}
        run(data)
        self.assertEqual(len(search_calls),6)
        self.assertEqual(len(inference_calls),4)
        # Reopen the database through a fresh instance; no network/inference calls on exact repeat.
        self.assertEqual(len(self.memory_class(self.db).entries()),6)
        self.assertIn("wavy",self.ns["reference_memory_context"]())
        self.assertNotIn("通用特徵",self.ns["reference_memory_context"]())
        self.assertNotIn(b"DO_NOT_PERSIST_MEDIA",self.db.read_bytes())
        self.assertNotIn(b"DO_NOT_PERSIST_VIDEO",self.db.read_bytes())
        self.assertNotIn(b"DO_NOT_PERSIST_SHEET",self.db.read_bytes())
        self.assertEqual(len(video_calls),2)
        self.assertNotIn(b"upload.wikimedia.org",self.db.read_bytes())
        search_calls.clear(); inference_calls.clear(); video_calls.clear()
        _,items,status=run(data)
        self.assertEqual(search_calls,[])
        self.assertEqual(inference_calls,[])
        self.assertEqual(video_calls,[])
        self.assertIn("全部命中，未連線搜尋或讀取媒體",status)
        self.assertEqual(sum(x["media_type"]=="動作知識" for x in items),2)
        self.assertEqual(sum(x["media_type"]=="知識" for x in items),4)
        # Changing just hair style should trigger exactly one new search.
        run(dict(data,hair_style="long"))
        self.assertEqual(search_calls,["long hair"])
        self.assertEqual(inference_calls,["long hair"])
    def test_memory_rejects_mismatches_and_forgets(self):
        m=self.memory_class(self.db)
        r={"kind":"learned","analysis":{"usable":True,"observed_style":"long","design_feature":"wavy","observations":"長髮","limitations":""},"source_url":"https://commons.wikimedia.org/wiki/File:example","license":"CC0","preview":b"private"}
        self.assertFalse(m.put("髮型","short hair",r))
        self.assertFalse(m.put("髮型","long hair",dict(r,license="CC BY-SA")))
        self.assertTrue(m.put("髮型","long hair",r))
        saved=m.get("髮型","long hair")
        self.assertNotIn("preview",saved)
        self.assertIsNone(m.get("髮型","short hair"))
        m.delete("髮型","long hair")
        self.assertIsNone(m.get("髮型","long hair"))
        m.put("髮型","long hair",r); m.clear()
        self.assertEqual(m.entries(),[])
    def test_mismatching_model_output_not_usable(self):
        raw={"choices":[{"message":{"content":json.dumps({"usable":True,"observed_style":"long","observations":"長髮","limitations":""})}}]}
        self.ns["reference_opener"]=lambda **kw:Opener(Response(json.dumps(raw).encode(),"http://localhost/v1","application/json"))
        r=self.ns["reference_inference"](b"x","髮型","http://localhost/v1","model","short hair")
        self.assertFalse(r["usable"])
    def test_failed_or_nonmatching_results_retry(self):
        calls=[]
        def search(q,limit,video=False):
            calls.append(q); return self.fake_search(q,limit,video)
        self.ns["search_commons"]=search
        self.ns["reference_thumbnail"]=lambda item:b"thumb"
        self.ns["reference_inference"]=lambda *args:{"usable":False,"observed_style":"unknown","observations":"","limitations":"不清楚"}
        with patch.object(threading.Thread,"start",lambda t:t.run()):
            self.ns["auto_reference_search"]({},"http://localhost/v1","model")
            calls.clear()
            self.ns["auto_reference_search"]({},"http://localhost/v1","model")
        self.assertEqual(calls,["human hairstyle","human clothing","clothing","human standing pose"])
        self.assertTrue(all(r["kind"]=="sources" for _,_,r in self.memory_class(self.db).entries()))
    def motion_record(self,topic):
        walking=topic=="步行動作"
        return {"usable":True,"observed_motion":"walking" if walking else "standing",
                "same_subject":True,"full_body_visible":True,"frame_count":8,
                "leg_pattern":"alternating" if walking else "stationary",
                "arm_swing":"small","stride":"long","pace":"slow","torso_motion":"subtle",
                "observations":"可見通用動作","limitations":"少數影格估計"}
    def test_motion_record_and_preset(self):
        m=self.memory_class(self.db)
        q="human walking filetype:video"
        a=self.motion_record("步行動作")
        rec={"kind":"motion","analysis":a,"source_url":"https://commons.wikimedia.org/wiki/File:example.webm","license":"CC0","preview":b"private"}
        for invalid in (dict(a,leg_pattern="stationary"),dict(a,full_body_visible=False),dict(a,same_subject=False),dict(a,frame_count=2),dict(a,observed_motion="standing")):
            self.assertFalse(m.put("步行動作",q,dict(rec,analysis=invalid)))
        self.assertTrue(m.put("步行動作",q,rec))
        self.assertNotIn("preview",m.get("步行動作",q))
        preset=self.ns["reference_motion_preset"]("walk")
        self.assertEqual(preset["cycle"],36)
        self.assertEqual(preset["stride"],.38)
        self.assertTrue(preset["learned"])
        self.assertFalse(self.ns["reference_motion_preset"]("sway")["learned"])
    def test_motion_inference_local_and_mismatch(self):
        endpoint="http://127.0.0.1:1234/v1"
        for topic in ("步行動作","站立動作"):
            response={"choices":[{"message":{"content":json.dumps(self.motion_record("步行動作"))}}]}
            opener=Opener(Response(json.dumps(response).encode(),endpoint,"application/json"))
            self.ns["reference_opener"]=lambda local=False:opener if local else self.fail("nonlocal")
            a=self.ns["reference_motion_inference"](b"sheet",6,topic,endpoint,"model")
            self.assertEqual(a["usable"],topic=="步行動作")
            self.assertEqual(a["frame_count"],6)
        self.ns["reference_opener"]=lambda **kwargs:self.fail("external network")
        with self.assertRaises(ValueError):
            self.ns["reference_motion_inference"](b"sheet",6,"步行動作","https://remote.invalid","model")
    def test_video_prefix_and_host(self):
        item={"asset_url":self.url,"license":"CC0","mime":"video/webm"}
        r=Response(b"x"*(17*1024*1024),self.url,"video/webm")
        opener=Opener(r); self.ns["reference_opener"]=lambda **kw:opener
        raw,fmt=self.ns["reference_video_bytes"](item,threading.Event())
        self.assertEqual(len(raw),16*1024*1024)
        self.assertEqual(fmt,"matroska")
        self.assertEqual(opener.request.get_header("Range"),"bytes=0-16777215")
        self.ns["reference_opener"]=lambda **kw:self.fail("network must not be used")
        for bad in (dict(item,license="CC BY-SA"),dict(item,asset_url="https://other.invalid/video"),dict(item,mime="text/html")):
            with self.assertRaises(ValueError): self.ns["reference_video_bytes"](bad,threading.Event())
        event=threading.Event(); event.set()
        with self.assertRaises(RuntimeError): self.ns["reference_video_bytes"](item,event)
    def test_old_source_upgrade_without_search(self):
        m=self.memory_class(self.db)
        source={"source_url":"https://commons.wikimedia.org/wiki/File:test.webm","license":"CC0","title":"test"}
        for topic,q,video in self.ns["reference_topics"]({}):
            if video: self.assertTrue(m.put(topic,q,{"kind":"sources","sources":[source]}))
            else:
                expected,options=self.ns["reference_style_options"](topic,q)
                self.assertTrue(m.put(topic,q,{"kind":"learned","analysis":{"usable":True,"observed_style":expected or options[0],"observations":"通用特徵"},"license":"CC0","source_url":source["source_url"]}))
        self.ns["search_commons"]=lambda *args,**kw:self.fail("should reuse old sources")
        resolutions=[]
        def resolve(item):
            resolutions.append(item["topic"]); return dict(item,stream_url=self.url,mime="video/webm")
        self.ns["reference_resolve_video"]=resolve
        self.ns["reference_ffmpeg"]=lambda cancel:"ffmpeg"
        self.ns["reference_video_bytes"]=lambda item,cancel:(b"video","matroska")
        self.ns["reference_video_sheet"]=lambda raw,fmt,exe:(b"sheet",8)
        self.ns["reference_motion_inference"]=lambda sheet,count,topic,endpoint,model:self.motion_record(topic)
        with patch.object(threading.Thread,"start",lambda t:t.run()):
            self.ns["auto_reference_search"]({},"http://localhost/v1","model")
            self.assertEqual(resolutions,["步行動作","站立動作"])
            self.assertEqual(sum(r["kind"]=="motion" for _,_,r in m.entries()),2)
            resolutions.clear()
            self.ns["reference_video_bytes"]=lambda *args:self.fail("learned video should not be fetched")
            self.ns["auto_reference_search"]({},"http://localhost/v1","model")
            self.assertEqual(resolutions,[])
    @unittest.skipUnless(shutil.which("ffmpeg"),"requires FFmpeg executable")
    def test_actual_ffmpeg_in_memory_decode(self):
        exe=shutil.which("ffmpeg")
        # Synthesize a short moving test pattern with no media files on disk.
        raw=subprocess.run([exe,"-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x240:rate=10","-t","4.5","-c:v","libvpx","-threads","1","-f","webm","pipe:1"],capture_output=True,timeout=20,check=True).stdout
        with patch.object(Path,"write_bytes",side_effect=AssertionError("disk write")):
            sheet,count=self.ns["reference_video_sheet"](raw,"matroska",exe)
        self.assertEqual(count,8)
        with Image.open(io.BytesIO(sheet)) as im: self.assertEqual(im.size,(768,636))
        with self.assertRaises(ValueError): self.ns["reference_video_sheet"](b"bad","matroska",exe)
    def test_clear_cancels_previous(self):
        token=self.ns["online_cancel"]
        self.ns["online_references"].append({"preview":b"x"})
        self.ns["reset_online_references"]("已清除")
        self.assertTrue(token.is_set())
        self.assertFalse(self.ns["online_cancel"].is_set())
        self.assertEqual(self.ns["online_references"],[])
        self.assertEqual(self.ns["online_state"]["status"],"已清除")
    def test_redirects_disabled(self):
        import urllib.request
        opener=self.ns["reference_opener"](local=True)
        redirect=next(h for h in opener.handlers if isinstance(h,urllib.request.HTTPRedirectHandler))
        self.assertIsNone(redirect.redirect_request(None,None,302,"",{}, "http://remote.invalid/"))

if __name__=="__main__": unittest.main()

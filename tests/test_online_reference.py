"""Headless regression tests for session-only online references (requires Pillow)."""
import ast
import io
import json
import queue
import threading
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
             "reference_thumbnail", "reference_inference", "auto_reference_search"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = dict(threading=threading, Image=Image, ImageOps=ImageOps, json=json,
              online_references=[], online_state={"status":"", "revision":0},
              online_cancel=threading.Event(), events=queue.Queue(), busy=False)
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
        payload={"choices":[{"message":{"content":json.dumps({"usable":True,"observations":"長袖外觀","limitations":"局部遮擋"})}}]}
        opener=Opener(Response(json.dumps(payload).encode(),endpoint,"application/json"))
        self.ns["reference_opener"]=lambda local=False:opener if local else self.fail("not local")
        result=self.ns["reference_inference"](b"image","上衣",endpoint,"vision-model")
        self.assertEqual(result["observations"],"長袖外觀")
        msg=json.loads(opener.request.data)["messages"][0]["content"]
        self.assertEqual(msg[1]["image_url"]["url"],"data:image/jpeg;base64,aW1hZ2U=")
        self.assertEqual(opener.request.full_url,endpoint+"/chat/completions")
    def test_external_endpoint_blocked(self):
        self.ns["reference_opener"]=lambda **kw:self.fail("must not connect")
        for url in ("https://remote.invalid/v1","http://127.0.0.1.evil.invalid/v1","http://x@localhost/v1","http://@localhost/v1"):
            with self.assertRaises(ValueError):
                self.ns["reference_inference"](b"x","髮型",url,"model")
    def test_bad_inference_json(self):
        for value in ({"usable":"true","observations":"x"},{"usable":True,"observations":None},[],None):
            raw={"choices":[{"message":{"content":json.dumps(value)}}]}
            self.ns["reference_opener"]=lambda **kw:Opener(Response(json.dumps(raw).encode(),"http://localhost/v1","application/json"))
            with self.assertRaises(ValueError):
                self.ns["reference_inference"](b"x","站姿","http://localhost/v1","model")
    def fake_search(self,query,limit,video=False):
        name=str(abs(hash(query)))
        good={"title":name,"source_url":"https://commons.wikimedia.org/wiki/File:"+name,
              "asset_url":self.url+"?"+name,"thumbnail":self.url,
              "license":"CC0"}
        return [good,dict(good,asset_url=good["asset_url"]+"-duplicate"),
                dict(good,asset_url=good["asset_url"]+"-blocked",license="CC BY-SA"),
                dict(good,asset_url="https://other.invalid/x")]
    def test_pipeline_filters_and_limits(self):
        calls=[]
        self.ns["search_commons"]=self.fake_search
        self.ns["reference_thumbnail"]=lambda item:b"thumbnail"
        def inference(jpeg,topic,endpoint,model):
            calls.append(topic)
            return {"usable":True,"observations":"可見","limitations":""}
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
        self.assertIn("已分析 4 張",status)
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

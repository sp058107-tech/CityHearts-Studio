"""Local reference library. No automatic social scraping or training."""
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from PIL import Image

class ReferenceStore:
    def __init__(self, root=None):
        self.root = Path(root or Path.home()/".cityhearts"/"references")
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root/"index.sqlite3"
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE IF NOT EXISTS assets (sha TEXT PRIMARY KEY, path TEXT, category TEXT, source TEXT, creator TEXT, license TEXT, review TEXT, width INTEGER, height INTEGER)")
    def import_image(self, path, category, source="", creator="", license=""):
        path = Path(path)
        if path.stat().st_size > 50*1024*1024:
            raise ValueError("Image exceeds 50 MB")
        data = path.read_bytes()
        import io
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            w,h = im.size
            if fmt not in ("JPEG","PNG","WEBP") or w*h > 40000000:
                raise ValueError("Unsupported image format or dimensions")
            im.verify()
        sha = hashlib.sha256(data).hexdigest()
        dest = self.root/(sha+{"JPEG":".jpg","PNG":".png","WEBP":".webp"}[fmt])
        with sqlite3.connect(self.db) as c:
            if c.execute("SELECT sha FROM assets WHERE sha=?", (sha,)).fetchone():
                return sha, False
            dest.write_bytes(data)
            c.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)",(sha,str(dest),category,source,creator,license,"pending",w,h))
        return sha, True
    def list_assets(self, category=None):
        with sqlite3.connect(self.db) as c:
            c.row_factory=sqlite3.Row
            rows=c.execute("SELECT * FROM assets WHERE category=?",(category,)) if category else c.execute("SELECT * FROM assets")
            return [dict(row) for row in rows]

def search_commons(query, limit=10):
    params={"action":"query","generator":"search","gsrsearch":query,"gsrnamespace":6,"gsrlimit":max(1,min(20,int(limit))),"prop":"imageinfo","iiprop":"url|mime|extmetadata","iiextmetadatafilter":"Artist|LicenseShortName|LicenseUrl","iiurlwidth":320,"format":"json"}
    req=Request("https://commons.wikimedia.org/w/api.php?"+urlencode(params),headers={"User-Agent":"CityHearts-Reference/0.1 (manual research; github.com/sp058107-tech/CityHearts-Studio)"})
    with urlopen(req,timeout=25) as response:
        data=json.load(response)
    results=[]
    for page in data.get("query",{}).get("pages",{}).values():
        for info in page.get("imageinfo",[]):
            if info.get("mime") not in ("image/jpeg","image/png","image/webp"): continue
            meta=info.get("extmetadata",{})
            results.append({"title":page["title"],"source_url":info.get("descriptionurl",""),"asset_url":info.get("url",""),"thumbnail":info.get("thumburl",""),"creator":meta.get("Artist",{}).get("value",""),"license":meta.get("LicenseShortName",{}).get("value",""),"license_url":meta.get("LicenseUrl",{}).get("value",""),"review":"pending"})
    return results

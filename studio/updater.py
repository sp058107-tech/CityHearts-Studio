import json, hashlib, zipfile, tempfile, shutil, urllib.request, re, os, sys, subprocess, ssl
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
DEFAULT_SOURCE='https://raw.githubusercontent.com/sp058107-tech/CityHearts-Studio/main/update.json'
FILES={'studio.py','texture.py','updater.py','Start.bat','Start.ps1','version.json','README.txt'}
def secure_open(url,timeout,*,fresh=False):
 ctx=ssl.create_default_context()
 try:
  import certifi
  ctx.load_verify_locations(cafile=certifi.where())
 except (ImportError,OSError,ssl.SSLError): pass
 request=urllib.request.Request(url,headers={'Cache-Control':'no-cache','Pragma':'no-cache'} if fresh else {})
 return urllib.request.urlopen(request,timeout=timeout,context=ctx)
def ver(s):
 if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?',s): raise ValueError('版本格式錯誤')
 return tuple((list(map(int,s.split('.')))+[0,0])[:3])
def current_version(base):
 value=json.loads((Path(base)/'version.json').read_text(encoding='utf-8-sig'))['version']
 ver(value)
 return value

def version_status(current, offered):
 a,b=ver(current),ver(offered)
 return 'newer' if b>a else ('latest' if b==a else 'older')

def install(base, archive, expected_version=None):
 with zipfile.ZipFile(archive) as z:
  entries={}
  for i in z.infolist():
   if i.is_dir(): continue
   p=Path(i.filename)
   if p.name not in FILES or len(p.parts)>2 or '..' in p.parts or p.is_absolute() or '\\' in i.filename or ':' in i.filename: raise ValueError('不支援的更新檔案：'+i.filename)
   if p.name in entries or i.file_size>20_000_000: raise ValueError('更新包格式錯誤')
   entries[p.name]=i
  if not FILES.issubset(entries): raise ValueError('更新包缺少必要檔案')
  data={n:z.read(i) for n,i in entries.items()}
  new=json.loads(data['version.json'])['version']
  current=current_version(base)
  if expected_version is not None and ver(new)!=ver(expected_version): raise ValueError(f'更新包版本 {new} 與線上公告 {expected_version} 不一致，請稍後重試。')
  relation=version_status(current,new)
  if relation=='latest': return None
  if relation=='older': raise ValueError(f'目前版本 v{current} 比更新包 v{new} 新，不會降級。')
  for n in ('studio.py','texture.py','updater.py'): compile(data[n],n,'exec')
  backup=base/'update_backups'/current; backup.mkdir(parents=True,exist_ok=False)
  for n in FILES:
   if (base/n).exists(): shutil.copy2(base/n,backup/n)
  try:
   for n,b in data.items():
    tmp=base/(n+'.update'); tmp.write_bytes(b); os.replace(tmp,base/n)
  except Exception:
   for n in FILES:
    if (backup/n).exists(): shutil.copy2(backup/n,base/n)
   raise
 return new

def old_backups(base):
 root=base/'update_backups'
 if root.is_symlink() or not root.is_dir() or getattr(root.stat(),'st_file_attributes',0)&1024: return []
 result=[]
 for p in root.iterdir():
  if p.is_symlink() or not p.is_dir() or getattr(p.stat(),'st_file_attributes',0)&1024: continue
  try:
   if ver(p.name)>=ver(current_version(base)): continue
   entries=list(p.iterdir())
   if not entries or any(x.name not in FILES or not x.is_file() or x.is_symlink() or getattr(x.stat(),'st_file_attributes',0)&1024 for x in entries): continue
   if json.loads((p/'version.json').read_text())['version']!=p.name: continue
   result.append(p)
  except (ValueError,OSError,KeyError): continue
 return sorted(result,key=lambda p:ver(p.name))

def clean_backup(base, name):
 matches=[p for p in old_backups(base) if p.name==name]
 if not matches: raise ValueError('不是可安全移除的舊版備份')
 p=matches[0]
 for f in p.iterdir(): f.unlink()
 p.rmdir()

def show(root,base,is_busy):
 if is_busy(): messagebox.showwarning('更新','請等待生成完成'); return
 cfg=base/'update_source.json'
 def source(): return json.loads(cfg.read_text())['url'] if cfg.exists() else DEFAULT_SOURCE
 def configure():
  u=simpledialog.askstring('更新來源','輸入可信任的 HTTPS 版本資訊 JSON 網址',initialvalue=source(),parent=root)
  if u:
   if not u.startswith('https://'): messagebox.showerror('錯誤','必須使用 HTTPS'); return
   cfg.write_text(json.dumps({'url':u}),encoding='utf-8')
 def apply(p, trusted_online=False, expected_version=None):
  if is_busy(): raise ValueError('生成中，不能更新')
  if not trusted_online and not messagebox.askyesno('確認更新','僅安裝你信任的程式更新包。更新完成後將自動重新啟動工作室。繼續？'): return
  new=install(base,p,expected_version=expected_version)
  if new is None:
   messagebox.showinfo('更新',f'目前已是最新版本 v{current_version(base)}，無需重新安裝。',parent=w); return False
  try:
   helper="import os,sys,time,subprocess; time.sleep(2); subprocess.Popen([sys.executable,sys.argv[1]],cwd=sys.argv[2],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))"
   subprocess.Popen([sys.executable,'-c',helper,str(base/'studio.py'),str(base)],cwd=str(base),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
  except OSError as e:
   messagebox.showwarning('更新完成','已更新至 '+new+'，但無法自動重開，請手動開啟 Start.bat。\n'+str(e))
  root.destroy(); return True
 def local():
  p=filedialog.askopenfilename(filetypes=[('更新 ZIP','*.zip')]);
  if p:
   try: apply(p)
   except Exception as e: messagebox.showerror('更新失敗',str(e))
 def online():
  import threading,queue
  if is_busy(): return
  try: u=source()
  except Exception as e: messagebox.showerror('更新失敗',str(e)); return
  progress=tk.Toplevel(w); progress.title('自動更新'); progress.geometry('420x140'); progress.transient(w); progress.grab_set()
  cancel=threading.Event()
  def close_progress():
   cancel.set(); progress.destroy()
  progress.protocol('WM_DELETE_WINDOW',close_progress)
  progress.bind('<Escape>',lambda e:(close_progress(),'break')[1])
  label=ttk.Label(progress,text='檢查版本…'); label.pack(pady=12)
  bar=ttk.Progressbar(progress,maximum=100,mode='indeterminate'); bar.pack(fill='x',padx=20,pady=8); bar.start(12)
  q=queue.Queue()
  ttk.Button(progress,text='取消下載',command=close_progress).pack(pady=3)
  def worker():
   try:
    if not u.startswith('https://'): raise ValueError('更新來源必須為 HTTPS')
    with secure_open(u,15,fresh=True) as response: m=json.loads(response.read(100000))
    current=current_version(base); relation=version_status(current,m['version'])
    if relation!='newer': q.put((relation,(current,m['version']))); return
    if not m['url'].startswith('https://'): raise ValueError('下載網址必須為 HTTPS')
    q.put(('stage','下載 '+m['version']))
    with secure_open(m['url'],30) as response:
     total=int(response.headers.get('Content-Length') or 0); data=bytearray()
     while True:
      if cancel.is_set(): return
      chunk=response.read(65536)
      if not chunk: break
      data.extend(chunk)
      if len(data)>50_000_000: raise ValueError('更新包過大')
      if total>0: q.put(('percent',min(95,95*len(data)/total)))
    if hashlib.sha256(data).hexdigest()!=m['sha256'].lower(): raise ValueError('SHA256 驗證失敗')
    q.put(('ready',(bytes(data),m['version'])))
   except Exception as e: q.put(('error',str(e)))
  def poll():
   if cancel.is_set() or not progress.winfo_exists(): return
   try:
    while True:
     kind,value=q.get_nowait()
     if kind=='stage': label.configure(text=value)
     elif kind=='percent': bar.stop(); bar.configure(mode='determinate',value=value)
     elif kind=='ready':
      progress.protocol('WM_DELETE_WINDOW',lambda:None); progress.bind('<Escape>',lambda e:'break');
      for child in progress.winfo_children():
       if isinstance(child,ttk.Button): child.configure(state='disabled')
      bar.stop(); bar.configure(mode='determinate',value=96); label.configure(text='驗證及安裝，完成後自動重啟…'); progress.update_idletasks()
      try:
       with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'update.zip'; p.write_bytes(value[0]); applied=apply(p,trusted_online=True,expected_version=value[1])
       if not applied: progress.destroy()
      except Exception as e:
       progress.destroy(); messagebox.showerror('更新失敗',str(e),parent=w)
      return
     else:
      bar.stop(); progress.destroy()
      if kind=='latest': messagebox.showinfo('更新',f'目前已是最新版本 v{value[0]}，不需下載。',parent=w)
      elif kind=='older': messagebox.showinfo('更新',f'目前 v{value[0]} 比線上 v{value[1]} 新，不會降級。',parent=w)
      else: messagebox.showerror('更新失敗',value,parent=w)
      return
   except queue.Empty: progress.after(100,poll)
  threading.Thread(target=worker,daemon=True).start(); progress.after(100,poll)
 def cleanup():
  if is_busy(): return
  items=old_backups(base)
  if not items: messagebox.showinfo('移除舊版','沒有可安全移除的舊版程式備份'); return
  names=', '.join(p.name for p in items)
  if not messagebox.askyesno('移除舊版','永久移除以下程式備份：'+names+'\n將無法使用這些備份回復版本。\n人物、照片及設定不會移除。確定？'): return
  try:
   for p in items: clean_backup(base,p.name)
   messagebox.showinfo('完成','已移除舊版程式備份')
  except Exception as e: messagebox.showerror('清理失敗',str(e))
 w=tk.Toplevel(root); w.title('City Hearts 更新中心'); w.geometry('460x350'); w.transient(root)
 w.protocol('WM_DELETE_WINDOW',w.destroy)
 w.bind('<Escape>',lambda e:(w.destroy(),'break')[1])
 ttk.Label(w,text='目前版本 v'+current_version(base)).pack(pady=12)
 for t,f in [('設定線上更新來源',configure),('檢查線上更新',online),('匯入新版 ZIP 更新',local),('移除舊版程式備份',cleanup)]: ttk.Button(w,text=t,command=f).pack(fill='x',padx=25,pady=5)
 ttk.Label(w,text='更新僅替換程式檔案，保留 projects 資料夾。').pack(pady=8)
 ttk.Button(w,text='關閉更新中心',command=w.destroy).pack(pady=4)

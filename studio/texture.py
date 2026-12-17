from pathlib import Path
import numpy as np
import cv2
from PIL import Image, ImageOps

def frontal_projection_ok(points):
    """Conservative five-point symmetry check. Roll is removed before yaw checks."""
    p=np.asarray(points,dtype=float)
    if p.shape!=(5,2) or not np.isfinite(p).all(): return False
    eye=p[1]-p[0]; span=float(np.linalg.norm(eye))
    if span<12: return False
    axis=eye/span; down=np.array([-axis[1],axis[0]])
    center=(p[0]+p[1])/2; mouth=(p[3]+p[4])/2
    # The image's downward axis can be reversed by landmark ordering.
    nose_x=abs(float(np.dot(p[2]-center,axis)))/span
    mouth_x=abs(float(np.dot(mouth-center,axis)))/span
    mouth_width=abs(float(np.dot(p[4]-p[3],axis)))/span
    nose_y=abs(float(np.dot(p[2]-center,down)))/span
    mouth_y=abs(float(np.dot(mouth-center,down)))/span
    return nose_x<=.20 and mouth_x<=.23 and .28<=mouth_width<=1.25 and .20<=nose_y<=.95 and nose_y<mouth_y<=1.45

def bake(mesh, photo, v, f, detector):
    mesh=Path(mesh); k=np.load(mesh.parent/'kpt68.npy').reshape(-1,3)
    if len(k)!=68: raise ValueError('需要 MICA 的 68 點定位資料')
    # MICA landmarks and OBJ must share units; detect common scale mismatch.
    ratio=np.ptp(v,axis=0).max()/max(np.ptp(k,axis=0).max(),1e-9)
    if ratio>100: k=k*1000
    elif ratio<.01: k=k/1000
    rgb=np.array(ImageOps.exif_transpose(Image.open(photo)).convert('RGB'))
    detected=detector.get(cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR))
    if not detected: raise ValueError('找不到照片中的人臉')
    face=max(detected,key=lambda x: (x.bbox[2]-x.bbox[0])*(x.bbox[3]-x.bbox[1]))
    target=np.asarray(face.kps)
    if not frontal_projection_ok(target): raise ValueError('來源照片為偏側臉、遮擋或定位不可靠；已保留 MICA 網格，請使用較正面照片製作貼圖')
    source=np.array([k[36:42].mean(0),k[42:48].mean(0),k[30],k[48],k[54]])
    # Fit weak-perspective camera with 5 landmarks; regularized 2D affine on frontal plane.
    A=np.c_[source[:,:2],np.ones(5)]; coef=np.linalg.lstsq(A,target,rcond=None)[0]
    projected=np.c_[v[:,:2],np.ones(len(v))]@coef
    err=np.sqrt(np.mean((A@coef-target)**2)); span=np.linalg.norm(target[0]-target[1]);
    if err>span*.3: raise ValueError('五官對齊誤差過大，請使用正面照片')
    # Planar UV atlas: front projection and neutral skin for hidden surfaces.
    lo=v[:,:2].min(0); extent=np.maximum(np.ptp(v[:,:2],axis=0),1e-8); uv=(v[:,:2]-lo)/extent
    N=1024; xx,yy=np.meshgrid(np.linspace(0,1,N),np.linspace(1,0,N)); coords=np.stack([xx*extent[0]+lo[0],yy*extent[1]+lo[1],np.ones_like(xx)],-1)@coef
    # Smooth local correction of five landmark residuals in image space.
    residual=target-A@coef
    correction=np.zeros_like(coords); weights=np.zeros(coords.shape[:2])
    sigma=max(float(span)*.22,2.)
    for anchor,delta in zip(A@coef,residual):
        weight=np.exp(-np.sum((coords-anchor)**2,axis=-1)/(2*sigma*sigma))
        correction+=weight[...,None]*delta
        weights+=weight
    coords+=correction/np.maximum(weights[...,None],.35)
    sampled=cv2.remap(rgb,coords[:,:,0].astype('float32'),coords[:,:,1].astype('float32'),cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    # Use dense facial landmarks when available, otherwise projected MICA contour.
    x1,y1,x2,y2=face.bbox; span=max(float(span),1.)
    landmarks=getattr(face,'landmark_3d_68',None)
    pts=np.asarray(landmarks)[:,:2] if landmarks is not None and np.asarray(landmarks).shape[0]==68 else np.c_[k[:,:2],np.ones(68)]@coef
    # Inset jaw contour to avoid hair and earrings; extend brows toward forehead.
    center=target.mean(0); jaw=pts[:17]*.88+center*.12
    brow=pts[17:27].copy(); brow[:,1]-=.06*span
    hull=cv2.convexHull(np.rint(np.vstack([jaw,brow])).astype(np.int32))
    mask=np.zeros(rgb.shape[:2],np.uint8); cv2.fillConvexPoly(mask,hull,255)
    dist=cv2.distanceTransform(mask,cv2.DIST_L2,5)
    alpha_img=np.clip(dist/max(span*.12,2),0,1)
    # Robust skin estimate from central forehead and cheeks, avoiding eyes/lips.
    samples=[]
    for pt in [target[:2].mean(0)+[0,-.38*span],target[2]+[-.25*span,.06*span],target[2]+[.25*span,.06*span]]:
        px,py=np.clip(np.rint(pt).astype(int),[0,0],[rgb.shape[1]-1,rgb.shape[0]-1]); r=max(2,int(span*.07)); samples.append(rgb[max(0,py-r):py+r+1,max(0,px-r):px+r+1].reshape(-1,3))
    skin=np.median(np.concatenate(samples[1:]),axis=0)
    # Reject unusually dark or chromatically different pixels near the face boundary.
    lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB).astype(np.float32)
    sl=cv2.cvtColor(skin.astype(np.uint8).reshape(1,1,3),cv2.COLOR_RGB2LAB).astype(np.float32)[0,0]
    bad=np.maximum(np.clip((sl[0]-lab[:,:,0]-22)/35,0,1),np.clip((np.linalg.norm(lab[:,:,1:]-sl[1:],axis=2)-18)/25,0,1))
    peripheral=np.clip(1-dist/max(span*.35,2),0,1)
    alpha_img*=1-bad*peripheral
    alpha_img=cv2.GaussianBlur(alpha_img.astype(np.float32),(0,0),max(1,span*.025))
    alpha=cv2.remap(alpha_img,coords[:,:,0].astype('float32'),coords[:,:,1].astype('float32'),cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)[...,None]
    atlas=np.clip(sampled*alpha+skin*(1-alpha),0,255).astype('uint8')
    # Back-facing triangles use a separate constant skin UV, avoiding duplicate facial features.
    atlas[:8,:8]=skin; uv=uv*.98+.01; # remap atlas coordinates consistently below
    uv=(uv-.01)/.98
    normal=np.cross(v[f[:,1]]-v[f[:,0]],v[f[:,2]]-v[f[:,0]])
    nose=k[30,2]; frontsign=1 if nose>np.median(v[:,2]) else -1
    front=(normal[:,2]*frontsign>0)&(v[f,2].mean(1)*frontsign>np.median(v[:,2])*frontsign)
    colors=np.tile(skin,(len(f),1)); ij=np.clip(np.rint(uv[f].mean(1)*[N-1,-(N-1)]+[0,N-1]).astype(int),0,N-1); colors[front]=atlas[ij[front,1],ij[front,0]]
    out=mesh.parent/'textured'; out.mkdir(exist_ok=True); Image.fromarray(atlas).save(out/'skin.png'); (out/'skin.mtl').write_text('newmtl skin\nKd 1 1 1\nmap_Kd skin.png\n')
    with (out/'face.obj').open('w') as h:
        h.write('mtllib skin.mtl\nusemtl skin\ns 1\n'); np.savetxt(h,v,fmt='v %.8f %.8f %.8f'); np.savetxt(h,uv,fmt='vt %.8f %.8f'); h.write('vt 0.003 0.997\n')
        for ids,ok in zip(f+1,front): h.write('f '+' '.join(f'{i}/{i if ok else len(v)+1}' for i in ids)+'\n')
    return out/'face.obj',colors,err


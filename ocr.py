"""Local OCR: candidate hypotheses, not automatic identity decisions."""
import re
from core import digits, letter, LETTERS

def parse_boxes(results):
    candidates=[]
    for box,txt,prob in results:
        x=sum(p[0] for p in box)/4; y=sum(p[1] for p in box)/4
        t=digits(txt).upper().replace("ـ","")
        tokens=re.findall(r"[0-9]+|WW|[\u0621-\u064a]+",t)
        for j,token in enumerate(tokens):
            candidates.append((x,y,j,token,float(prob)))
    candidates.sort(key=lambda q:(q[0],q[2]))
    out=[]
    for i,(x,y,j,t,p) in enumerate(candidates):
        l=letter(t)
        if l not in LETTERS[1:]: continue
        for a in candidates[max(0,i-2):i]:
            for b in candidates[i+1:i+3]:
                n,r=a[3],b[3]
                if re.fullmatch(r"[0-9]{1,5}",n) and re.fullmatch(r"[0-9]{1,2}",r) and int(n)>0 and int(r)>0:
                    out.append((n,l,r, min(a[4],p,b[4])))
    if out: return max(out,key=lambda v:v[3])
    nums=[c for c in candidates if re.fullmatch(r"[0-9]{1,5}",c[3])]
    if nums:
        n=max(nums,key=lambda c:(len(c[3]),c[4]))
        return n[3],"","",n[4]*0.5
    return "","","",0.0

def recognize(image,reader):
    import cv2
    import numpy as np
    from PIL import ImageOps
    image=ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((1600,1600))
    gray=cv2.cvtColor(np.array(image),cv2.COLOR_RGB2GRAY)
    # Prefer wide rectangular plate candidates, preserving whole image as fallback.
    edges=cv2.Canny(cv2.bilateralFilter(gray,7,60,60),60,180)
    contours,_=cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    crops=[]
    for c in sorted(contours,key=cv2.contourArea,reverse=True)[:40]:
        x,y,w,h=cv2.boundingRect(c)
        if 2.0<=w/max(h,1)<=7 and w>=90 and h>=20 and w*h>=gray.size*.008 and w*h<gray.size*.85:
            pad=8; crop=gray[max(0,y-pad):y+h+pad,max(0,x-pad):x+w+pad]
            if not any(abs(x-a)<20 and abs(y-b)<20 for a,b,_ in crops): crops.append((x,y,crop))
        if len(crops)==2: break
    variants=[c for _,_,c in crops]+[gray]
    best=("","","",0.0)
    for src in variants:
        if src.shape[1]<650:
            scale=min(3,650/src.shape[1]); src=cv2.resize(src,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
        enhanced=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(8,8)).apply(src)
        for candidate in (enhanced,cv2.adaptiveThreshold(enhanced,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,31,7)):
            result=parse_boxes(reader.readtext(candidate,detail=1,paragraph=False))
            if (bool(result[1] and result[2]),result[3])>(bool(best[1] and best[2]),best[3]): best=result
    return best

import json, os, sys
from rapidocr_onnxruntime import RapidOCR
eng=RapidOCR()
D="/workspace/hl-probe/alerts_out/"
out={}
if os.path.exists("ocr.json"): out=json.load(open("ocr.json"))
for f in [l.strip() for l in open("pngs.txt")]:
    if f in out: continue
    r,_=eng(D+f)
    out[f]=[[b[0][0][0],b[0][0][1],b[0][2][0],b[0][2][1],b[1],float(b[2])] for b in (r or [])]
    json.dump(out,open("ocr.json","w"),ensure_ascii=False)
    print(f,len(out[f]),flush=True)

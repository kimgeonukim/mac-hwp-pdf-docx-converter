import dataclasses, os, sys, copy
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from docconv.model import Paragraph, Table
from docconv.hwp_reader import read_hwp
from docconv.docx_reader import read_docx
from docconv.htmlmap import model_to_html, html_to_model

def norm(doc):
    """같은 서식으로 이어진 run을 합쳐 비교용으로 정규화."""
    d = copy.deepcopy(doc)
    def runs(p):
        out=[]
        for r in p.runs:
            if out and not r.field and not out[-1].field and (out[-1].size,out[-1].bold,out[-1].italic,out[-1].underline,out[-1].color,out[-1].font,out[-1].scale,out[-1].spacing)==(r.size,r.bold,r.italic,r.underline,r.color,r.font,r.scale,r.spacing):
                out[-1].text+=r.text
            else: out.append(r)
        p.runs=out
    def blocks(bl):
        for b in bl:
            if isinstance(b,Paragraph): runs(b)
            else:
                for c in b.cells: blocks(c.blocks)
    blocks(d.blocks); blocks(d.header); blocks(d.footer)
    return d

def cmp(x,y,path,bad):
    if dataclasses.is_dataclass(x):
        for f in dataclasses.fields(x): cmp(getattr(x,f.name),getattr(y,f.name),path+"."+f.name,bad)
    elif isinstance(x,(list,tuple)):
        if len(x)!=len(y): bad.append((path,"len",len(x),len(y))); return
        for i,(p,q) in enumerate(zip(x,y)): cmp(p,q,f"{path}[{i}]",bad)
    elif isinstance(x,float):
        if abs(x-y)>0.02: bad.append((path,round(x,3),round(y,3)))
    elif x!=y: bad.append((path,str(x)[:25],str(y)[:25]))

if __name__=="__main__":
    files=[l.strip() for l in open(sys.argv[1]) if l.strip()]
    tot=0
    for f in files:
        doc=read_hwp(Path(f)) if f.lower().endswith(".hwp") else read_docx(Path(f))
        html=model_to_html(doc); back=html_to_model(doc,html)
        bad=[]; cmp(norm(doc),norm(back),"doc",bad); tot+=len(bad)
        print(f"{os.path.basename(f)[:22]:24s} HTML {len(html)//1024:5d}KB  왕복 불일치 {len(bad)}", bad[:2] if bad else "")
    print("합계:",tot)

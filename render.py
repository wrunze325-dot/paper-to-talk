"""Real presentation export, never synthetic previews."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

def render(deck, out, pages, titles=None):
    deck, out = Path(deck).resolve(), Path(out).resolve()
    if os.environ.get("PAPER_TALK_DISABLE_RENDER")=="1":
        return {"backend":None,"files":[],"issues":["Real renderer intentionally disabled for this run"]}
    pdf=out/"deck.pdf"
    notes=[]
    candidates=[os.environ.get("SOFFICE"),shutil.which("soffice"),shutil.which("libreoffice"),
                r"C:\Program Files\LibreOffice\program\soffice.exe"]
    office=next((p for p in candidates if p and Path(p).is_file()),None)
    if office:
        with tempfile.TemporaryDirectory(prefix="paper-talk-lo-") as profile:
            cmd=[office,"--headless",f"-env:UserInstallation={Path(profile).resolve().as_uri()}",
                 "--convert-to","pdf","--outdir",str(out),str(deck)]
            proc=subprocess.run(cmd,capture_output=True,timeout=180)
            if proc.returncode or not pdf.is_file():
                notes.append(f"LibreOffice export failed ({proc.returncode})")
        backend="LibreOffice"
    elif os.name=="nt" and shutil.which("powershell"):
        env=dict(os.environ,TALK_PPTX=str(deck),TALK_PDF=str(pdf))
        code=r"""
$ErrorActionPreference='Stop'
$app=New-Object -ComObject PowerPoint.Application
$p=$null
try {
 $p=$app.Presentations.Open($env:TALK_PPTX,-1,0,0)
 $p.SaveAs($env:TALK_PDF,32)
} finally {
 if($null -ne $p){ $p.Close(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($p) }
 [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
}
"""
        proc=subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",code],
                           env=env,capture_output=True,timeout=180,
                           creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if proc.returncode or not pdf.is_file():
            notes.append(f"PowerPoint export failed ({proc.returncode})")
        backend="PowerPoint"
    else:
        return {"backend":None,"files":[],"issues":["No real Office renderer available"]}
    if not pdf.is_file() or not pdf.read_bytes()[:8].startswith(b"%PDF"):
        return {"backend":backend,"files":[],"issues":notes+["No valid rendered PDF"]}
    import pymupdf
    previews=[]
    preview=out/"preview"
    preview.mkdir(exist_ok=True)
    with pymupdf.open(pdf) as doc:
        if len(doc)!=pages:
            notes.append(f"Rendered pages {len(doc)} differ from deck pages {pages}; hidden or omitted slide possible")
        rendered=[]
        for i,p in enumerate(doc,1):
            png=preview/f"slide-{i:03d}.png"
            pix=p.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False)
            pix.save(png)
            previews.append(png.relative_to(out).as_posix())
            text=p.get_text("text")
            rendered.append({"page":i,"size_pt":[round(p.rect.width,3),round(p.rect.height,3)],
                             "text":text,"width_px":pix.width,"height_px":pix.height})
            if "\ufffd" in text:
                notes.append(f"Page {i}: replacement character in extracted preview text")
        if titles:
            import re, unicodedata
            def norm(v):
                return "".join(re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",v).casefold()))
            for index,title in titles.items():
                if 1<=index<=len(rendered) and len(norm(title))>3 and norm(title) not in norm(rendered[index-1]["text"]):
                    notes.append(f"Page {index}: full planned title not recovered from rendered PDF; inspect visibly")
    return {"backend":backend,"files":["deck.pdf",*previews],"issues":notes,"pages":rendered}
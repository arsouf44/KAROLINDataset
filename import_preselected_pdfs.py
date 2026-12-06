#!/usr/bin/env python3
"""Download preselected PDF links, publishing only with verifiable redistribution rights."""
import concurrent.futures, hashlib, json, os, re, time, urllib.parse, urllib.request, urllib.error, zipfile
from pathlib import Path
from html.parser import HTMLParser
ROOT=Path("literature")
OUT=ROOT/"pdf"
OUT.mkdir(parents=True,exist_ok=True)
LIC=re.compile(r"https?://(?:www\.)?creativecommons\.org/(?:licenses/(?:by|by-sa|by-nc|by-nc-sa|by-nd|by-nc-nd)/[0-9.]+|publicdomain/(?:zero|mark)/[0-9.]+)",re.I)
def req(url,limit=95*1024*1024):
    r=urllib.request.Request(url,headers={"User-Agent":"Karolin bibliographic import/1.1","Accept":"*/*"})
    with urllib.request.urlopen(r,timeout=22) as f:
        b=f.read(limit+1)
        if len(b)>limit: raise ValueError("size exceeds limit")
        return b,f.geturl(),dict(f.headers)
def license_url(s):
    m=LIC.search(str(s or ""))
    return m.group(0) if m else ""
class Rights(HTMLParser):
    def __init__(self): super().__init__(); self.license=""
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in {"a","link"} and "license" in a.get("rel","").lower().split():
            self.license=self.license or license_url(a.get("href"))
        if tag=="meta" and (a.get("name","").lower() in {"dc.rights","dcterms.license","citation_license","license","dc.rights.uri"} or a.get("property","").lower() in {"dcterms:license","cc:license"}):
            self.license=self.license or license_url(a.get("content"))
def metadata(row):
    u=row["pdf_url"]; landing=row.get("landing_url") or ""; ident=row.get("id","").rsplit("/",1)[-1]
    result=[]
    if ident.startswith("W") and os.getenv("OPENALEX_API_KEY"):
        try:
            d=json.loads(req("https://api.openalex.org/works/"+ident+"?"+urllib.parse.urlencode({"api_key":os.environ["OPENALEX_API_KEY"]}),5*1024*1024)[0])
            for l in d.get("locations",[]):
                if l.get("pdf_url")==u:
                    lic=l.get("license")
                    if lic in {"cc-by","cc-by-sa","cc-by-nc","cc-by-nc-sa","cc-by-nd","cc-by-nc-nd","cc0","public-domain"}:
                        return lic,l.get("landing_page_url") or "", "OpenAlex matching PDF location"
                    landing=landing or l.get("landing_page_url") or ""
        except Exception: pass
    if "journals.openedition.org/" in u and "/pdf/" in u: result.append(u.replace("/pdf/","/"))
    if "hal.science/" in u or "archives-ouvertes.fr/" in u:
        m=re.search(r"(?:halshs|hal|tel|dumas)-\d+(?:v\d+)?",u)
        if m:
            try:
                query={"q":"halId_s:"+m.group(0).split("v")[0],"fl":"licence_s,fileMain_s,uri_s","wt":"json","rows":10}
                d=json.loads(req("https://api.hal.science/search/?"+urllib.parse.urlencode(query),4*1024*1024)[0])
                for doc in d["response"]["docs"]:
                    ls=doc.get("licence_s",[]); fs=doc.get("fileMain_s",[])
                    if isinstance(ls,str): ls=[ls]
                    if isinstance(fs,str): fs=[fs]
                    if u in fs and len(ls)==1 and license_url(ls[0]): return license_url(ls[0]),doc.get("uri_s",""),"HAL exact file licence"
            except Exception: pass
            result.append("https://hal.science/"+m.group(0))
    if "persee.fr/docAsPDF/" in u: result.append(u.replace("/docAsPDF/","/doc/").removesuffix(".pdf"))
    if landing: result.insert(0,landing)
    for page in dict.fromkeys(result):
        try:
            data,final,headers=req(page,3*1024*1024)
            p=Rights(); p.feed(data.decode("utf-8","replace"))
            if p.license: return p.license,final,"explicit article page licence"
        except Exception: pass
    return "",landing,"no verified redistribution licence"
def process(row):
    u=row.get("pdf_url")
    if not u or not u.startswith(("https://","http://")): return dict(row,status="no direct PDF")
    try:
        # Rights checked before retrieving binary for publication.
        if os.getenv("KAROLIN_RIGHTS_DECLARED")=="true":
            lic,landing,evidence="owner-declared written redistribution permission",row.get("landing_url",""),"Repository owner states written permission; not independently verified"
        else:
            lic,landing,evidence=metadata(row)
            if not lic: return dict(row,status="licence unverified",landing_url=landing)
        data,final,headers=req(u)
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-16384:]: raise ValueError("response is not a complete PDF")
        digest=hashlib.sha256(data).hexdigest()
        p=OUT/(digest+".pdf")
        p.write_bytes(data)
        return dict(row,status="downloaded",license=lic,license_evidence=evidence,landing_url=landing,final_url=final,sha256=digest,file=str(p))
    except Exception as e: return dict(row,status="download failed",error=str(e))
def main():
    rows=[]; seen=set()
    for f in sorted(Path("bibliography").glob("references_*.json"),key=lambda p:(0 if "priority" in p.name else 1,p.name)):
        for r in json.loads(f.read_text()):
            k=r.get("pdf_url") or r.get("id") or r.get("title")
            if k not in seen: rows.append(r); seen.add(k)
    print("Preselected references:",len(rows),flush=True)
    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for f in concurrent.futures.as_completed([pool.submit(process,r) for r in rows]):
            r=f.result(); results.append(r)
            if r["status"]=="downloaded": print("PDF:",r["title"],flush=True)
    (ROOT/"preselected_import_manifest.json").write_text(json.dumps(results,ensure_ascii=False,indent=2))
    stats={s:sum(r["status"]==s for r in results) for s in sorted({r["status"] for r in results})}
    print(json.dumps(stats),flush=True)
    with zipfile.ZipFile("karolin-literature.zip","w",zipfile.ZIP_DEFLATED,allowZip64=True) as z:
        for p in ROOT.rglob("*"):
            if p.is_file(): z.write(p,p)
if __name__=="__main__": main()

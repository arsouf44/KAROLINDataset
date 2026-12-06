#!/usr/bin/env python3
"""Collect scholarly PDFs with explicit redistribution licences, preserving provenance."""
import argparse, csv, hashlib, json, os, re, time, urllib.parse, urllib.request, urllib.error, zipfile
from pathlib import Path
from collections import defaultdict

QUERIES = [
"diplomatique royale mérovingienne", "diplomatique royale carolingienne", "chancellerie royale capétienne", "actes royaux premiers Capétiens", "sceaux royaux France Moyen Âge", "sigillographie mérovingienne carolingienne", "monogrammes royaux diplômes", "signes de validation actes royaux", "notes tironiennes diplômes carolingiens", "chancellerie Philippe Auguste Saint Louis", "chancellerie Philippe le Bel Valois", "diplômes royaux faux interpolations", "papyrus parchemin chartes mérovingiennes", "matérialité sceaux cire médiévaux", "Merowinger Urkunden Diplomatik", "Karolinger Königsurkunden Kanzlei", "Karolingische Urkunden Siegel", "mittelalterliche Königsurkunden Monogramm", "Ludwig der Fromme Urkunden", "Karl der Große Urkunden Kanzlei", "Herrscherurkunden Fälschungen Diplomatik", "early medieval royal charters diplomatics", "Carolingian royal diplomas chancery", "Merovingian royal documents seals", "Capetian royal charters chancery", "medieval royal seals France wax", "medieval charter scribes subscriptions authentication", "Carolingian charter forgery diplomatics",
"Marie Adélaïde Nielen", "Robert Henri Bautier chancellerie", "Georges Tessier diplomatique", "Olivier Guyotjeannin actes royaux", "Jean Dufour actes royaux", "Theo Kölzer Urkunden", "Mark Mersiowsky Urkunden", "Olivier Canteaut chancellerie", "Jean Luc Chassel sceaux", "Brigitte Bedos Rezak seals", "Peter Rück Urkunden", "Laurent Morelle diplomatique", "Benoît Michel Tock chartes", "Levi Roach charters", "Philippe Depreux carolingien", "Georges Declercq diplomatics", "Osamu Kano Merovingian charters", "Sébastien Barret diplomatique", "Walter Koch Diplomatik"]
SEEDS = [
("Bautier","La chancellerie et les actes royaux dans les royaumes carolingiens","https://www.mgh-bibliothek.de/dokumente/a/a088259.pdf"),
("Nielen, Charlier, Prévost","Les sceaux des rois chevelus","https://www.academia.edu/12857672/Les_sceaux_des_rois_chevelus_"),
("Mersiowsky","Saint-Martin de Tours et les chancelleries carolingiennes","https://journals.openedition.org/abpo/pdf/1218"),
("Kano","Quelques notes sur la représentativité des actes transmis des Mérovingiens","https://nagoya.repo.nii.ac.jp/record/2004353/files/2-1-05KANO.pdf"),
("Mersiowsky","Gefälscht und doch echt: Das Immunitätsprivileg Kaiser Ludwigs des Frommen für Ellwangen von 814","https://journals.wlb-stuttgart.de/ojs/index.php/zwlg/article/download/14743/14753"),
("Tignolet","La correspondance politique des princesses et des reines carolingiennes","https://hal.science/hal-03080104/file/C.Tignolet-epistolaire-politique.pdf"),
("Morelle","Instrumentation et travail de l'acte","https://journals.openedition.org/medievales/pdf/5537"),
("Jégou, Lamassé","Les actes diplomatiques, instrument d’analyse des réseaux épiscopaux dans le monde franc","https://journals.openedition.org/cem/pdf/18208"),
("Barret","Note bibliographique en diplomatique médiévale","https://shs.hal.science/halshs-03079667/file/Barret_Bulletin-Biblio-Diplomatique_BEC_tapuscrit.pdf"),
("Gallo","Diplomatics: the science of reading medieval documents","https://libri.unimi.it/index.php/milanoup/catalog/download/177/624/1750"),
]
LICENSES={"cc0","cc-by","cc-by-sa","public-domain"}
def get(url,timeout=45,limit=95*1024*1024):
    req=urllib.request.Request(url,headers={"User-Agent":"Karolin bibliography collector/1.0 (research; public licensed sources)","Accept":"*/*"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        data=r.read(limit+1)
        if len(data)>limit: raise ValueError("file exceeds limit")
        return data
def normalise_license(value):
    v=str(value or "").lower().strip()
    if "creativecommons.org/publicdomain/zero/" in v or v in {"cc0","cc0 1.0","cc0-1.0"}: return "cc0"
    if "creativecommons.org/publicdomain/mark/" in v or v=="public-domain": return "public-domain"
    m=re.search(r"creativecommons\.org/licenses/(by(?:-sa|-nc-sa|-nc|-nd|-nc-nd)?)/",v)
    if m: return "cc-"+m.group(1)
    v=re.sub(r"[\s_]+","-",v)
    m=re.fullmatch(r"cc-(by(?:-sa|-nc-sa|-nc|-nd|-nc-nd)?)(?:-\d(?:\.\d)?)?",v)
    return "cc-"+m.group(1) if m else ""
def as_list(v):
    return v if isinstance(v,list) else [v] if v else []
OPENALEX_ENABLED=bool(os.getenv("OPENALEX_API_KEY","").strip())
def search_openalex(q,pages):
    global OPENALEX_ENABLED
    if not OPENALEX_ENABLED: return
    cursor="*"
    for _ in range(pages):
        p={"search":q,"filter":"is_oa:true","per_page":100,"cursor":cursor,"select":"id,doi,display_name,publication_year,authorships,locations,type","api_key":os.environ["OPENALEX_API_KEY"].strip()}
        try: d=json.loads(get("https://api.openalex.org/works?"+urllib.parse.urlencode(p),limit=30*1024*1024))
        except urllib.error.HTTPError as e:
            print("OpenAlex error",e.code,flush=True)
            if e.code in (401,403,409,429):
                OPENALEX_ENABLED=False
                print("OpenAlex disabled for this run; switching to public APIs.",flush=True)
            break
        except Exception as e:
            print("OpenAlex error",type(e).__name__,flush=True); break
        yield from d.get("results",[])
        cursor=d.get("meta",{}).get("next_cursor")
        if not cursor or not d.get("results"): break
        time.sleep(.3)
def search_hal(q,pages):
    for page in range(pages):
        p={"q":q,"fq":"submitType_s:file","rows":100,"start":page*100,"wt":"json","fl":"halId_s,title_s,authFullName_s,producedDateY_i,doiId_s,fileMain_s,licence_s,uri_s,docType_s"}
        try: d=json.loads(get("https://api.hal.science/search/?"+urllib.parse.urlencode(p)))["response"]
        except Exception as e:
            print("HAL error",q,str(e),flush=True); break
        for w in d.get("docs",[]):
            titles=as_list(w.get("title_s")); ids=as_list(w.get("halId_s"))
            if not titles or not ids: continue
            urls=as_list(w.get("fileMain_s")); licences=as_list(w.get("licence_s"))
            yield {"id":"https://hal.science/"+ids[0],"display_name":titles[0],"doi":w.get("doiId_s"),"publication_year":w.get("producedDateY_i"),"authorships":[{"author":{"display_name":a}} for a in as_list(w.get("authFullName_s"))],"locations":[{"pdf_url":u,"license":normalise_license(licences[0]) if len(licences)==1 else "","is_oa":True,"landing_page_url":w.get("uri_s") or "https://hal.science/"+ids[0]} for u in urls],"type":"article"}
        if len(d.get("docs",[]))<100: break
        time.sleep(.3)
def search_crossref(q,pages):
    cursor="*"
    for _ in range(pages):
        p={"query.bibliographic":q,"rows":100,"cursor":cursor,"filter":"has-full-text:true,has-license:true"}
        try: d=json.loads(get("https://api.crossref.org/works?"+urllib.parse.urlencode(p)))["message"]
        except Exception as e:
            print("Crossref error",q,str(e),flush=True); break
        for w in d.get("items",[]):
            title=as_list(w.get("title")); doi=w.get("DOI")
            if not title or not doi: continue
            loc=[]
            for l in w.get("link",[]):
                if l.get("content-type","").lower()!="application/pdf": continue
                version=l.get("content-version")
                if not version: continue
                for lic in w.get("license",[]):
                    if lic.get("content-version")!=version: continue
                    if lic.get("delay-in-days",0)>0:
                        start=lic.get("start",{}).get("timestamp")
                        if start is None or start>time.time()*1000: continue
                    normalized=normalise_license(lic.get("URL"))
                    if normalized in LICENSES: loc.append({"pdf_url":l.get("URL"),"license":normalized,"is_oa":True,"landing_page_url":"https://doi.org/"+doi})
            year=(w.get("published",{}).get("date-parts") or [[None]])[0][0]
            key="CR"+hashlib.sha256(doi.lower().encode()).hexdigest()[:24]
            yield {"id":"https://doi.org/"+key,"doi":doi,"display_name":title[0],"publication_year":year,"authorships":[{"author":{"display_name":" ".join(filter(None,[a.get("given"),a.get("family")]))}} for a in w.get("author",[])],"locations":loc,"type":w.get("type")}
        if len(d.get("items",[]))<100: break
        cursor=d.get("next-cursor")
        if not cursor: break
        time.sleep(.5)
def search(q,pages):
    yield from search_openalex(q,pages)
    yield from search_hal(q,pages)
    yield from search_crossref(q,pages)
def rank(w,q):
    t=(w.get("display_name") or "").lower()
    if not t or w.get("type") in {"review","editorial","paratext","erratum","letter"}: return -1
    if re.search(r"^\s*(compte rendu|recension|book review|literatur|notizen|bibliographie)",t): return -1
    a=" ".join(x.get("author",{}).get("display_name","") for x in w.get("authorships",[])).lower()
    topic=r"diplomat|chanceller|chancer|kanzlei|charte|charter|urkunden|diplôme|sceau|seal|siegel|monogram|papyrus|parchemin|pergament|tiron|écrit documentaire|schrift|souscription|scrib|forger|fälsch"
    period=r"méroving|meroving|merowing|caroling|karoling|capéti|capetian|valois|mittelalter|medieval|médiéval|mittelalter|royal|könig|herrscher|frank"
    score=0
    if re.search(topic,t): score+=5
    if re.search(period,t): score+=4
    if re.search(r"nielen|bautier|tessier|guyotjeannin|kölzer|mersiowsky|canteaut|chassel|bedos.rezak|morelle|roach|tock|declercq|rück|depreux|kano|barret",a): score+=4
    return score
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--target",type=int,default=2500)
    ap.add_argument("--pages-per-query",type=int,default=3)
    ap.add_argument("--root",default="literature")
    ap.add_argument("--zip",default="")
    args=ap.parse_args()
    root=Path(args.root); pdfs=root/"pdf"; pdfs.mkdir(parents=True,exist_ok=True)
    records={}; failures=[]; seeds=[]
    for a,t,u in SEEDS: seeds.append({"authors":a,"title":t,"url":u,"status":"manual licence verification required"})
    (root/"priority_sources.json").write_text(json.dumps(seeds,ensure_ascii=False,indent=2),encoding="utf-8")
    for q in QUERIES:
        print("Search:",q,flush=True)
        for w in search(q,args.pages_per_query):
            score=rank(w,q)
            if score<5: continue
            key=str(w.get("doi") or w["id"]).lower().removeprefix("https://doi.org/")
            if key in records:
                old_score,old=records[key]
                w["locations"]=old.get("locations",[])+w.get("locations",[])
                score=max(score,old_score)
                records[key]=(score,w)
                continue
            if key not in records: records[key]=(score,w)
            elif score>records[key][0]: records[key]=(score,w)
    ordered=sorted(records.values(),key=lambda x:(-x[0],x[1]["id"]))
    manifest=[]; seen=set(); count=0
    for score,w in ordered:
        if count>=args.target: break
        key=w["id"].rsplit("/",1)[-1]
        authors="; ".join(a["author"].get("display_name","") for a in w.get("authorships",[]))
        row={"id":key,"title":w.get("display_name",""),"authors":authors,"year":w.get("publication_year"),"doi":w.get("doi"),"score":score,"status":"no explicitly redistributable PDF","license":"","pdf_url":"","landing_url":"","file":"","sha256":""}
        for loc in w.get("locations",[]):
            u=loc.get("pdf_url"); licence=normalise_license(loc.get("license"))
            if not u: continue
            if not row["pdf_url"]: row.update(pdf_url=u,license=licence,landing_url=loc.get("landing_page_url") or "")
            if licence not in LICENSES or not loc.get("is_oa"): continue
            if not u.startswith(("https://","http://")): continue
            row.update(pdf_url=u,license=licence,landing_url=loc.get("landing_page_url") or "")
            p=pdfs/(key+".pdf")
            try:
                data=p.read_bytes() if p.exists() else get(u)
                if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-8192:]: raise ValueError("invalid or incomplete PDF")
                h=hashlib.sha256(data).hexdigest()
                if h in seen: row["status"]="duplicate PDF"; break
                p.write_bytes(data); seen.add(h); count+=1
                row.update(status="downloaded",file=str(p.relative_to(root)),sha256=h)
                print("PDF",count,key,flush=True); break
            except Exception as e:
                row["status"]="download failed"; failures.append({"id":key,"url":u,"error":str(e)})
        manifest.append(row)
        if len(manifest)%50==0:
            (root/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    (root/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    (root/"failures.json").write_text(json.dumps(failures,ensure_ascii=False,indent=2),encoding="utf-8")
    (root/"summary.json").write_text(json.dumps({"target":args.target,"candidates":len(ordered),"downloaded":count,"failed_attempts":len(failures),"target_reached":count>=args.target},indent=2),encoding="utf-8")
    if manifest:
        with (root/"manifest.csv").open("w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=list(manifest[0])); writer.writeheader(); writer.writerows(manifest)
    if args.zip:
        with zipfile.ZipFile(args.zip,"w",compression=zipfile.ZIP_DEFLATED,allowZip64=True) as z:
            for p in root.rglob("*"):
                if p.is_file(): z.write(p,p.relative_to(root.parent))
    print("Downloaded:",count,"Target:",args.target,flush=True)
    if count==0: raise SystemExit("No validated PDFs downloaded; see manifest and failures.")
if __name__=="__main__": main()

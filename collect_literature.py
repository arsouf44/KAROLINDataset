#!/usr/bin/env python3
"""Collect scholarly PDFs with explicit redistribution licences, preserving provenance."""
import argparse, csv, hashlib, json, os, re, time, urllib.parse, urllib.request, zipfile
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
def search(q,pages):
    cursor="*"
    for _ in range(pages):
        p={"search":q,"filter":"is_oa:true","per_page":100,"cursor":cursor,"select":"id,doi,display_name,publication_year,authorships,locations,type"}
        if os.getenv("OPENALEX_API_KEY"): p["api_key"]=os.environ["OPENALEX_API_KEY"]
        try: d=json.loads(get("https://api.openalex.org/works?"+urllib.parse.urlencode(p),limit=30*1024*1024))
        except Exception as e:
            print("Search error",q,str(e),flush=True); break
        for w in d.get("results",[]): yield w
        cursor=d.get("meta",{}).get("next_cursor")
        if not cursor or not d.get("results"): break
        time.sleep(.2)
def rank(w,q):
    t=(w.get("display_name") or "").lower()
    if not t or w.get("type") in {"review","editorial","paratext","erratum","letter"}: return -1
    if re.search(r"^\\s*(compte rendu|recension|book review|literatur|notizen|bibliographie)",t): return -1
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
            key=w["id"]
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
            u=loc.get("pdf_url"); licence=(loc.get("license") or "").lower()
            if not u or licence not in LICENSES or not loc.get("is_oa"): continue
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
if __name__=="__main__": main()

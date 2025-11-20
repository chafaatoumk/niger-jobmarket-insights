# filename: nigeremploi_file_scraper.py
"""
Scraper NigerEmploi - version « tout fichier »
- Sorties: data/nigeremploi_offres.jsonl (append en continu) + data/nigeremploi_offres.csv (à la fin)
- Reprise: data/seen_ids.txt garde la liste des annonces déjà collectées
- Aucun usage de base de données
"""

import re
import os
import csv
import json
import time
import logging
from pathlib import Path
from urllib.parse import urljoin, urlparse
import urllib.robotparser as robotparser

import requests
from bs4 import BeautifulSoup

# ----------------- CONFIG -----------------
BASE = "https://www.nigeremploi.com"
LIST_URL = f"{BASE}/emplois-annonces.html"
UA = "Mozilla/5.0 (compatible; NigerEmploiFileBot/1.0; +https://example.com/contact)"
TIMEOUT = 25
DELAY = 1.2     # respect du site
MAX_ADS = None  # p.ex. 200 pour limiter, ou None pour tout

OUT_DIR = Path("data")
OUT_DIR.mkdir(parents=True, exist_ok=True)
JSONL_PATH = OUT_DIR / "nigeremploi_offres.jsonl"
CSV_PATH   = OUT_DIR / "nigeremploi_offres.csv"
SEEN_PATH  = OUT_DIR / "seen_ids.txt"

DETAIL_URL_RE = re.compile(r"(?:/)?annonce-details-(?P<id>\d+)\.html$")
PUB_RE = re.compile(
    r"Numéro:\s*(?P<num>\d+)\s+Date de publication:\s*(?P<pub>\d{2}-\d{2}-\d{4}).*?Mise à jour:\s*(?P<upd>\d{2}-\d{2}-\d{4})",
    re.S,
)
DEADLINE_RE = re.compile(r"Date limite\s*:\s*(?P<dl>.+)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


# ----------------- HELPERS -----------------
def can_fetch(url, user_agent=UA):
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = robotparser.RobotFileParser()
    try:
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(user_agent, url)
    except Exception:
        # si robots.txt inaccessible, on reste prudent
        return True

def soup_get(url):
    resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")

def load_seen():
    if not SEEN_PATH.exists():
        return set()
    with open(SEEN_PATH, "r", encoding="utf-8") as f:
        return {line.strip() for line in f if line.strip()}

def save_seen(seen_ids):
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        for i in sorted(seen_ids):
            f.write(f"{i}\n")

def append_jsonl(record, path=JSONL_PATH):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ----------------- COLLECTE LISTE -----------------
def collect_ad_urls():
    if not can_fetch(LIST_URL):
        logging.error("Accès interdit par robots.txt à la page liste.")
        return []

    soup = soup_get(LIST_URL)
    hrefs = []
    for a in soup.find_all("a", href=True):
        m = DETAIL_URL_RE.search(a["href"].strip())
        if m:
            hrefs.append((m.group("id"), urljoin(BASE, a["href"].strip())))

    # unique par id
    uniq = {}
    for ad_id, url in hrefs:
        uniq[ad_id] = url
    urls = [(ad_id, uniq[ad_id]) for ad_id in sorted(uniq.keys(), key=int)]
    if MAX_ADS:
        urls = urls[:MAX_ADS]

    logging.info(f"{len(urls)} annonce(s) détectée(s) sur la page liste.")
    return urls


# ----------------- PARSING FICHE -----------------
def parse_detail(url):
    if not can_fetch(url):
        logging.warning(f"Bloqué par robots.txt: {url}")
        return None

    soup = soup_get(url)
    h1 = soup.find("h1")
    title = h1.get_text(strip=True) if h1 else ""

    # Aggréger le texte après le H1 (zone principale)
    text_after_h1 = []
    anchors_after_h1 = []
    end_markers = ("Du même recruteur", "Les annonces par secteur", "De même Catégorie")
    if h1:
        for sib in h1.next_siblings:
            # texte
            if getattr(sib, "get_text", None):
                t = sib.get_text(" ", strip=True)
                if any(m in t for m in end_markers):
                    break
                if t:
                    text_after_h1.append(t)
            # liens
            if getattr(sib, "find_all", None):
                for a in sib.find_all("a", href=True):
                    anchors_after_h1.append(a.get_text(strip=True))

    joined = "  ".join(text_after_h1)

    # Numéro / dates
    numero = date_pub = date_upd = ""
    m = PUB_RE.search(joined)
    if m:
        numero = m.group("num")
        date_pub = m.group("pub")
        date_upd = m.group("upd")

    # Date limite
    date_limite = ""
    m2 = DEADLINE_RE.search(joined)
    if m2:
        date_limite = m2.group("dl").strip()

    # Emails
    emails = sorted(set(EMAIL_RE.findall(joined)))

    # Heuristique liens (employeur, secteur, puis autres)
    employer = anchors_after_h1[0] if len(anchors_after_h1) >= 1 else ""
    secteur  = anchors_after_h1[1] if len(anchors_after_h1) >= 2 else ""
    rest = anchors_after_h1[2:] if len(anchors_after_h1) > 2 else []

    def pick_first(pred):
        for x in rest:
            if pred(x):
                return x
        return ""

    type_contrat = pick_first(lambda x: any(k in x.lower() for k in ["cdd", "cdi", "durée déterminée", "durée indéterminée", "consultation", "stage", "intérim", "appel d'offre"]))
    lieu         = pick_first(lambda x: any(v in x for v in ["Niamey","Maradi","Zinder","Tahoua","Agadez","Dosso","Tillaberi","Téra","Niger","Abidjan"]))
    diplome      = pick_first(lambda x: any(k in x for k in ["BAC+","BTS","Master","Licence","Maîtrise","DESS","Diplôme","Ingéniorat"]))
    categorie    = pick_first(lambda x: any(k in x for k in ["Administration","Informatique","Comptabilité","Logistique","Communication","Humanitaire","Sciences","Social","Formation"]))
    experience   = pick_first(lambda x: re.search(r"\b\d+\s*an", x.lower()))
    langue       = pick_first(lambda x: any(k in x for k in ["Français","Anglais","English"]))

    # Corps lisible
    body = joined
    body = PUB_RE.sub("", body)
    body = re.sub(r"\s{2,}", " ", body).strip()

    return {
        "url": url,
        "numero": numero,
        "titre": title,
        "employeur": employer,
        "secteur": secteur,
        "type_contrat": type_contrat,
        "lieu": lieu,
        "diplome": diplome,
        "categorie": categorie,
        "experience": experience,
        "langue": langue,
        "date_publication": date_pub,
        "date_mise_a_jour": date_upd,
        "date_limite": date_limite,
        "emails": emails,
        "texte_integral": body,
    }


# ----------------- PIPELINE FICHIERS -----------------
def main():
    seen = load_seen()
    urls = collect_ad_urls()

    written = 0
    for ad_id, url in urls:
        if ad_id in seen:
            continue
        try:
            data = parse_detail(url)
            if not data:
                continue
            append_jsonl(data)     # écrire immédiatement (sécurisé)
            seen.add(ad_id)        # marquer comme vu
            written += 1
            logging.info(f"+ écrit: {ad_id} ({data.get('titre','')[:60]}...)")
        except Exception as e:
            logging.warning(f"Erreur {url}: {e}")
        time.sleep(DELAY)

    # sauvegarde de l'état (toujours)
    save_seen(seen)

    # produire un CSV à partir du JSONL
    if JSONL_PATH.exists():
        rows = []
        with open(JSONL_PATH, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

        cols = ["url","numero","titre","employeur","secteur","type_contrat","lieu","diplome",
                "categorie","experience","langue","date_publication","date_mise_a_jour",
                "date_limite","emails","texte_integral"]

        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r in rows:
                r = r.copy()
                if isinstance(r.get("emails"), list):
                    r["emails"] = ", ".join(r["emails"])
                w.writerow({k: r.get(k, "") for k in cols})

    logging.info(f"Fini. Nouvelles annonces écrites: {written}. JSONL: {JSONL_PATH}, CSV: {CSV_PATH}, SEEN: {SEEN_PATH}")

if __name__ == "__main__":
    main()
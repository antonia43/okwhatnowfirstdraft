"""Collect and re-check the degree descriptions in data/degree_info.json.

Each university publishes its degree pages in its own way, so there is one collector per school group:

  uporto    discovers the courses from the U.Porto course list, scrapes each page, and links it to the DGES row
            of the same school and course name.
  nova-fct  discovers the 22 licenciaturas from the NOVA FCT course list and scrapes each page.
  ulisboa   the ULisboa portal has no list a script can read, so it starts from the course pages already stored
            in data/degree_info.json (the stored source_url list) and re-reads each one.

Usage (from the careercorner2 folder; needs `pip install requests beautifulsoup4 pandas`):

  python scripts/build_degree_info.py verify uporto      # compare stored text with the live pages, change nothing
  python scripts/build_degree_info.py verify nova-fct
  python scripts/build_degree_info.py verify ulisboa
  python scripts/build_degree_info.py refresh uporto     # re-scrape and rewrite that school's records in the JSON

`verify` is the repeatable accuracy check: it prints how many stored pages still match the live page word for
word (ignoring spaces) and lists the ones that do not. Only public pages are read, one request every 0.3 s.
"""
import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "data" / "degree_info.json"
CSV_PATH = ROOT / "data" / "universities_2026_1f.csv"

UP_BASE = "https://www.up.pt"
UP_LIST = "/portal/pt/estudar/licenciaturas-e-mestrados-integrados/oferta-formativa/"
NOVA_LIST = "https://www.fct.unl.pt/ensino/licenciaturas"
HOSTS = {"uporto": "www.up.pt", "nova-fct": "www.fct.unl.pt", "ulisboa": "www.ulisboa.pt"}

session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 (student project: Okay, now what?)"


def get_html(url, tries=4):
    """A page's HTML, retrying a few times (some servers answer 503 now and then)."""
    for i in range(tries):
        resp = session.get(url, timeout=40)
        if resp.status_code == 200:
            return resp.text
        time.sleep(3)
    raise RuntimeError(f"{url}: HTTP {resp.status_code}")


def page_text(html):
    """The visible text of a page, one line per element, without scripts and menus."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()
    return re.sub(r"\n\s*\n+", "\n", soup.get_text("\n")).strip()


def lines_of(text):
    return [re.sub(r"[ \t\u00a0\u00ad]+", " ", l).strip() for l in text.split("\n") if l.strip()]


def key(text):
    """Lower case, no accents, single spaces: for comparing names."""
    text = unicodedata.normalize("NFD", str(text).lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text).split())


def squash(text):
    """For comparing texts: no spaces, no soft hyphens, no question marks (NOVA FCT's heading "Porquê esta
    licenciatura?" was stored without its "?"), same unicode form."""
    return re.sub(r"[\s?]+", "", unicodedata.normalize("NFKC", text).replace("\u00ad", "")).lower()


# ---------------------------------------------------------------- collectors
def parse_uporto_page(html, url):
    lines = lines_of(page_text(html))
    start = next((i for i, l in enumerate(lines) if re.match(r"(Licenciatura|Mestrado Integrado) em ", l)), None)
    if start is None or "Onde" not in lines[start:]:
        return None
    end = lines.index("Onde", start)
    school = lines[end + 1]
    body = [l for l in lines[start + 1:end] if l != "Entidades Financiadoras"]
    degree = re.match(r"(Licenciatura|Mestrado Integrado) em\s+(.+)", lines[start])
    if len(" ".join(body)) < 200:  # a page with a title and no description: nothing to store
        return None
    return {"title": degree.group(2).strip(), "school": school, "campus": "", "source_url": url, "school_link": url,
            "text": "Objetivos\n" + "\n".join(body)}


def collect_uporto():
    listing = get_html(UP_BASE + UP_LIST)
    paths = sorted({UP_LIST + m + "/" for m in re.findall(r"oferta-formativa/([a-z]+/\d+)", listing)})
    records = []
    for path in paths:
        record = parse_uporto_page(get_html(UP_BASE + path), UP_BASE + path)
        if record:
            records.append(record)
        time.sleep(0.3)
    return records


def collect_nova_fct():
    listing = get_html(NOVA_LIST)
    paths = sorted(set(re.findall(r"/ensino/curso/licenciatura[a-z0-9\-]*", listing)))
    records = []
    for path in paths:
        url = "https://www.fct.unl.pt" + path
        record = parse_nova_page(get_html(url), url)
        if record:
            records.append(record)
        time.sleep(0.3)
    return records


def parse_nova_page(html, url):
    lines = lines_of(page_text(html))
    if "Ingresso" not in lines:
        return None
    end = lines.index("Ingresso")
    heading = next((i for i in range(end - 1, -1, -1) if re.match(r"Licenciatura em ", lines[i])), None)
    if heading is None:
        return None
    title = re.sub(r"^Licenciatura em ", "", lines[heading]).strip()
    body = lines[heading + 1:end]
    # The admissions box (vacancies, exams, coordinator) is left out: the exams and cut-offs come from DGES.
    box = next((i for i, l in enumerate(body) if l.startswith(("Candidaturas", "Vagas"))), None)
    if box is not None:
        coordinator = next((i for i in range(box, len(body)) if body[i].startswith("Coordenador")), box)
        last = coordinator + 1  # the coordinator's name, then sometimes an e-mail address
        if last + 1 < len(body) and "@" in body[last + 1]:
            last += 1
        body = body[:box] + body[last + 1:]
    return {"title": title, "school": "NOVA FCT - Faculdade de Ciências e Tecnologia", "campus": "Caparica",
            "source_url": url, "school_link": url, "text": "\n".join(body)}


def parse_ulisboa_page(html, url):
    lines = lines_of(page_text(html))
    starts = [i for i, l in enumerate(lines) if l in ("Objetivos", "Saídas Profissionais")]
    if not starts:
        return None
    start = starts[0]
    # the description ends at the link to the school's own page, or at the admissions section when there is none
    end = next((i for i in range(start, len(lines))
                if lines[i] == "Página de detalhe" or lines[i].startswith("Concurso")), None)
    if end is None:
        return None
    # the page starts: "<title> | ULisboa", a skip-to-content link, the title again, the school, then the campus
    return {"title": lines[0].split(" | ")[0], "school": lines[3], "text": "\n".join(lines[start:end]), "source_url": url}


def collect_ulisboa(stored):
    records = []
    for old in stored:
        record = parse_ulisboa_page(get_html(old["source_url"]), old["source_url"])
        if record:
            records.append(record)
        time.sleep(0.3)
    return records


# ---------------------------------------------------------------- verify and refresh
def load():
    return json.loads(JSON_PATH.read_text(encoding="utf-8"))


def stored_for(data, group):
    return [r for r in data["records"] if HOSTS[group] in r["source_url"]]


def verify(group):
    data = load()
    stored = stored_for(data, group)
    if group == "uporto":
        live = {r["source_url"]: r for r in collect_uporto()}
    elif group == "nova-fct":
        live = {r["source_url"]: r for r in collect_nova_fct()}
    else:
        live = {r["source_url"]: r for r in collect_ulisboa(stored)}
    same, different, gone = 0, [], []
    for old in stored:
        new = live.get(old["source_url"])
        if new is None:
            gone.append(old["title"])
        elif (squash(new["text"]) == squash(old["text"]) and key(new["title"]) == key(old["title"])
              and key(new["school"]) == key(old["school"])):
            same += 1
        else:
            different.append(old["title"])
    new_pages = sorted(set(live) - {r["source_url"] for r in stored})
    print(f"{group}: {len(stored)} stored pages | identical to the live page: {same} | changed: {len(different)} | "
          f"not found or without description now: {len(gone)} | live pages not stored: {len(new_pages)}")
    for label, items in (("changed", different), ("gone", gone), ("not stored", new_pages)):
        for item in items:
            print(f"   {label}: {item}")
    return not different and not gone


def uporto_index_keys(record, up_rows):
    """The DGES (course_code, institution_name) pairs this page describes: same school and same course name."""
    aliases = {"faculdade de arquitectura": "faculdade de arquitetura",
               "faculdade de ciencias da nutricao e alimentacao": "faculdade de ciencias da nutricao e da alimentacao"}
    school = aliases.get(key(record["school"]), key(record["school"]))
    rows = up_rows[(up_rows["inst"].map(key) == school) & (up_rows["course_name"].map(key) == key(record["title"]))]
    return [(str(r.course_code).strip(), r.institution_name) for r in rows.itertuples()]


def refresh(group):
    data = load()
    stored = stored_for(data, group)
    old_pid_of = {r["source_url"]: r["pid"] for r in stored}
    old_keys = {}  # for nova-fct and ulisboa the DGES links already in the index are kept
    for k, pid in data["index"].items():
        old_keys.setdefault(pid, []).append(k)
    if group == "uporto":
        new = collect_uporto()
    elif group == "nova-fct":
        new = collect_nova_fct()
    else:
        new = collect_ulisboa(stored)
    if group == "ulisboa":  # keep campus and school_link, which are not on the portal page
        by_url = {r["source_url"]: r for r in stored}
        for r in new:
            r["campus"] = by_url[r["source_url"]].get("campus", "")
            r["school_link"] = by_url[r["source_url"]].get("school_link", r["source_url"])
    keep = [r for r in data["records"] if HOSTS[group] not in r["source_url"]]
    records, remap = [], {}
    for r in keep:
        remap[r["pid"]] = len(records)
        records.append({**r, "pid": len(records)})
    index = {k: remap[pid] for k, pid in data["index"].items() if pid in remap}
    up_rows = None
    if group == "uporto":
        u = pd.read_csv(CSV_PATH)
        up_rows = u[u["institution_name"].str.startswith("Universidade do Porto")].copy()
        up_rows["inst"] = up_rows["institution_name"].str.replace("Universidade do Porto - ", "", regex=False)
    for r in new:
        pid = len(records)
        records.append({"pid": pid, "title": r["title"], "school": r["school"], "campus": r.get("campus", ""),
                        "source_url": r["source_url"], "school_link": r.get("school_link", r["source_url"]),
                        "text": r["text"]})
        if group == "uporto":
            for code, inst in uporto_index_keys(r, up_rows):
                index[f"{code}|{inst}"] = pid
        else:
            for k in old_keys.get(old_pid_of.get(r["source_url"]), []):
                index[k] = pid
    data["records"], data["index"] = records, index
    JSON_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"{group}: wrote {len(new)} records; file now has {len(records)} records and {len(index)} index entries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["verify", "refresh"])
    parser.add_argument("group", choices=list(HOSTS))
    args = parser.parse_args()
    ok = verify(args.group) if args.action == "verify" else refresh(args.group) or True
    sys.exit(0 if ok else 1)

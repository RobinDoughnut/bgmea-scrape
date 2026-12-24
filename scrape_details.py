"""Scrape every member's details page (from bgmea_members.csv) using Crawl4AI.

Outputs:
    bgmea_member_details.csv  - one row per member, all fields flattened
    bgmea_directors.csv       - one row per director (position, name, mobile, email)
    details_raw.jsonl         - progress file; lets an interrupted run resume

Usage:
    source .venv/bin/activate
    python scrape_details.py             # all members (resumes if interrupted)
    python scrape_details.py --limit 5   # only first 5 not-yet-done members (test)
    python scrape_details.py --csv-only  # rebuild CSVs from details_raw.jsonl
"""
import argparse
import asyncio
import csv
import json
import os
import random
import re

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig

MEMBERS_CSV = "bgmea_members.csv"
RAW = "details_raw.jsonl"
OUT = "bgmea_member_details.csv"
DIRECTORS_OUT = "bgmea_directors.csv"
CONCURRENCY = 4
DELAY = (0.5, 1.5)

FIELDS = [
    "member_id", "company_name", "bgmea_reg_no", "epb_reg_no",
    "contact_name", "contact_designation", "contact_phone", "contact_email",
    "mailing_address", "mailing_phone", "mailing_fax", "mailing_email",
    "factory_address", "factory_phone", "factory_fax", "factory_email",
    "website", "date_of_establishment", "factory_type",
    "employees_management", "employees_male", "employees_female",
    "no_of_machines", "production_capacity_yearly_dozen",
    "cert_iso", "cert_srm", "cert_sa", "cert_others",
    "principal_exportable_products", "annual_turnover",
    "director_count", "directors", "details_url",
]
DIRECTOR_FIELDS = ["member_id", "company_name", "bgmea_reg_no", "position", "name", "mobile", "email"]


def txt(el, sep=" "):
    return re.sub(r"\s+", " ", el.get_text(sep, strip=True)).strip() if el else ""


def blank_zero(v):
    return "" if v.strip() in ("0", "") else v.strip()


def label(th):
    return txt(th).rstrip(":").lower()


def body_rows(table):
    tb = table.find("tbody") or table
    return [[txt(td) for td in tr.find_all("td", recursive=False)] for tr in tb.find_all("tr", recursive=False)]


def parse_detail(html, member_id, url):
    soup = BeautifulSoup(html, "html.parser")
    d = {k: "" for k in FIELDS}
    d["member_id"], d["details_url"] = member_id, url
    title = txt(soup.title)
    d["company_name"] = re.sub(r"^BGMEA \| Member Details\s*", "", title)
    directors = []

    # --- Company info tab
    ci = soup.select_one("#company_info")
    if ci:
        outer = ci.find("table")
        for tr in (outer.find("tbody") or outer).find_all("tr", recursive=False):
            th, td = tr.find("th"), tr.find("td")
            key = label(th)
            if key.startswith("bgmea reg"):
                d["bgmea_reg_no"] = txt(td)
            elif key.startswith("epb reg"):
                d["epb_reg_no"] = blank_zero(txt(td))
            elif key.startswith("director") and td and td.find("table"):
                for r in body_rows(td.find("table")):
                    r += [""] * (4 - len(r))
                    if any(r[:4]):
                        directors.append(dict(zip(["position", "name", "mobile", "email"], r[:4])))

    # --- Address tab
    ai = soup.select_one("#address_info")
    if ai:
        section = "contact"
        for tr in ai.find_all("tr"):
            th, td = tr.find("th"), tr.find("td")
            if not td:
                continue
            key = label(th)
            if key == "contact person":
                section = "contact"
            elif key.startswith("mail"):
                section = "mailing"
                d["mailing_address"] = txt(td, sep=", ")
                continue
            elif key.startswith("factory"):
                section = "factory"
                d["factory_address"] = txt(td, sep=", ")
                continue

            if section == "contact":
                strong = td.find("strong")
                sub = txt(strong).rstrip(":").lower() if strong else ""
                if strong:
                    strong.extract()
                val = txt(td)
                if sub in ("name", "designation", "phone", "email"):
                    d[f"contact_{sub}"] = blank_zero(val) if sub == "phone" else val
            elif key in ("phone", "fax", "email"):
                val = txt(td)
                d[f"{section}_{key}"] = blank_zero(val) if key in ("phone", "fax") else val

    # --- Final info tab
    fi = soup.select_one("#final_info")
    if fi:
        outer = fi.find("table")
        for tr in (outer.find("tbody") or outer).find_all("tr", recursive=False):
            th, td = tr.find("th"), tr.find("td")
            if not td:
                continue
            key = label(th)
            inner = td.find("table")
            if key == "website":
                a = td.find("a")
                d["website"] = txt(a) or (a.get("href", "") if a else "") or txt(td)
            elif key.startswith("date of est"):
                d["date_of_establishment"] = txt(td)
            elif key.startswith("factory type") and inner:
                d["factory_type"] = "; ".join(
                    f"{r[0]} (priority {r[1]})" if len(r) > 1 and r[1] else r[0]
                    for r in body_rows(inner) if r and r[0])
            elif key.startswith("no. of employees") and inner:
                r = (body_rows(inner) or [[]])[0] + ["", "", ""]
                d["employees_management"], d["employees_male"], d["employees_female"] = r[:3]
            elif key.startswith("no of machines"):
                d["no_of_machines"] = txt(td)
            elif key.startswith("production capacity"):
                d["production_capacity_yearly_dozen"] = txt(td)
            elif key.startswith("certification") and inner:
                vals = [[], [], [], []]
                for r in body_rows(inner):
                    for i, v in enumerate(r[:4]):
                        if v:
                            vals[i].append(v)
                d["cert_iso"], d["cert_srm"], d["cert_sa"], d["cert_others"] = ("; ".join(v) for v in vals)
            elif key.startswith("principal exportable"):
                parts = [p.strip() for p in txt(td).split(",")]
                d["principal_exportable_products"] = ", ".join(p for p in parts if p)
            elif key.startswith("annual turnover") and inner:
                d["annual_turnover"] = "; ".join(
                    f"{r[0]}: {r[1]}" for r in body_rows(inner) if len(r) > 1 and (r[0] or r[1]))

    d["director_count"] = str(len(directors))
    d["directors"] = " | ".join(
        ", ".join(x for x in (dr["position"], dr["name"], dr["mobile"], dr["email"]) if x) for dr in directors)
    return d, directors


def load_done():
    done = {}
    if os.path.exists(RAW):
        with open(RAW, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    done[rec["member_id"]] = rec
                except (json.JSONDecodeError, KeyError):
                    pass  # partial last line from an interrupted run
    return done


def write_csvs(members):
    done = load_done()
    rows, dirs, missing = [], [], []
    for m in members:
        rec = done.get(m["member_id"])
        if not rec:
            missing.append(m["member_id"])
            continue
        rows.append(rec["detail"])
        for dr in rec["directors"]:
            dirs.append({"member_id": m["member_id"], "company_name": rec["detail"]["company_name"],
                         "bgmea_reg_no": rec["detail"]["bgmea_reg_no"], **dr})
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    with open(DIRECTORS_OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=DIRECTOR_FIELDS)
        w.writeheader()
        w.writerows(dirs)
    print(f"Wrote {len(rows)} members to {OUT} and {len(dirs)} directors to {DIRECTORS_OUT}")
    if missing:
        print(f"{len(missing)} member(s) not scraped yet / failed: {missing[:20]}{' ...' if len(missing) > 20 else ''}")


async def fetch(crawler, cfg, sem, lock, m, counter, total, retries=3):
    url = m["details_url"]
    async with sem:
        for attempt in range(1, retries + 1):
            await asyncio.sleep(random.uniform(*DELAY))
            try:
                res = await crawler.arun(url=url, config=cfg)
                ok = res.success and 'id="company_info"' in (res.html or "")
            except Exception as e:  # browser hiccup
                res, ok = None, False
                err = str(e)
            if ok:
                detail, directors = parse_detail(res.html, m["member_id"], url)
                if not detail["company_name"]:
                    detail["company_name"] = m["company_name"]
                async with lock:
                    with open(RAW, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"member_id": m["member_id"], "detail": detail,
                                            "directors": directors}, ensure_ascii=False) + "\n")
                    counter[0] += 1
                    if counter[0] % 50 == 0 or counter[0] == total:
                        print(f"{counter[0]}/{total} done")
                return True
            err = getattr(res, "error_message", "") if res else err
            print(f"member {m['member_id']}: attempt {attempt} failed ({err or 'no details table'})")
            await asyncio.sleep(5 * attempt)
    return False


async def main(limit, csv_only):
    with open(MEMBERS_CSV, encoding="utf-8-sig") as f:
        members = [m for m in csv.DictReader(f) if m["details_url"]]
    if csv_only:
        return write_csvs(members)

    done = load_done()
    todo = [m for m in members if m["member_id"] not in done]
    if limit:
        todo = todo[:limit]
    print(f"{len(members)} members, {len(done)} already done, scraping {len(todo)} now")

    if todo:
        cfg = CrawlerRunConfig(cache_mode=CacheMode.BYPASS, verbose=False)
        sem, lock, counter = asyncio.Semaphore(CONCURRENCY), asyncio.Lock(), [0]
        async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False)) as crawler:
            await asyncio.gather(*(fetch(crawler, cfg, sem, lock, m, counter, len(todo)) for m in todo))
    write_csvs(members)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--csv-only", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.limit, a.csv_only))

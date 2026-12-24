"""Scrape the BGMEA General Member List into bgmea_members.csv using Crawl4AI.

Usage:
    source .venv/bin/activate
    python scrape_members.py            # all pages
    python scrape_members.py --pages 2  # first 2 pages only (quick test)
"""
import argparse
import asyncio
import csv
import random
import re

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig

BASE = "https://www.bgmea.com.bd/page/member-list"
OUT = "bgmea_members.csv"
FIELDS = ["company_name", "bgmea_reg_no", "contact_person", "email", "member_id", "details_url"]
CONCURRENCY = 3          # pages fetched at once
DELAY = (1.0, 2.5)       # random pause (seconds) before each request


def parse_rows(html):
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("table tr"):
        tds = tr.find_all("td")
        if len(tds) < 5:
            continue  # header or malformed row
        link = tds[4].find("a")
        url = link["href"] if link and link.has_attr("href") else ""
        m = re.search(r"/member/(\d+)", url)
        rows.append({
            "company_name": tds[0].get_text(" ", strip=True),
            "bgmea_reg_no": tds[1].get_text(" ", strip=True),
            "contact_person": tds[2].get_text(" ", strip=True),
            "email": tds[3].get_text(" ", strip=True),
            "member_id": m.group(1) if m else "",
            "details_url": url,
        })
    return rows


def last_page(html):
    nums = [int(n) for n in re.findall(r"member-list\?page=(\d+)", html)]
    return max(nums) if nums else 1


async def fetch(crawler, cfg, sem, page, retries=3):
    url = BASE if page == 1 else f"{BASE}?page={page}"
    async with sem:
        for attempt in range(1, retries + 1):
            await asyncio.sleep(random.uniform(*DELAY))
            res = await crawler.arun(url=url, config=cfg)
            if res.success:
                rows = parse_rows(res.html)
                if rows:
                    print(f"page {page}: {len(rows)} rows")
                    return page, rows
            print(f"page {page}: attempt {attempt} failed ({getattr(res, 'error_message', '') or 'no rows'})")
            await asyncio.sleep(5 * attempt)
    return page, None


async def main(max_pages):
    cfg = CrawlerRunConfig(cache_mode=CacheMode.BYPASS, verbose=False)
    async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False)) as crawler:
        first = await crawler.arun(url=BASE, config=cfg)
        if not first.success:
            raise SystemExit(f"Could not load first page: {first.error_message}")
        total = last_page(first.html)
        if max_pages:
            total = min(total, max_pages)
        print(f"Scraping {total} page(s)")

        results = {1: parse_rows(first.html)}
        sem = asyncio.Semaphore(CONCURRENCY)
        for page, rows in await asyncio.gather(*(fetch(crawler, cfg, sem, p) for p in range(2, total + 1))):
            results[page] = rows

    failed = [p for p, r in results.items() if not r]
    seen, all_rows = set(), []
    for p in sorted(results):
        for row in results[p] or []:
            key = row["member_id"] or (row["company_name"], row["bgmea_reg_no"])
            if key not in seen:
                seen.add(key)
                all_rows.append(row)

    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig opens cleanly in Excel
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(all_rows)

    print(f"\nWrote {len(all_rows)} members to {OUT}")
    if failed:
        print(f"Pages that failed after retries: {failed}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=0, help="limit number of pages (0 = all)")
    asyncio.run(main(ap.parse_args().pages))

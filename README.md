# BGMEA Member Scraper

Scrapes the [BGMEA](https://www.bgmea.com.bd) (Bangladesh Garment Manufacturers and Exporters Association) **General Member List** and every member's details page into CSV files, using [Crawl4AI](https://github.com/unclecode/crawl4ai).

## Data

Scraped on 2026-12-24.

| File | Rows | Contents |
|---|---|---|
| `bgmea_members.csv` | 4,318 | Company name, BGMEA reg. no., contact person, email, member ID, details URL |
| `bgmea_member_details.csv` | 4,318 | Everything on the details page, one row per member (33 columns, see below) |
| `bgmea_directors.csv` | 4,326 | One row per director: position, name, mobile, email (join on `member_id`) |

`bgmea_member_details.csv` columns: member ID, company name, BGMEA and EPB reg. no., contact person (name, designation, phone, email), mailing and factory address with phone/fax/email, website, date of establishment, factory type, employees (management/male/female), number of machines, yearly production capacity (dozens), certifications (ISO/SRM/SA/others), principal exportable products, annual turnover, directors, and details URL.

### Notes on the data
- Phone, fax and EPB values the site shows as `0` are left blank.
- 105 members report **0 machines** and 141 report **0 capacity**, which probably means "not reported". Filter these out before aggregating.
- Some mobile numbers on the site are missing their leading `0`.
- K.R.K. Garments Ltd. (reg. no. 687) appears twice on the site under two member IDs. Both rows are kept.
- Files are UTF-8 with BOM so they open correctly in Excel. Use **Data → From Text/CSV** and set the phone columns to *Text* so Excel keeps the leading zeros.

## Setup

Requires Python 3.10+.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
crawl4ai-setup      # downloads the Playwright Chromium browser
crawl4ai-doctor     # optional health check
```

## Usage

```bash
# 1. Member list (216 pages, ~5 min) -> bgmea_members.csv
python scrape_members.py
python scrape_members.py --pages 2     # quick test

# 2. Details pages (~4,300 pages, ~25-60 min) -> bgmea_member_details.csv, bgmea_directors.csv
python scrape_details.py
python scrape_details.py --limit 5     # quick test
python scrape_details.py --csv-only    # rebuild CSVs from saved progress
```

`scrape_details.py` saves each page to `details_raw.jsonl` as it goes, so an interrupted run resumes where it stopped. Delete that file to re-scrape everything from scratch.

Both scrapers are rate-limited: a few concurrent requests with random delays and retries. The site's `robots.txt` allows crawling. Please keep the load gentle.

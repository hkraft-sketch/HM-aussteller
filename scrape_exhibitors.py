#!/usr/bin/env python3
"""
Scrape exhibitor detail pages from Hannover Messe 2026 and enrich the CSV.
Reads Aussteller-3.csv, fetches each exhibitor's detail page, extracts
additional info (description, street, phone, fax, social media, partner area),
and writes the enriched data to Aussteller-3-enriched.csv.
"""

import csv
import time
import re
import sys
import os
import requests
from bs4 import BeautifulSoup

INPUT_CSV = os.path.join(os.path.dirname(__file__), "Aussteller-3.csv")
OUTPUT_CSV = os.path.join(os.path.dirname(__file__), "Aussteller-3-enriched.csv")
PROGRESS_FILE = os.path.join(os.path.dirname(__file__), ".scrape_progress.txt")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

REQUEST_DELAY = 0.5  # seconds between requests to be polite
TIMEOUT = 15

# New columns to add
NEW_COLUMNS = [
    "Beschreibung",
    "Straße",
    "Telefon",
    "Fax",
    "Social Media",
    "Partner bei",
]


def scrape_exhibitor_page(url):
    """Fetch an exhibitor page and extract detail + contact info."""
    result = {col: "" for col in NEW_COLUMNS}

    if not url or not url.startswith("http"):
        return result

    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except Exception as e:
        print(f"    [ERROR] {e}", file=sys.stderr)
        return result

    soup = BeautifulSoup(resp.text, "html.parser")

    def tag_text(tag):
        """Extract text from a tag, using .string fallback for encoding issues."""
        if tag is None:
            return ""
        # .get_text() can return empty due to encoding; .string is more reliable
        txt = tag.get_text(separator=" ", strip=True)
        if not txt and tag.string:
            txt = tag.string.strip()
        if not txt:
            # Last resort: join all NavigableStrings
            txt = " ".join(s.strip() for s in tag.strings if s.strip())
        return txt

    # --- Description (from share-content attribute) ---
    share_item = soup.find("o-function-bar-item", attrs={"action": "share"})
    if share_item:
        result["Beschreibung"] = share_item.get("share-content", "").strip()

    # --- Partner bei (from the profile description section) ---
    detail = soup.find(class_="adesso-hide-first-divider")
    if detail:
        for h2 in detail.find_all("h2"):
            if "Partner bei" in (h2.string or "") or "Partner bei" in str(h2):
                partner_div = h2.find_next_sibling(class_="as-copy")
                if partner_div:
                    result["Partner bei"] = tag_text(partner_div)
                    if not result["Partner bei"]:
                        # Try getting link text
                        a = partner_div.find("a")
                        if a:
                            result["Partner bei"] = tag_text(a) or a.get("href", "")
                break

    # --- Contact container (first one has data-cy attributes = most structured) ---
    contact = soup.find(class_="contact-container")
    if contact:
        # Street
        street_li = contact.find("li", attrs={"data-cy": "contactCompanyStreet"})
        if street_li:
            result["Straße"] = tag_text(street_li)

        # Phone & Fax from the Kontakt section
        kontakt_h2 = None
        for h2 in contact.find_all("h2"):
            h2_text = h2.string or ""
            if "Kontakt" in h2_text or "Kontakt" in str(h2):
                kontakt_h2 = h2
                break

        if kontakt_h2:
            kontakt_ul = kontakt_h2.find_next_sibling("ul")
            if kontakt_ul:
                for li in kontakt_ul.find_all("li"):
                    text = tag_text(li)
                    if not text:
                        text = li.string or ""
                    text = text.strip()
                    if text.lower().startswith("telefon"):
                        result["Telefon"] = text.split(":", 1)[-1].strip()
                    elif text.lower().startswith("fax"):
                        result["Fax"] = text.split(":", 1)[-1].strip()

        # Social media links
        share_icons = contact.find("o-share-icons")
        if share_icons:
            links = []
            for a in share_icons.find_all("a", href=True):
                href = a["href"]
                icon = a.find("i")
                platform = ""
                if icon:
                    classes = " ".join(icon.get("class", []))
                    for p in ["facebook", "linkedin", "youtube", "instagram", "twitter", "xing"]:
                        if p in classes:
                            platform = p.capitalize()
                            break
                if platform:
                    links.append(f"{platform}: {href}")
                else:
                    links.append(href)
            result["Social Media"] = " | ".join(links)

    return result


def read_csv_rows(path):
    """Read the CSV, return (title_line, header, rows)."""
    with open(path, "r", encoding="latin-1") as f:
        raw_lines = f.readlines()

    # Line 1 is the title, line 2 is the header, rest are data
    title_line = raw_lines[0].rstrip("\n").rstrip("\r")
    header_line = raw_lines[1].rstrip("\n").rstrip("\r")
    headers = header_line.split(";")

    rows = []
    for line in raw_lines[2:]:
        line = line.rstrip("\n").rstrip("\r")
        if line.strip():
            fields = line.split(";")
            rows.append(fields)

    return title_line, headers, rows


def load_progress():
    """Load the index of the last successfully scraped row."""
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r") as f:
            try:
                return int(f.read().strip())
            except ValueError:
                return -1
    return -1


def save_progress(index):
    """Save progress so we can resume if interrupted."""
    with open(PROGRESS_FILE, "w") as f:
        f.write(str(index))


def main():
    print("Reading input CSV...")
    title_line, headers, rows = read_csv_rows(INPUT_CSV)
    total = len(rows)
    print(f"Found {total} exhibitor rows.")

    # Extended headers
    new_headers = headers + NEW_COLUMNS

    # Check for resume
    last_done = load_progress()
    if last_done >= 0:
        print(f"Resuming from row {last_done + 1} (already scraped 0..{last_done}).")

    # If starting fresh, write header; otherwise append
    if last_done < 0:
        with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, delimiter=";", quoting=csv.QUOTE_MINIMAL)
            # Write title
            writer.writerow([title_line] + [""] * (len(new_headers) - 1))
            # Write header
            writer.writerow(new_headers)

    # Open file in append mode
    with open(OUTPUT_CSV, "a", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";", quoting=csv.QUOTE_MINIMAL)

        for i, row in enumerate(rows):
            if i <= last_done:
                continue

            # Pad row if needed
            while len(row) < len(headers):
                row.append("")

            # The exhibitor page URL is in column 10 (index 9)
            url = row[9].strip() if len(row) > 9 else ""

            # Some rows have a trailing empty field from the semicolon
            # The actual URL might be at index 9, but let's check
            if not url.startswith("http"):
                # Try to find URL in the row
                for field in row:
                    if "hannovermesse.de/aussteller/" in field:
                        url = field.strip()
                        break

            company = row[1] if len(row) > 1 else "?"
            print(f"[{i+1}/{total}] {company} ... ", end="", flush=True)

            if url.startswith("http"):
                info = scrape_exhibitor_page(url)
                print(f"OK ({info['Telefon'] or '-'})")
            else:
                info = {col: "" for col in NEW_COLUMNS}
                print("SKIP (no URL)")

            # Build enriched row
            enriched = row[:len(headers)] + [info[col] for col in NEW_COLUMNS]
            writer.writerow(enriched)
            f.flush()

            save_progress(i)
            time.sleep(REQUEST_DELAY)

    # Clean up progress file
    if os.path.exists(PROGRESS_FILE):
        os.remove(PROGRESS_FILE)

    print(f"\nDone! Enriched CSV written to: {OUTPUT_CSV}")


if __name__ == "__main__":
    main()

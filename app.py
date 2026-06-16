from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
LEADS_PATH = ROOT / "leads.json"
SERPAPI_ENDPOINT = "https://serpapi.com/search.json"

app = Flask(__name__)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def domain(url: str) -> str:
    try:
        return urlparse(url).netloc.replace("www.", "")
    except Exception:
        return ""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def contains_any(text: str, terms: list[str]) -> str:
    low = norm(text)
    for term in terms:
        if norm(term) in low:
            return term
    return ""


def has_required_reference(artist: str, text: str) -> tuple[bool, str]:
    rule = CONFIG.get("special_rules", {}).get(artist)
    if not rule:
        return True, ""
    low = norm(text)
    if any(norm(t) in low for t in rule["required_any"]):
        return True, rule["label"]
    return False, rule["label"]


def build_queries(artist: str, scope: str = "broad") -> list[str]:
    # Scope can be broad or strict. Strict is slower but cleaner.
    base = [
        f'"{artist}" "for sale" "oil on canvas"',
        f'"{artist}" "for sale" "work on paper"',
        f'"{artist}" "for sale" drawing',
        f'"{artist}" auction "oil on canvas"',
        f'"{artist}" auction "work on paper"',
    ]

    # Special hard gates directly in search query.
    if artist == "Jackson Pollock":
        base = [
            '"Jackson Pollock" "Thaw" "O\'Connor" "for sale"',
            '"Jackson Pollock" "Thaw" auction',
            '"Jackson Pollock" "O\'Connor" auction',
            'site:christies.com "Jackson Pollock" "Thaw"',
            'site:sothebys.com "Jackson Pollock" "O\'Connor"',
            'site:phillips.com "Jackson Pollock" "Thaw"',
        ]
    elif artist == "Georgia O’Keeffe":
        base = [
            '"Georgia O\'Keeffe" "Lynes" "for sale"',
            '"Georgia O\'Keeffe" "Lynes" auction',
            'site:christies.com "Georgia O\'Keeffe" "Lynes"',
            'site:sothebys.com "Georgia O\'Keeffe" "Lynes"',
            'site:phillips.com "Georgia O\'Keeffe" "Lynes"',
        ]

    if scope == "strict":
        site_queries = []
        for d in CONFIG["preferred_domains"][:8]:
            site_queries.append(f'site:{d} "{artist}" ("oil on canvas" OR "work on paper" OR drawing)')
        return base + site_queries

    return base


def serpapi_search(query: str, api_key: str, num: int = 8) -> list[dict]:
    params = {"engine": "google", "q": query, "api_key": api_key, "num": num}
    r = requests.get(SERPAPI_ENDPOINT, params=params, timeout=30)
    r.raise_for_status()
    return r.json().get("organic_results", [])


def fetch_text(url: str) -> str:
    try:
        headers = {"User-Agent": "AcquisitionRadar/1.0 private art research"}
        r = requests.get(url, headers=headers, timeout=20)
        if r.status_code >= 400:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text(" ", strip=True)[:120000]
    except Exception:
        return ""


def find_price(text: str) -> str:
    patterns = [
        r"\$\s?[0-9][0-9,]*(?:\s?[-–]\s?\$?\s?[0-9][0-9,]*)?",
        r"estimate\s*[:\-]?\s*\$?\s?[0-9][0-9,]*(?:\s?[-–]\s?\$?\s?[0-9][0-9,]*)?",
        r"price\s+upon\s+request",
        r"available\s+upon\s+request",
    ]
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return m.group(0)[:120]
    return ""


def find_catalog(text: str, artist: str) -> str:
    patterns = []
    if artist == "Jackson Pollock":
        patterns = [r"Thaw[^.]{0,140}O[’']?Connor[^.]{0,140}", r"O[’']?Connor[^.]{0,140}Thaw[^.]{0,140}", r"catalogue raisonné[^.]{0,180}"]
    elif artist == "Georgia O’Keeffe":
        patterns = [r"Lynes[^.]{0,180}", r"catalogue raisonné[^.]{0,180}"]
    elif artist in ["Pablo Picasso", "Salvador Dalí"]:
        patterns = [r"catalogue raisonné[^.]{0,180}", r"certificate[^.]{0,180}", r"authenticity[^.]{0,180}", r"provenance[^.]{0,180}"]
    else:
        patterns = [r"catalogue raisonné[^.]{0,180}", r"certificate[^.]{0,180}", r"estate[^.]{0,180}", r"foundation[^.]{0,180}", r"provenance[^.]{0,180}"]

    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return m.group(0).strip()[:240]
    return ""


def classify(artist: str, result: dict, page_text: str) -> dict:
    title = result.get("title", "")
    url = result.get("link", "")
    snippet = result.get("snippet", "")
    combined = " ".join([title, snippet, page_text])
    low = norm(combined)

    reject = contains_any(combined, CONFIG["reject_terms"])
    sold_only = contains_any(combined, CONFIG["sold_only_reject_terms"])
    medium = contains_any(combined, CONFIG["approved_medium_terms"])
    required_ok, required_label = has_required_reference(artist, combined)
    price = find_price(combined)
    catalog = find_catalog(combined, artist)

    status = "Qualified"
    reasons = []

    if reject:
        status = "Rejected"
        reasons.append(f"Rejected term: {reject}")
    if sold_only and "upcoming" not in low and "current" not in low and "online auction" not in low:
        status = "Rejected"
        reasons.append(f"Sold-only signal: {sold_only}")
    if not required_ok:
        status = "Rejected"
        reasons.append(f"Missing required reference: {required_label}")
    if not medium:
        if status != "Rejected":
            status = "Review"
        reasons.append("Medium/support not clearly unique painting, drawing, paper, or canvas")

    if not reasons:
        reasons.append("Passed core filters")

    return {
        "artist": artist,
        "title": title,
        "url": url,
        "source": domain(url),
        "snippet": snippet,
        "status": status,
        "reason": "; ".join(reasons),
        "medium_signal": medium,
        "price_signal": price,
        "catalog_reference": catalog or required_label,
        "found_at": now(),
        "recommended_action": "Verify availability, provenance, condition, and catalogue details." if status != "Rejected" else "Ignore"
    }


@app.route("/")
def index():
    return send_from_directory(ROOT, "index.html")


@app.route("/api/config")
def api_config():
    return jsonify(CONFIG)


@app.route("/api/leads")
def api_leads():
    if LEADS_PATH.exists():
        return jsonify(json.loads(LEADS_PATH.read_text(encoding="utf-8")))
    return jsonify([])


@app.route("/api/search", methods=["POST"])
def api_search():
    api_key = os.environ.get("SERPAPI_KEY", "").strip()
    if not api_key:
        return jsonify({"error": "Missing SERPAPI_KEY environment variable. Add a SerpAPI key, then restart the server."}), 400

    body = request.get_json(force=True)
    artist = body.get("artist", "")
    scope = body.get("scope", "broad")
    include_review = bool(body.get("include_review", True))

    if artist == "__DEFAULT__":
        artists = CONFIG["default_focus_artists"]
    elif artist == "__TOP250__":
        artists = CONFIG["top_250_artists"]
    else:
        artists = [artist]

    all_leads = []
    seen_urls = set()

    for a in artists:
        for q in build_queries(a, scope=scope):
            try:
                results = serpapi_search(q, api_key)
            except Exception as e:
                all_leads.append({"artist": a, "status": "Review", "title": "Search error", "reason": str(e), "url": "", "source": "", "snippet": q, "found_at": now()})
                continue

            for result in results:
                url = result.get("link", "")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)

                page_text = fetch_text(url)
                lead = classify(a, result, page_text)

                if lead["status"] == "Qualified" or (include_review and lead["status"] == "Review"):
                    all_leads.append(lead)

                time.sleep(0.35)

    existing = []
    if LEADS_PATH.exists():
        try:
            existing = json.loads(LEADS_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = []

    merged = all_leads + existing
    LEADS_PATH.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")

    return jsonify({"count": len(all_leads), "leads": all_leads})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8787, debug=True)

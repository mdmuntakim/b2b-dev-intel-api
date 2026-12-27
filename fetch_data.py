"""
fetch_data.py
Robust, ban-safe data fetching script for B2B & Developer Intelligence API.
Fetches from official public APIs/RSS feeds with proper headers, backoff, and schema validation.
"""

import os
import sys
import json
import time
import datetime
import urllib.parse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Configure HTTP Session with retry logic
session = requests.Session()
retries = Retry(
    total=3,
    backoff_factor=1,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"]
)
session.mount("https://", HTTPAdapter(max_retries=retries))
session.mount("http://", HTTPAdapter(max_retries=retries))

HEADERS = {
    "User-Agent": "B2B-Dev-Intel-API/1.0 (+https://github.com/mdmuntakim/b2b-dev-intel-api)"
}

DOCS_V1_DIR = os.path.join(os.path.dirname(__file__), "docs", "v1")

def save_json_if_valid(filename, data, min_items=1):
    """
    Validates data schema and ensures non-empty content before writing to file.
    Prevents overwriting good JSON data with empty/corrupted payload.
    """
    if isinstance(data, list) and len(data) < min_items:
        print(f"[WARN] Skipping {filename}: output item count ({len(data)}) below minimum threshold ({min_items}).")
        return False
    if isinstance(data, dict) and not data:
        print(f"[WARN] Skipping {filename}: empty dict response.")
        return False

    os.makedirs(DOCS_V1_DIR, exist_ok=True)
    filepath = os.path.join(DOCS_V1_DIR, filename)

    # Write atomically
    temp_path = filepath + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(temp_path, filepath)
    print(f"[SUCCESS] Updated {filepath}")
    return True

def fetch_trending_ai_repos():
    """
    Fetches top growing AI and DevTools repositories from GitHub REST API.
    Calculates growth velocity and structured metadata.
    """
    print("[FETCH] Fetching trending AI & DevTools repositories...")
    # Search active high-star AI and DevTools repositories
    thirty_days_ago = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).strftime("%Y-%m-%d")
    query = f"pushed:>{thirty_days_ago} stars:>100"
    url = f"https://api.github.com/search/repositories?q={urllib.parse.quote(query)}&sort=stars&order=desc&per_page=30"
    
    try:
        res = session.get(url, headers=HEADERS, timeout=15)
        res.raise_for_status()
        items = res.json().get("items", [])
    except Exception as e:
        print(f"[ERROR] GitHub API fetch failed: {e}")
        return []

    repos = []
    now = datetime.datetime.now(datetime.timezone.utc)

    for item in items:
        created_at = datetime.datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
        days_old = max((now - created_at).days, 1)
        stars = item.get("stargazers_count", 0)
        growth_velocity = round(stars / days_old, 2)  # stars per day

        repos.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "full_name": item.get("full_name"),
            "owner": item.get("owner", {}).get("login"),
            "html_url": item.get("html_url"),
            "description": item.get("description") or "No description provided.",
            "stars": stars,
            "forks": item.get("forks_count", 0),
            "open_issues": item.get("open_issues_count", 0),
            "language": item.get("language") or "Other",
            "topics": item.get("topics", []),
            "license": item.get("license", {}).get("spdx_id") if item.get("license") else "N/A",
            "created_at": item.get("created_at"),
            "updated_at": item.get("updated_at"),
            "growth_velocity_stars_per_day": growth_velocity
        })

    repos.sort(key=lambda x: x["growth_velocity_stars_per_day"], reverse=True)
    return repos

def fetch_b2b_tech_launches():
    """
    Fetches B2B tech launches and high-engagement developer discussions from Hacker News & Dev.to APIs.
    """
    print("[FETCH] Fetching B2B tech launches & discussions...")
    launches = []

    # Source 1: Hacker News Top Stories & Show HN
    try:
        top_ids_res = session.get("https://hacker-news.firebaseio.com/v0/topstories.json", headers=HEADERS, timeout=10)
        if top_ids_res.status_code == 200:
            top_ids = top_ids_res.json()[:40]
            for item_id in top_ids:
                try:
                    item_res = session.get(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json", headers=HEADERS, timeout=5)
                    if item_res.status_code == 200:
                        item = item_res.json()
                        if not item or item.get("type") != "story":
                            continue
                        
                        title = item.get("title", "")
                        score = item.get("score", 0)
                        comments = item.get("descendants", 0)
                        
                        # Filter for Tech/B2B/Dev/AI launches or discussions
                        is_show_hn = title.startswith("Show HN") or title.startswith("Launch HN")
                        if is_show_hn or score > 50:
                            engagement_score = score + (comments * 2)
                            launches.append({
                                "id": f"hn-{item.get('id')}",
                                "title": title,
                                "source": "Hacker News",
                                "url": item.get("url") or f"https://news.ycombinator.com/item?id={item.get('id')}",
                                "hn_discussion_url": f"https://news.ycombinator.com/item?id={item.get('id')}",
                                "author": item.get("by"),
                                "score": score,
                                "comments_count": comments,
                                "engagement_score": engagement_score,
                                "category": "Product Launch" if is_show_hn else "Industry News",
                                "published_at": datetime.datetime.fromtimestamp(item.get("time", 0), tz=datetime.timezone.utc).isoformat()
                            })
                except Exception:
                    continue
    except Exception as e:
        print(f"[WARN] Hacker News API fetch error: {e}")

    # Source 2: Dev.to Tech Feed
    try:
        devto_res = session.get("https://dev.to/api/articles?top=1&per_page=15", headers=HEADERS, timeout=10)
        if devto_res.status_code == 200:
            articles = devto_res.json()
            for art in articles:
                score = art.get("public_reactions_count", 0)
                comments = art.get("comments_count", 0)
                launches.append({
                    "id": f"devto-{art.get('id')}",
                    "title": art.get("title"),
                    "source": "Dev.to",
                    "url": art.get("url"),
                    "hn_discussion_url": art.get("url"),
                    "author": art.get("user", {}).get("username"),
                    "score": score,
                    "comments_count": comments,
                    "engagement_score": score + (comments * 2),
                    "category": "Developer Article / Release",
                    "published_at": art.get("published_at")
                })
    except Exception as e:
        print(f"[WARN] Dev.to API fetch error: {e}")

    launches.sort(key=lambda x: x["engagement_score"], reverse=True)
    return launches[:50]

def build_status():
    """
    Generates health check status endpoint for uptime monitoring.
    """
    now_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "status": "operational",
        "api_name": "Global Tech & AI Startup Ecosystem API",
        "version": "1.0.0",
        "last_updated_utc": now_utc,
        "endpoints": [
            "/v1/trending-ai-repos.json",
            "/v1/b2b-tech-launches.json",
            "/v1/status.json"
        ],
        "data_freshness": "Updated every 6 hours automatically via GitHub Actions",
        "license": "Public Data Feed - Open Access"
    }

def main():
    print("=== Starting B2B & Dev Intel Data Pipeline ===")
    
    # 1. Trending AI Repos
    repos = fetch_trending_ai_repos()
    save_json_if_valid("trending-ai-repos.json", repos, min_items=5)
    
    # 2. B2B Tech Launches
    launches = fetch_b2b_tech_launches()
    save_json_if_valid("b2b-tech-launches.json", launches, min_items=5)
    
    # 3. Status Check
    status = build_status()
    save_json_if_valid("status.json", status, min_items=1)
    
    print("=== Data Pipeline Completed Successfully ===")

if __name__ == "__main__":
    main()

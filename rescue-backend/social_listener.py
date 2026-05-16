"""
social_listener.py — Phase 8: Social Media Ingestion

Fetches posts from Twitter API v2 and Facebook Graph API.
Falls back to rotating mock data if API tokens are not configured.
"""
import httpx
import asyncio
import random
import logging
from typing import Optional

from config import (
    TWITTER_BEARER_TOKEN,
    FACEBOOK_ACCESS_TOKEN,
    FACEBOOK_GROUP_ID,
    TWITTER_KEYWORDS,
)

logger = logging.getLogger(__name__)

# ─── Known Chennai/Tamil Nadu areas for location extraction ─────────────────
CHENNAI_AREAS = [
    "Marina Beach", "Tambaram", "Anna Nagar", "Velachery", "Porur",
    "Kattankulathur", "SRM", "Besant Nagar", "Adyar", "T Nagar",
    "Aminjikarai", "Perungudi", "OMR", "ECR", "Guindy", "Chromepet",
    "Pallavaram", "Sholinganallur", "Tidel Park", "Nungambakkam",
    "Egmore", "Central", "Kodambakkam", "Maraimalai Nagar", "Potheri",
    "Urappakkam", "Vandalur", "Mahabalipuram", "Thiruvanmiyur",
]


def extract_location_from_text(text: str) -> str:
    """Extract a Chennai area name from post text using simple keyword matching."""
    text_lower = text.lower()
    for area in CHENNAI_AREAS:
        if area.lower() in text_lower:
            return f"{area}, Chennai"
    return "Chennai, Tamil Nadu"   # default fallback


# ─── Twitter API v2 ─────────────────────────────────────────────────────────
async def fetch_twitter_posts() -> list[dict]:
    """
    Fetch recent tweets matching animal rescue keywords.
    Uses mock data if TWITTER_BEARER_TOKEN is not set.
    """
    if not TWITTER_BEARER_TOKEN:
        logger.info("[Twitter] No token configured — using mock posts")
        return _get_mock_twitter_posts()

    query_parts = [f'"{kw}"' for kw in TWITTER_KEYWORDS]
    query = " OR ".join(query_parts) + " -is:retweet lang:en"

    url = "https://api.twitter.com/2/tweets/search/recent"
    params = {
        "query": query,
        "max_results": 10,
        "tweet.fields": "created_at,author_id,attachments",
        "expansions": "attachments.media_keys,author_id",
        "media.fields": "url,preview_image_url",
        "user.fields": "username",
    }
    headers = {"Authorization": f"Bearer {TWITTER_BEARER_TOKEN}"}

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=params, headers=headers, timeout=15)
        if resp.status_code != 200:
            logger.error(f"[Twitter] API error {resp.status_code}: {resp.text[:200]}")
            return []

        data = resp.json()
        tweets = data.get("data", [])
        media_map = {m["media_key"]: m for m in data.get("includes", {}).get("media", [])}
        users_map = {u["id"]: u["username"] for u in data.get("includes", {}).get("users", [])}

        posts = []
        for tweet in tweets:
            image_url = None
            if "attachments" in tweet and "media_keys" in tweet["attachments"]:
                mk = tweet["attachments"]["media_keys"][0]
                if mk in media_map:
                    image_url = media_map[mk].get("url") or media_map[mk].get("preview_image_url")
            username = users_map.get(tweet.get("author_id"), "unknown")
            posts.append({
                "id": f"tw_{tweet['id']}",
                "text": tweet["text"],
                "image_url": image_url,
                "source": f"Twitter @{username}",
                "platform": "twitter",
            })
        return posts

    except Exception as exc:
        logger.error(f"[Twitter] Exception: {exc}")
        return []


# ─── Facebook Graph API ──────────────────────────────────────────────────────
async def fetch_facebook_posts() -> list[dict]:
    """
    Fetch recent posts from a Facebook group/page feed.
    Uses mock data if FACEBOOK_ACCESS_TOKEN is not set.
    """
    if not FACEBOOK_ACCESS_TOKEN:
        logger.info("[Facebook] No token configured — using mock posts")
        return _get_mock_facebook_posts()

    if not FACEBOOK_GROUP_ID:
        logger.warning("[Facebook] No group/page ID configured")
        return []

    url = f"https://graph.facebook.com/v18.0/{FACEBOOK_GROUP_ID}/feed"
    params = {
        "access_token": FACEBOOK_ACCESS_TOKEN,
        "fields": "id,message,created_time,full_picture",
        "limit": 10,
    }
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=params, timeout=15)
        if resp.status_code != 200:
            logger.error(f"[Facebook] API error {resp.status_code}: {resp.text[:200]}")
            return []

        data = resp.json()
        posts = []
        for post in data.get("data", []):
            text = post.get("message", "")
            if not text:
                continue
            posts.append({
                "id": f"fb_{post['id']}",
                "text": text,
                "image_url": post.get("full_picture"),
                "source": "Facebook · Animal Rescue Group",
                "platform": "facebook",
            })
        return posts

    except Exception as exc:
        logger.error(f"[Facebook] Exception: {exc}")
        return []


# ─── Mock data (used when API keys are absent) ───────────────────────────────

_MOCK_TWITTER_POOL = [
    ("tw_mock_001", "Badly injured stray dog near Marina Beach, limping badly. Please help! #animalrescue", "Twitter @chennairescuer"),
    ("tw_mock_002", "Cow stuck in drainage canal at Tambaram. Fire dept needed urgently!", "Twitter @tamilnadunews"),
    ("tw_mock_003", "Found an injured crow near Velachery signal. Wing seems broken. Anyone?", "Twitter @velacheryhelps"),
    ("tw_mock_004", "Dog with deep wound spotted near OMR Sholinganallur. Needs vet immediately", "Twitter @omranimals"),
    ("tw_mock_005", "Two abandoned puppies near Adyar bridge, no mother. Someone adopt please", "Twitter @adyaranimalaid"),
    ("tw_mock_006", "Stray cat with injured leg at T Nagar market. Been there 2 days #help", "Twitter @tnagarcares"),
    ("tw_mock_007", "Injured monkey near Guindy national park. Please inform forest dept!", "Twitter @guindy_green"),
    ("tw_mock_008", "Dog got hit by car near ECR, still alive but bleeding. Need rescue NOW", "Twitter @ecrrescue"),
    ("tw_mock_009", "Stray dogs attacked a goat near Chromepet. Goat injured, send help", "Twitter @chromepetlocal"),
    ("tw_mock_010", "Kitten stuck in drain at Anna Nagar. Meowing for hours. Please rescue!", "Twitter @annanagar_pets"),
]

_MOCK_FB_POOL = [
    ("fb_mock_001", "Friends, huge injured bull near Potheri junction. Someone please call Blue Cross!", "Facebook · Chennai Animal Aid"),
    ("fb_mock_002", "Baby monkey fell from tree near Urappakkam. Very weak. Need wildlife rescue", "Facebook · Rescue Tamil Nadu"),
    ("fb_mock_003", "Dog trapped under debris near Porur after construction. Send rescue team.", "Facebook · Porur Community"),
    ("fb_mock_004", "Injured parrot found at Nungambakkam. Taking it to vet – anyone know a specialist?", "Facebook · Bird Lovers Chennai"),
    ("fb_mock_005", "Stray dog with severe mange near Perungudi IT park. Very painful to see", "Facebook · OMR Animal Friends"),
]

# Tracks which mock IDs have been "seen" this session to simulate new posts
_seen_mock_ids: set[str] = set()


def _get_mock_twitter_posts() -> list[dict]:
    """Return 1-2 unseen mock Twitter posts, cycling through the pool."""
    unseen = [p for p in _MOCK_TWITTER_POOL if p[0] not in _seen_mock_ids]
    if not unseen:
        # All seen — reset pool to keep demo going
        global _seen_mock_ids
        _seen_mock_ids = set()
        unseen = list(_MOCK_TWITTER_POOL)

    # Pick 1 or 2 posts per cycle so the feed grows naturally
    count = random.randint(1, 2)
    chosen = random.sample(unseen, min(count, len(unseen)))
    return [
        {
            "id": p[0],
            "text": p[1],
            "image_url": None,
            "source": p[2],
            "platform": "twitter",
        }
        for p in chosen
    ]


def _get_mock_facebook_posts() -> list[dict]:
    """Return 0-1 unseen mock Facebook posts."""
    unseen = [p for p in _MOCK_FB_POOL if p[0] not in _seen_mock_ids]
    if not unseen:
        return []

    # Only sometimes return FB posts (50% chance) for variety
    if random.random() < 0.5:
        return []

    chosen = random.choice(unseen)
    return [
        {
            "id": chosen[0],
            "text": chosen[1],
            "image_url": None,
            "source": chosen[2],
            "platform": "facebook",
        }
    ]


def mark_mock_seen(post_id: str) -> None:
    """Called after a mock post is processed to avoid re-ingesting it."""
    _seen_mock_ids.add(post_id)

import os
from dotenv import load_dotenv

# Load .env file if present (silently ignored if missing)
load_dotenv()

# ─── Twitter API v2 ─────────────────────────────────────────────
TWITTER_BEARER_TOKEN = os.getenv("TWITTER_BEARER_TOKEN", "")

# ─── Facebook Graph API ─────────────────────────────────────────
FACEBOOK_ACCESS_TOKEN = os.getenv("FACEBOOK_ACCESS_TOKEN", "")
FACEBOOK_GROUP_ID = os.getenv("FACEBOOK_GROUP_ID", "")

# ─── Social listener settings ───────────────────────────────────
# Comma-separated keywords to search for on social media
TWITTER_KEYWORDS = [
    kw.strip()
    for kw in os.getenv(
        "TWITTER_KEYWORDS",
        "injured dog,animal rescue,cow stuck,stray dog injured,cat rescue"
    ).split(",")
    if kw.strip()
]

# How often (seconds) the background listener polls social media
SOCIAL_POLL_INTERVAL = int(os.getenv("SOCIAL_POLL_INTERVAL", "60"))

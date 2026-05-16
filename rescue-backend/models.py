from sqlalchemy import Column, Integer, String, Float, DateTime, Text, Boolean
from database import Base
from datetime import datetime

class Incident(Base):
    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=True)  # optional, can be generated
    animal = Column(String, nullable=True)
    injury = Column(String, nullable=True)
    location = Column(String)               # textual location
    lat = Column(Float, nullable=True)       # latitude
    lng = Column(Float, nullable=True)       # longitude
    urgency = Column(String, default="MEDIUM")
    status = Column(String, default="unclaimed")
    source = Column(String)
    time = Column(String, nullable=True)     # human-readable time (can be generated on frontend)
    post = Column(Text)                      # original post text
    actions = Column(String, nullable=True)  # we may store as JSON string or derive from status
    image_path = Column(String, nullable=True)  # path to uploaded image
    created_at = Column(DateTime, default=datetime.utcnow)
    # AI-generated fields
    species_confidence = Column(Float, nullable=True)   # AI confidence score (0-1)
    severity = Column(String, nullable=True)            # AI severity: none/minor/moderate/severe
    image_hash = Column(String, unique=True, nullable=True)  # perceptual hash for dedup
    geocoded = Column(Boolean, default=False)           # True if real lat/lng from geocoder
    ngo_claimed = Column(String, nullable=True)         # NGO name that claimed this incident
    language = Column(String, nullable=True)            # Detected language: 'en','ta','te','kn','hi'


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    ngo_name = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)


class SocialPost(Base):
    """Tracks social media post IDs that have already been ingested, to prevent duplicates."""
    __tablename__ = "social_posts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    platform_post_id = Column(String, unique=True, nullable=False)  # e.g. "tw_12345" or "fb_67890"
    platform = Column(String)                                        # "twitter" or "facebook"
    created_at = Column(DateTime, default=datetime.utcnow)

from fastapi import FastAPI, File, UploadFile, Form, HTTPException, Depends, WebSocket, WebSocketDisconnect, status
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
import os
import io
import uuid
import asyncio
import logging
from datetime import datetime, timedelta
from typing import List, Optional
from PIL import Image

from database import SessionLocal, engine
from models import Base, Incident, User, SocialPost
from ai_utils import detect_species, assess_severity, compute_phash
from geocoding import geocode_location
from auth import verify_password, get_password_hash, create_access_token, decode_token, ACCESS_TOKEN_EXPIRE_MINUTES
from social_listener import (
    fetch_twitter_posts, fetch_facebook_posts,
    extract_location_from_text, mark_mock_seen
)
from config import SOCIAL_POLL_INTERVAL
from langdetect import detect as _lang_detect, DetectorFactory
from langdetect.lang_detect_exception import LangDetectException

DetectorFactory.seed = 0   # reproducible results
logger = logging.getLogger(__name__)

_SUPPORTED_LANGS = {'en', 'ta', 'te', 'kn', 'hi'}

def detect_language(text: str) -> str:
    """Detect language of text; map to one of our 5 supported codes or default 'en'."""
    try:
        lang = _lang_detect(text)
        return lang if lang in _SUPPORTED_LANGS else 'en'
    except LangDetectException:
        return 'en'

# Create database tables (if not exist)
Base.metadata.create_all(bind=engine)

app = FastAPI(title="RescueNet Backend")


@app.on_event("startup")
async def startup_event():
    """Launch background tasks when the server starts."""
    asyncio.create_task(social_listener_loop())

# ─── Pydantic Schemas ───────────────────────────────────────────────────────
class UserCreate(BaseModel):
    email: str
    password: str
    ngo_name: str

class UserOut(BaseModel):
    id: int
    email: str
    ngo_name: str

class Token(BaseModel):
    access_token: str
    token_type: str
    ngo_name: str

# ─── OAuth2 Bearer scheme ────────────────────────────────────────────────────
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/login")

async def get_current_user(token: str = Depends(oauth2_scheme)):
    """Extract and validate the JWT token, return the matching User row."""
    payload = decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    email = payload.get("sub")
    if not email:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    db = SessionLocal()
    user = db.query(User).filter(User.email == email).first()
    db.close()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    return user


# ─── WebSocket Connection Manager ───────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        """Send a JSON message to all connected clients."""
        dead = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                dead.append(connection)
        for d in dead:
            if d in self.active_connections:
                self.active_connections.remove(d)


manager = ConnectionManager()


# ─── WebSocket Endpoint ─────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # Keep connection alive; ignore client messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# Mount the static folder to serve any static assets (CSS, JS, images)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Root endpoint returns the main HTML page
@app.get("/")
async def serve_frontend():
    return FileResponse("static/index.html")

# Create uploads directory if it doesn't exist
UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _build_incident_dict(inc) -> dict:
    """Build the incident JSON dict from a model instance (shared helper)."""
    latlng = [inc.lat, inc.lng] if inc.lat and inc.lng else [12.8235, 80.0438]
    if inc.status == "unclaimed":
        actions = ["claim", "enroute", "rescued"]
    elif inc.status == "claimed":
        actions = ["enroute", "rescued"]
    elif inc.status == "en-route":
        actions = ["rescued"]
    else:
        actions = []
    time_str = inc.created_at.strftime("%H:%M %d %b") if inc.created_at else "unknown"
    return {
        "id": f"INC-{inc.id:04d}",
        "title": inc.title or f"{inc.animal or 'Animal'} – {inc.location}",
        "animal": inc.animal or "Unknown",
        "injury": inc.injury or "Unknown",
        "location": inc.location,
        "latlng": latlng,
        "urgency": inc.urgency,
        "status": inc.status,
        "source": inc.source,
        "time": time_str,
        "post": inc.post,
        "actions": actions,
        "severity": inc.severity,
        "species_confidence": inc.species_confidence,
        "geocoded": bool(inc.geocoded),
        "ngo_claimed": inc.ngo_claimed,
        "language": inc.language or "en",
        "created_at": inc.created_at.isoformat() if inc.created_at else None,
    }


@app.get("/api/incidents", response_model=List[dict])
async def get_incidents(db: SessionLocal = Depends(get_db)):
    incidents = db.query(Incident).all()
    result = [_build_incident_dict(inc) for inc in incidents]
    return JSONResponse(content=result)


# ─── Auth Endpoints ──────────────────────────────────────────────────────────
@app.post("/api/register", response_model=UserOut)
async def register(user: UserCreate):
    db = SessionLocal()
    existing = db.query(User).filter(User.email == user.email).first()
    if existing:
        db.close()
        raise HTTPException(status_code=400, detail="Email already registered")
    hashed = get_password_hash(user.password)
    new_user = User(email=user.email, hashed_password=hashed, ngo_name=user.ngo_name)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    result = {"id": new_user.id, "email": new_user.email, "ngo_name": new_user.ngo_name}
    db.close()
    return result


@app.post("/api/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    db = SessionLocal()
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        db.close()
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    ngo_name = user.ngo_name
    db.close()
    expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(data={"sub": user.email, "ngo": ngo_name}, expires_delta=expires)
    return {"access_token": token, "token_type": "bearer", "ngo_name": ngo_name}


@app.get("/api/me")
async def get_me(current_user: User = Depends(get_current_user)):
    return {"email": current_user.email, "ngo_name": current_user.ngo_name}


# ─── Shared Incident Creation Helper ────────────────────────────────────────
async def _create_incident_record(
    text: str,
    location: str,
    source: str,
    animal: Optional[str] = None,
    injury: Optional[str] = None,
    urgency: str = "MEDIUM",
    image_bytes: Optional[bytes] = None,
    filename: Optional[str] = None,
) -> Optional[dict]:
    """
    Core incident creation logic shared by the manual report endpoint
    and the social media background task.
    Returns the broadcast-ready incident dict, or None if skipped (e.g. duplicate image).
    """
    image_path = None
    phash = None
    ai_species = None
    ai_confidence = None
    ai_severity = None

    # ── 1. Process image if provided ────────────────────────────────
    if image_bytes and filename:
        file_ext = os.path.splitext(filename)[1] or ".jpg"
        file_name = f"{uuid.uuid4()}{file_ext}"
        image_path = os.path.join(UPLOAD_DIR, file_name)
        with open(image_path, "wb") as buf:
            buf.write(image_bytes)

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        phash = compute_phash(img)

        db = SessionLocal()
        dup = db.query(Incident).filter(Incident.image_hash == phash).first()
        db.close()
        if dup:
            os.remove(image_path)
            logger.info(f"Duplicate image skipped (matches INC-{dup.id:04d})")
            return None   # signal: skip this post

        species_info = detect_species(img)
        ai_species = species_info["species"]
        ai_confidence = species_info["confidence"]
        ai_severity = assess_severity(img)

    # ── 2. Determine final field values ─────────────────────────────
    final_animal = ai_species if ai_species else (animal or "Unknown")
    final_urgency = urgency or "MEDIUM"
    if ai_severity:
        severity_to_urgency = {"severe": "CRITICAL", "moderate": "HIGH", "minor": "MEDIUM", "none": "MEDIUM"}
        final_urgency = severity_to_urgency.get(ai_severity, final_urgency)

    # ── 3. Geocode location ─────────────────────────────────────────
    coords = await geocode_location(location)
    if coords:
        lat, lng = coords
        is_geocoded = True
    else:
        lat, lng = 12.8235, 80.0438
        is_geocoded = False

    # ── 4. Save to database ─────────────────────────────────────────
    lang = detect_language(text)
    db = SessionLocal()
    incident = Incident(
        post=text,
        location=location,
        source=source,
        animal=final_animal,
        injury=injury,
        urgency=final_urgency,
        status="unclaimed",
        image_path=image_path,
        lat=lat, lng=lng,
        geocoded=is_geocoded,
        species_confidence=ai_confidence,
        severity=ai_severity,
        image_hash=phash,
        language=lang,
    )
    db.add(incident)
    db.commit()
    db.refresh(incident)
    incident_data = _build_incident_dict(incident)
    db.close()
    return incident_data


@app.post("/api/report")
async def create_report(
    text: str = Form(...),
    location: str = Form(...),
    source: str = Form(...),
    animal: Optional[str] = Form(None),
    injury: Optional[str] = Form(None),
    urgency: Optional[str] = Form("MEDIUM"),
    image: UploadFile = File(None)
):
    image_bytes = None
    filename = None
    if image and image.filename:
        image_bytes = await image.read()
        filename = image.filename
        # Duplicate image check (raise HTTP 400 for manual submissions)
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        phash = compute_phash(img)
        db = SessionLocal()
        dup = db.query(Incident).filter(Incident.image_hash == phash).first()
        db.close()
        if dup:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate image detected: this incident has already been reported as INC-{dup.id:04d}."
            )

    incident_data = await _create_incident_record(
        text=text, location=location, source=source,
        animal=animal, injury=injury, urgency=urgency,
        image_bytes=image_bytes, filename=filename,
    )
    if incident_data is None:
        raise HTTPException(status_code=400, detail="Duplicate image detected.")

    await manager.broadcast({"type": "new_incident", "incident": incident_data})
    return {"id": int(incident_data["id"].split("-")[1]), "status": "success"}


@app.put("/api/incident/{incident_id}")
async def update_status(
    incident_id: int,
    status: str,
    current_user: User = Depends(get_current_user)
):
    db = SessionLocal()
    incident = db.query(Incident).filter(Incident.id == incident_id).first()
    if not incident:
        db.close()
        raise HTTPException(status_code=404, detail="Incident not found")
    incident.status = status
    # Record which NGO claimed this incident
    if status == "claimed" and not incident.ngo_claimed:
        incident.ngo_claimed = current_user.ngo_name
    db.commit()
    db.close()

    # Broadcast status change to all WebSocket clients
    await manager.broadcast({
        "type": "status_update",
        "incident_id": incident_id,
        "status": status,
        "ngo": current_user.ngo_name if status == "claimed" else None
    })

    return {"status": "updated"}


# Health check endpoint
@app.get("/api/health")
async def health_check():
    return {"status": "ok", "message": "RescueNet backend is running"}


# ─── Phase 8: Social Media Background Listener ───────────────────────────────
async def social_listener_loop():
    """
    Background task: polls Twitter & Facebook every SOCIAL_POLL_INTERVAL seconds.
    Creates incidents from new posts and broadcasts them via WebSocket.
    Falls back to rotating mock data when API tokens are not configured.
    """
    logger.info(f"[SocialListener] Starting — polling every {SOCIAL_POLL_INTERVAL}s")

    # Give the server a moment to fully start before first poll
    await asyncio.sleep(10)

    while True:
        try:
            logger.info("[SocialListener] Fetching posts...")
            twitter_posts, fb_posts = await asyncio.gather(
                fetch_twitter_posts(),
                fetch_facebook_posts(),
                return_exceptions=True,
            )

            all_posts: list[dict] = []
            if not isinstance(twitter_posts, Exception):
                all_posts.extend(twitter_posts)
            if not isinstance(fb_posts, Exception):
                all_posts.extend(fb_posts)

            new_count = 0
            for post in all_posts:
                post_id = post["id"]

                # ── Dedup check ──────────────────────────────────────
                db = SessionLocal()
                already_seen = db.query(SocialPost).filter(
                    SocialPost.platform_post_id == post_id
                ).first()
                db.close()
                if already_seen:
                    continue

                # ── Extract location from text ───────────────────────
                location = extract_location_from_text(post["text"])

                # ── Create incident (no image for social posts) ──────
                incident_data = await _create_incident_record(
                    text=post["text"],
                    location=location,
                    source=post["source"],
                    urgency="MEDIUM",
                )

                if incident_data is None:
                    # Duplicate image — still mark post as seen
                    pass
                else:
                    # Broadcast to all connected clients
                    await manager.broadcast({"type": "new_incident", "incident": incident_data})
                    new_count += 1
                    logger.info(f"[SocialListener] Created INC-{incident_data['id']} from {post['platform']}")

                # ── Mark post as processed in DB ─────────────────────
                db = SessionLocal()
                sp = SocialPost(platform_post_id=post_id, platform=post["platform"])
                try:
                    db.add(sp)
                    db.commit()
                except Exception:
                    db.rollback()   # race condition / duplicate key
                finally:
                    db.close()

                # Also mark mock ID as seen in memory
                mark_mock_seen(post_id)

                # Small delay between posts to respect geocoding rate limit
                await asyncio.sleep(1.2)

            logger.info(f"[SocialListener] Cycle done — {new_count} new incident(s) created")

        except Exception as exc:
            logger.error(f"[SocialListener] Unhandled error: {exc}")

        await asyncio.sleep(SOCIAL_POLL_INTERVAL)

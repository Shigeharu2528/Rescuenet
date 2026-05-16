"""
Full end-to-end test for Phase 5: WebSocket Real-Time Updates
Run with: python3 test_ws.py
"""
import asyncio
import websockets
import json
import urllib.request
import urllib.parse
import sys

BASE = "http://localhost:8000"

def http_get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.loads(r.read())

def http_post_form(path, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read()), r.status
    except urllib.error.HTTPError as e:
        return json.loads(e.read()), e.code

def http_put(path):
    req = urllib.request.Request(BASE + path, method="PUT")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read()), r.status

results = []

def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    results.append((status, name, detail))
    print(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))

# ── 1. Health check ──────────────────────────────────────────────────────
print("\n=== 1. Health Check ===")
try:
    data = http_get("/api/health")
    check("Health endpoint", data.get("status") == "ok", str(data))
except Exception as e:
    check("Health endpoint", False, str(e))

# ── 2. Incidents API ─────────────────────────────────────────────────────
print("\n=== 2. Incidents API ===")
try:
    incidents = http_get("/api/incidents")
    check("GET /api/incidents returns list", isinstance(incidents, list), f"{len(incidents)} incidents")
    if incidents:
        inc = incidents[0]
        for field in ["id", "animal", "location", "urgency", "status", "post", "actions", "latlng"]:
            check(f"  Field '{field}' present", field in inc)
except Exception as e:
    check("GET /api/incidents", False, str(e))

# ── 3. WebSocket connect + send ──────────────────────────────────────────
print("\n=== 3. WebSocket Connection ===")

async def test_websocket_connect():
    try:
        async with websockets.connect("ws://localhost:8000/ws", open_timeout=5) as ws:
            check("WebSocket connects (101 Upgrade)", True)
            await ws.send("ping")
            check("Client can send message", True)
            await ws.close()
            check("WebSocket closes cleanly", True)
    except Exception as e:
        check("WebSocket connects", False, str(e))

asyncio.run(test_websocket_connect())

# ── 4. Broadcast: POST /api/report → WS receives new_incident ────────────
print("\n=== 4. WebSocket Broadcast (new_incident) ===")

async def test_broadcast_new_incident():
    received = []
    try:
        async with websockets.connect("ws://localhost:8000/ws", open_timeout=5) as ws:
            check("Listener WebSocket connected", True)

            # Submit a new report via HTTP in a background task
            async def post_report():
                await asyncio.sleep(0.3)
                loop = asyncio.get_event_loop()
                result, code = await loop.run_in_executor(None, lambda: http_post_form("/api/report", {
                    "text": "Test dog injured near test location",
                    "location": "Test Location, Chennai",
                    "source": "Twitter @testuser",
                    "animal": "Dog",
                    "injury": "leg injury",
                    "urgency": "HIGH"
                }))
                return result, code

            task = asyncio.create_task(post_report())

            # Wait for WS message (timeout 5s)
            try:
                msg_raw = await asyncio.wait_for(ws.recv(), timeout=5)
                msg = json.loads(msg_raw)
                received.append(msg)
                check("WS receives message after POST", True, f"type={msg.get('type')}")
                check("Message type is 'new_incident'", msg.get("type") == "new_incident")
                inc = msg.get("incident", {})
                check("Incident has 'id' field", "id" in inc, str(inc.get("id")))
                check("Incident has 'animal' field", "animal" in inc)
                check("Incident has 'status' = 'unclaimed'", inc.get("status") == "unclaimed")
                check("Incident has 'latlng'", "latlng" in inc)
            except asyncio.TimeoutError:
                check("WS receives message after POST", False, "Timed out waiting for broadcast")

            result, code = await task
            check("POST /api/report returns 200", code == 200, f"code={code}, result={result}")

    except Exception as e:
        check("Broadcast test setup", False, str(e))

asyncio.run(test_broadcast_new_incident())

# ── 5. Broadcast: PUT /api/incident → WS receives status_update ──────────
print("\n=== 5. WebSocket Broadcast (status_update) ===")

async def test_broadcast_status_update():
    try:
        # Get current incidents to find a valid ID
        incidents = http_get("/api/incidents")
        if not incidents:
            check("Status update broadcast", False, "No incidents in DB to test with")
            return

        # Use the first incident's numeric ID
        inc_id_str = incidents[0]["id"]  # e.g. "INC-0001"
        inc_id = int(inc_id_str.split("-")[1])

        async with websockets.connect("ws://localhost:8000/ws", open_timeout=5) as ws:
            check("Listener WebSocket connected for status test", True)

            async def put_status():
                await asyncio.sleep(0.3)
                loop = asyncio.get_event_loop()
                result, code = await loop.run_in_executor(
                    None,
                    lambda: http_put(f"/api/incident/{inc_id}?status=claimed")
                )
                return result, code

            task = asyncio.create_task(put_status())

            try:
                msg_raw = await asyncio.wait_for(ws.recv(), timeout=5)
                msg = json.loads(msg_raw)
                check("WS receives status_update message", True, f"type={msg.get('type')}")
                check("Message type is 'status_update'", msg.get("type") == "status_update")
                check("Message has 'incident_id'", "incident_id" in msg)
                check("Message has 'status'", "status" in msg)
                check("Status value is 'claimed'", msg.get("status") == "claimed")
            except asyncio.TimeoutError:
                check("WS receives status_update", False, "Timed out")

            result, code = await task
            check("PUT /api/incident returns 200", code == 200, f"code={code}")

    except Exception as e:
        check("Status update broadcast test", False, str(e))

asyncio.run(test_broadcast_status_update())

# ── 6. Duplicate image detection ─────────────────────────────────────────
print("\n=== 6. Duplicate Image Detection ===")
import os
existing_images = [f for f in os.listdir("uploads") if not f.startswith(".")]
if existing_images:
    img_path = os.path.join("uploads", existing_images[0])
    import urllib.request, urllib.error
    boundary = "----TestBoundary"
    with open(img_path, "rb") as f:
        img_data = f.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="text"\r\n\r\nDuplicate test\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="location"\r\n\r\nTest Location\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="source"\r\n\r\nTwitter @test\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{existing_images[0]}"\r\n'
        f"Content-Type: image/png\r\n\r\n"
    ).encode() + img_data + f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        BASE + "/api/report",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    try:
        with urllib.request.urlopen(req) as r:
            check("Duplicate image rejected (400)", False, "Expected 400 but got 200")
    except urllib.error.HTTPError as e:
        if e.code == 400:
            detail = json.loads(e.read()).get("detail", "")
            check("Duplicate image rejected (400)", True, detail)
        else:
            check("Duplicate image rejected (400)", False, f"Got HTTP {e.code}")
else:
    print("  [SKIP] No uploaded images found to test duplicate detection")

# ── Summary ───────────────────────────────────────────────────────────────
print("\n" + "="*50)
passed = sum(1 for r in results if r[0] == "PASS")
failed = sum(1 for r in results if r[0] == "FAIL")
print(f"RESULTS: {passed} passed, {failed} failed out of {len(results)} checks")
if failed == 0:
    print("✅ ALL TESTS PASSED — Phase 5 WebSocket implementation is working correctly!")
else:
    print("❌ Some tests failed. See above for details.")
    for r in results:
        if r[0] == "FAIL":
            print(f"  FAILED: {r[1]} — {r[2]}")
sys.exit(0 if failed == 0 else 1)

"""Minimal webhook receiver: verify signature + timestamp, deduplicate, answer fast."""
import hashlib
import hmac
import json
import time

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, Response

SECRET = "whsec-demo-456"          # In real code: from settings (SecretStr), never hard-coded
TOLERANCE = 300                    # Seconds: reject older (or future) timestamps
seen_events: set[str] = set()      # In real code: a database table

app = FastAPI()


def sign(timestamp: str, body: bytes) -> str:
    return hmac.new(SECRET.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def process(event: dict) -> None:  # Runs AFTER the response has been sent
    print(f"  [background] processing {event['event_id']}")


@app.post("/webhooks/exports", status_code=202)
async def receive(request: Request, response: Response, tasks: BackgroundTasks,
                  x_timestamp: str | None = Header(None),
                  x_signature: str | None = Header(None)) -> dict:
    body = await request.body()                                   # 1. Raw bytes, exactly as signed

    if not x_timestamp or not x_signature:                        # 2. Headers present?
        raise HTTPException(401, "Invalid webhook signature")
    if not x_timestamp.isdigit() or abs(time.time() - int(x_timestamp)) > TOLERANCE:
        raise HTTPException(401, "Invalid webhook signature")     # 3. Fresh timestamp?
    if not hmac.compare_digest(sign(x_timestamp, body), x_signature):
        raise HTTPException(401, "Invalid webhook signature")     # 4. Genuine + unchanged?

    try:
        event = json.loads(body)                                   # 5. Only NOW trust the body
        event_id = event["event_id"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "Invalid event body")

    if event_id in seen_events:                                    # 6. Retry of a known event?
        response.status_code = 200
        return {"status": "duplicate"}

    seen_events.add(event_id)                                      # 7. Remember it
    tasks.add_task(process, event)                                 # 8. Heavy work later
    return {"status": "accepted"}                                  # 9. Answer fast (202)


# ---------------------------------------------------------------- try it without a server
if __name__ == "__main__":
    from fastapi.testclient import TestClient

    client = TestClient(app)
    body = json.dumps({"event_id": "evt-1", "file_name": "journals.xlsx"}).encode()

    def send(label, body=body, ts=None, signature=None):
        ts = ts or str(int(time.time()))
        headers = {"X-Timestamp": ts, "X-Signature": signature or sign(ts, body)}
        r = client.post("/webhooks/exports", content=body, headers=headers)
        print(f"{label:<22} → {r.status_code} {r.json()}")

    send("genuine")
    send("same event again")
    send("tampered body", body=body.replace(b"journals", b"evil"),
         signature=sign(str(int(time.time())), body))
    send("wrong signature", signature="0" * 64)
    old = str(int(time.time()) - 3600)
    send("replayed (1 h old)", ts=old, signature=sign(old, body))
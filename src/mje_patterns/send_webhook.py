"""Send one signed webhook to the local server, like a partner system would."""
import json
import sys
import time

import httpx

from mje_patterns.webhooks import sign

secret = sys.argv[1] if len(sys.argv) > 1 else "whsec-demo-456"
body = json.dumps({"event_id": "evt-demo-1", "file_name": "journals.xlsx",
                   "created_at": "2026-12-22T09:00:00Z"}).encode()
ts = str(int(time.time()))
response = httpx.post("http://127.0.0.1:8000/v1/webhooks/exports", content=body,
                      headers={"X-Timestamp": ts, "X-Signature": sign(secret, ts, body),
                               "Content-Type": "application/json"})
print(response.status_code, response.text)
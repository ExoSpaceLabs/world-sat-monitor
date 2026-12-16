"""Exact-run Compose gateway qualification against the offline ESTRACK snapshot."""
import json
import time
from urllib.request import Request, urlopen

ROOT = "http://localhost:3000/api/v1/ground-station-catalogue"

for _ in range(60):
    with urlopen(ROOT+"/status",timeout=10) as response:
        status=next(p for p in json.load(response)["providers"] if p["provider"]=="esa_estrack")
    if status["generation"] and status["station_count"]:
        break
    time.sleep(1)
else:
    raise AssertionError("Offline ESTRACK snapshot not ready")

payload=dict(generation=status["generation"],confirm=True,accept_approximate_height=False)
req=Request(ROOT+"/esa_estrack/import-all?stream=true",data=json.dumps(payload).encode(),
            headers={"Content-Type":"application/json","Accept":"application/x-ndjson"})
with urlopen(req,timeout=30) as response:
    assert response.headers.get_content_type()=="application/x-ndjson"
    events=[json.loads(line) for line in response if line.strip()]
assert events[0]["type"]=="progress" and events[0]["processed"]==0,events
assert events[-2]["type"]=="progress" and events[-2]["processed"]==status["station_count"],events
assert events[-1]["type"]=="result",events
result=events[-1]["result"]
assert result["total"]==status["station_count"] and result["failed"]==0,result
assert result["imported"]==status["station_count"] and result["skipped"]==0,result
with urlopen("http://localhost:3000/api/v1/ground-stations",timeout=10) as response:
    stations=[s for s in json.load(response)["ground_stations"] if s.get("provider")=="esa_estrack"]
assert len(stations)==result["total"] and all(not s["enabled"] for s in stations),stations
print("PASS: ESTRACK progress stream traversed production gateway; imported stations are inactive")

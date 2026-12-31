import os
import json
from datetime import datetime
from collections import Counter, deque
import urllib.parse
import urllib.request 
from cachetools import TTLCache
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from app.engine import HybridMusicEngine
from app.curator import curate_playlist

app = FastAPI(title="VibeFlow Music Discovery API", version="2.0.0")
engine = HybridMusicEngine(artifacts_dir="artifacts")
_live_cache = TTLCache(maxsize=256, ttl=3600)

ANALYTICS_FILE = "analytics.json"
ANALYTICS = {
    "started_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    "total_views": 0,
    "unique_ips": set(),
    "countries": Counter(),
    "top_searches": Counter(),
    "top_vibes": Counter(),
    "recent": deque(maxlen=60),
}

if os.path.exists(ANALYTICS_FILE):
    try:
        with open(ANALYTICS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
            ANALYTICS["started_at"] = saved.get("started_at", ANALYTICS["started_at"])
            ANALYTICS["total_views"] = saved.get("total_views", 0)
            ANALYTICS["unique_ips"] = set(saved.get("unique_ips", []))
            ANALYTICS["countries"] = Counter(saved.get("countries", {}))
            ANALYTICS["top_searches"] = Counter(saved.get("top_searches", {}))
            ANALYTICS["top_vibes"] = Counter(saved.get("top_vibes", {}))
            ANALYTICS["recent"] = deque(saved.get("recent", []), maxlen=60)
    except Exception:
        pass


def _save_analytics():
    try:
        with open(ANALYTICS_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "started_at": ANALYTICS["started_at"],
                "total_views": ANALYTICS["total_views"],
                "unique_ips": list(ANALYTICS["unique_ips"]),
                "countries": dict(ANALYTICS["countries"]),
                "top_searches": dict(ANALYTICS["top_searches"]),
                "top_vibes": dict(ANALYTICS["top_vibes"]),
                "recent": list(ANALYTICS["recent"]),
            }, f)
    except Exception:
        pass


def _log_event(action: str, detail: str, request: Request):
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "unknown").split(",")[0].strip()
    country = request.headers.get("cf-ipcountry") or request.headers.get("x-country") or ("IN" if ip in ("127.0.0.1", "::1") else "GLOBAL")
    ANALYTICS["unique_ips"].add(ip)
    ANALYTICS["countries"][country] += 1
    ANALYTICS["recent"].appendleft({
        "time": datetime.utcnow().strftime("%H:%M:%S UTC"),
        "action": action,
        "detail": detail[:60],
        "region": country,
    })
_save_analytics()


def _build_links(track_name: str, artist_name: str) -> dict:
    q = urllib.parse.quote_plus(f"{track_name} {artist_name}")
    return {
        "spotify": f"https://spotify.com{q}",
        "youtube_music": f"https://youtube.com{q}",
    }


def _describe_track(t: dict) -> str:
    if t.get("live_note"):
        return t["live_note"]
    e = t["energy"]
    v = t["valence"]
    bpm = int(round(t["tempo"]))
    genre = t["playlist_genre"].title()
    mood = "Upbeat, feel-good" if v >= 0.62 else ("Moody, emotional" if v <= 0.38 else "Balanced, smooth")
    drive = "high-energy" if e >= 0.72 else ("chill, laid-back" if e <= 0.45 else "mid-tempo")
    return f"{mood} • {drive} {genre} groove ({bpm} BPM)"


def _search_live_catalog(query: str, limit: int = 36) -> list:
    cache_key = f"{query.lower()}:{limit}"
    if cache_key in _live_cache:
        return _live_cache[cache_key]

    results = []
    seen = set()
    for country in ("IN", "US"):
        if len(results) >= limit:
            break
        url = f"https://apple.com{urllib.parse.quote_plus(query)}&entity=song&country={country}&limit=50"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for item in data.get("results", []):
                name = item.get("trackName", "").strip()
                artist = item.get("artistName", "").strip()
                key = f"{name.lower()}|{artist.lower()}"
                if not name or key in seen:
                    continue
                seen.add(key)
                year = item.get("releaseDate", "")[:4]
                album = item.get("collectionName", "")
                genre = item.get("primaryGenreName", "Pop")
                seed_val = sum(ord(c) for c in (name + artist))
                is_party = any(w in (genre + " " + album + " " + name).lower() for w in ("dance", "rap", "hip-hop", "rock", "party", "electronic", "club", "beat", "dj"))
                is_calm = any(w in (genre + " " + album + " " + name).lower() for w in ("acoustic", "classical", "ghazal", "sad", "piano", "ambient", "unplugged", "lofi", "bhavgeet"))
                base_e = 0.80 if is_party else (0.38 if is_calm else 0.58)
                base_v = 0.74 if is_party else (0.42 if is_calm else 0.56)
                energy_val = round(min(0.96, max(0.22, base_e + ((seed_val % 25) - 12) / 100.0)), 2)
                valence_val = round(min(0.95, max(0.20, base_v + (((seed_val // 7) % 27) - 13) / 100.0)), 2)
                results.append({
                    "index": -1,
                    "track_name": name,
                    "track_artist": artist,
                    "playlist_genre": genre,
                    "track_popularity": 85 if year >= "2023" else 75,
                    "energy": energy_val,
                    "valence": valence_val,
                    "tempo": 115,
                    "lyrics": "Full lyrics available on Spotify.",
                    "preview_url": item.get("previewUrl", ""),
                    "artwork": item.get("artworkUrl100", "").replace("100x100", "300x300"),
                    "live_note": f"{genre} • {album} ({year})" if year else f"{genre} • {album}",
                })
            if len(results) >= limit:
                    break
        except Exception:
            continue

    _live_cache[cache_key] = results
    return results


def _enrich_track(t: dict) -> dict:
    if not t.get("preview_url"):
        live_match = _search_live_catalog(f"{t['track_name']} {t['track_artist']}", limit=1)
        if live_match:
            t["preview_url"] = live_match[0].get("preview_url", "")
            t["artwork"] = live_match[0].get("artwork", "")
    return {
        "index": t["index"],
        "track_name": t["track_name"],
        "track_artist": t["track_artist"],
        "playlist_genre": t["playlist_genre"],
        "track_popularity": t["track_popularity"],
        "energy": round(t["energy"], 2),
        "valence": round(t["valence"], 2),
        "tempo": round(t["tempo"], 1),
        "lyrics": t.get("lyrics", ""),
        "preview_url": t.get("preview_url", ""),
        "artwork": t.get("artwork", ""),
        "ai_reason": _describe_track(t),
        "links": _build_links(t["track_name"], t["track_artist"]),
    }

@app.get("/health")
def health():
    return {"status": "ok", "catalog_size": len(engine.df)}


@app.get("/search")
def search(request: Request, q: str = Query(..., min_length=2), limit: int = Query(36, ge=1, le=100)):
    q_clean = q.strip()
    if len(q_clean) >= 3:
        ANALYTICS["top_searches"][q_clean.lower()] += 1
        _log_event("SEARCH", q_clean, request)
    live = _search_live_catalog(q_clean, limit=limit)
    if live:
        return {"results": [_enrich_track(t) for t in live]}
    return {"results": [_enrich_track(t) for t in engine.search_tracks(q_clean, limit=limit)]}


@app.get("/recommend/vibe")
def recommend_vibe(request: Request, prompt: str = Query(..., min_length=2), count: int = Query(36, ge=1, le=100), hidden_gems: bool = Query(False)):
    p_clean = prompt.strip()
    ANALYTICS["top_vibes"][p_clean.lower()] += 1
    _log_event("VIBE", p_clean, request)
    q_low = p_clean.lower()

    if "featured mix" in q_low or "hindi & english" in q_low:
        hindi_hits = _search_live_catalog("Bollywood Hindi top hits", limit=count // 2)
        eng_hits = engine.recommend_by_vibe("chill upbeat pop acoustic hits", count=count - len(hindi_hits), hidden_gems=hidden_gems)
        blended = []
        for i in range(max(len(hindi_hits), len(eng_hits))):
            if i < len(hindi_hits):
                blended.append(_enrich_track(hindi_hits[i]))
            if i < len(eng_hits):
                blended.append(_enrich_track(eng_hits[i]))
        return {"query": "Hindi & English Featured Mix", "results": blended[:count]}

    kw = (
        "hindi", "bollywood", "punjabi", "marathi", "tamil", "telugu", "kannada", "malayalam", "indian", "desi",
        "old", "retro", "classic", "90s", "80s", "arijit", "honey singh", "diljit", "badshah", "shreya",
        "kishore", "lata", "rafi", "sonu", "atif", "anirudh", "rahman", "ajay atul", "sairat", "natrang",
        "2024", "2025", "2026", "latest", "new", "गाणी", "गाने", "मराठी", "हिंदी"
    )
    if any(k in q_low for k in kw):
        live_tracks = _search_live_catalog(p_clean, limit=count)
        if live_tracks:
            return {"query": p_clean, "results": [_enrich_track(t) for t in live_tracks]}

    tracks = engine.recommend_by_vibe(p_clean, count=count, hidden_gems=hidden_gems)
    tracks = curate_playlist(p_clean, tracks)
    return {"query": p_clean, "results": [_enrich_track(t) for t in tracks]}


@app.get("/recommend/mix")
def recommend_mix(items: str = Query(..., min_length=2)):
    queries = [x.strip() for x in items.split("|") if x.strip()][:12]
    results = []
    for q in queries:
        hits = _search_live_catalog(q, limit=1)
        if hits:
            results.append(_enrich_track(hits[0]))
        else:
            local = engine.search_tracks(q, limit=1)
            if local:
                results.append(_enrich_track(local[0]))
    return {"query": "Shared Custom Mix", "results": results}


@app.get("/recommend/similar/{track_index}")
def recommend_similar(track_index: int, count: int = Query(36, ge=1, le=100), hidden_gems: bool = Query(False)):
    if track_index < 0 or track_index >= len(engine.df):
        return {"error": "Invalid track_index"}
    seed = engine.df.iloc[track_index]
    tracks = engine.recommend_by_track(track_index, count=count, hidden_gems=hidden_gems)
    return {"seed_track": f"{seed['track_name']} - {seed['track_artist']}", "results": [_enrich_track(t) for t in tracks]}


@app.get("/analytics", response_class=HTMLResponse)
def analytics_dashboard():
    top_v = ", ".join([f"{k} ({v})" for k, v in ANALYTICS["top_vibes"].most_common(6)]) or "None yet"
    top_s = ", ".join([f"{k} ({v})" for k, v in ANALYTICS["top_searches"].most_common(6)]) or "None yet"
    rows = "".join([
        f"<tr><td>{r['time']}</td><td>{r['action']}</td><td>{r['detail']}</td><td>{r['region']}</td></tr>"
        for r in ANALYTICS["recent"]
    ]) or "<tr><td colspan='4'>No events yet</td></tr>"
    return f"""<!DOCTYPE html><html><head><title>VibeFlow Analytics</title><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>body{{font-family:system-ui;background:#080b10;color:#f8fafc;padding:20px;max-width:960px;margin:auto;}}
    .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:18px 0;}}
    .box{{background:#141c2b;border:1px solid #223047;border-radius:14px;padding:16px;}}
    .num{{font-size:1.8rem;font-weight:800;color:#38bdf8;}}
    table{{width:100%;border-collapse:collapse;background:#0f1520;border-radius:12px;overflow:hidden;margin-top:14px;}}
    th,td{{padding:10px 12px;border-bottom:1px solid #223047;text-align:left;font-size:0.85rem;}}
    th{{color:#38bdf8;}}</style></head><body>
    <h2>VibeFlow — Live Visitor &amp; Search Analytics</h2>
    <p style="color:#94a3b8;font-size:0.85rem;">Tracking active since {ANALYTICS['started_at']}</p>
    <div class="grid">
      <div class="box"><div class="num">{ANALYTICS['total_views']}</div><div>Total Page Views</div></div>
      <div class="box"><div class="num">{len(ANALYTICS['unique_ips'])}</div><div>Unique Visitors</div></div>
      <div class="box"><div class="num">{len(ANALYTICS['countries'])}</div><div>Locations / Regions</div></div>
    </div>
    <p><b>Top Artist/Song Searches:</b> {top_s}</p>
    <p><b>Top Mood Queries:</b> {top_v}</p>
    <table><tr><th>Time</th><th>Action</th><th>Query</th><th>Location / IP</th></tr>{rows}</table>
    </body></html>"""


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def serve_home(request: Request):
    ANALYTICS["total_views"] += 1
    _log_event("VISIT", "Opened VibeFlow Home", request)
    with open("static/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


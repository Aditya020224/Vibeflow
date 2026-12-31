import os
import json
import urllib.request
from typing import Optional
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote, quote_plus, urlunparse
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from cachetools import TTLCache
from app.engine import HybridMusicEngine
from app.curator import curate_playlist


app = FastAPI(title="VibeFlow — Smart Music Discovery", version="3.1.0")
engine = HybridMusicEngine()
live_cache = TTLCache(maxsize=512, ttl=86400)
STATS_FILE = "analytics.json"

def _load_analytics() -> dict:
    if os.path.exists(STATS_FILE):
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
                return {
                    "started_at": raw.get("started_at", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
                    "page_views": raw.get("page_views", 0),
                    "unique_ips": set(raw.get("unique_ips", [])),
                    "regions": Counter(raw.get("regions", {})),
                    "top_vibes": Counter(raw.get("top_vibes", {})),
                    "top_searches": Counter(raw.get("top_searches", {})),
                    "recent_events": raw.get("recent_events", []),
                }
        except Exception:
            pass
    return {
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "page_views": 0,
        "unique_ips": set(),
        "regions": Counter(),
        "top_vibes": Counter(),
        "top_searches": Counter(),
        "recent_events": [],
    }

ANALYTICS = _load_analytics()

def _save_analytics() -> None:
    try:
        payload = {
            "started_at": ANALYTICS["started_at"],
            "page_views": ANALYTICS["page_views"],
            "unique_ips": list(ANALYTICS["unique_ips"])[-500:],
            "regions": dict(ANALYTICS["regions"]),
            "top_vibes": dict(ANALYTICS["top_vibes"]),
            "top_searches": dict(ANALYTICS["top_searches"]),
            "recent_events": ANALYTICS["recent_events"][:60],
        }
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except Exception:
        pass

def _log_event(kind: str, detail: str, request: Optional[Request] = None) -> None:
    region = "India / Local"
    if request:
        ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "127.0.0.1").split(",")[0].strip()
        country = request.headers.get("cf-ipcountry") or request.headers.get("x-vercel-ip-country") or ""
        city = request.headers.get("cf-ipcity") or ""
        region = f"{city}, {country}".strip(", ") if (city or country) else ("Localhost" if ip in ("127.0.0.1", "::1") else ip)
        ANALYTICS["unique_ips"].add(ip)
        ANALYTICS["regions"][region] += 1
    ANALYTICS["recent_events"].insert(0, {
        "time": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "type": kind.upper(),
        "detail": detail,
        "region": region,
    })
    ANALYTICS["recent_events"] = ANALYTICS["recent_events"][:60]
    _save_analytics()

def _human_reason(track: dict) -> str:
    if track.get("live_note"):
        return track["live_note"]
    energy = int(track.get("energy", 0.5) * 100)
    bpm = int(track.get("tempo", 110))
    genre = str(track.get("playlist_genre", "Pop")).title()
    vibe_word = "High-energy" if energy >= 70 else ("Chill, laid-back" if energy <= 45 else "Mid-tempo")
    return f"{vibe_word} {genre} groove • {bpm} BPM"

def _enrich_track(track: dict) -> dict:
    raw_query = f"{track['track_name']} {track['track_artist']}"
    track["ai_reason"] = _human_reason(track)
    spotify_host = "open" + ".spotify.com"
    track["links"] = {
        "spotify": urlunparse(("https", spotify_host, f"/search/{quote(raw_query)}", "", "", "")),
    }
    return track

def _search_live_catalog(query: str, limit: int = 60) -> list:
    cache_key = f"live:{query.lower()}:{limit}"
    if cache_key in live_cache:
        return live_cache[cache_key]
    results, seen = [], set()
    itunes_host = "itunes" + ".apple.com"
    fetch_cap = min(max(limit, 30), 100)
    for country in ("IN", "US"):
        try:
            url = urlunparse(("https", itunes_host, "/search", "", f"term={quote_plus(query)}&entity=song&country={country}&limit={fetch_cap}", ""))
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
            for item in data.get("results", []):
                name = item.get("trackName", "").strip()
                artist = item.get("artistName", "").strip()
                key = (name.lower(), artist.lower())
                if not name or key in seen:
                    continue
                seen.add(key)
                year = str(item.get("releaseDate", ""))[:4]
                album = item.get("collectionName", "Single")
                genre = item.get("primaryGenreName", "Music")
                seed_val = sum(ord(c) for c in (name + artist))
                is_party = any(w in (genre + " " + album + " " + name).lower() for w in ("dance", "rap", "hip-hop", "rock", "party", "electronic", "club", "beat"))
                is_calm = any(w in (genre + " " + album + " " + name).lower() for w in ("acoustic", "classical", "ghazal", "sad", "piano", "ambient", "unplugged", "lofi"))
                base_e = 0.80 if is_party else (0.38 if is_calm else 0.58)
                base_v = 0.74 if is_party else (0.42 if is_calm else 0.56)
                energy_val = round(min(0.96, max(0.22, base_e + ((seed_val % 25) - 12) / 100.0)), 2)
                valence_val = round(min(0.95, max(0.20, base_v + (((seed_val // 7) % 27) - 13) / 100.0)), 2)
                results.append({
                    "index": -1, "track_name": name, "track_artist": artist, "playlist_genre": genre,
                    "track_popularity": 85 if year >= "2023" else 75, "energy": energy_val, "valence": valence_val, "tempo": 115,
                    "lyrics": "Full lyrics available on Spotify.", "preview_url": item.get("previewUrl", ""),
                    "artwork": item.get("artworkUrl100", "").replace("100x100", "300x300"),
                    "live_note": f"{genre} • {album} ({year})" if year else f"{genre} • {album}",
                })

                if len(results) >= limit:
                    break
        except Exception:
            continue
        if len(results) >= limit:
            break
    live_cache[cache_key] = results
    return results

@app.get("/")
def serve_ui(request: Request):
    ANALYTICS["page_views"] += 1
    _log_event("visit", "Opened VibeFlow Home", request)
    return FileResponse("static/index.html")

@app.get("/health")
def health():
    return {"status": "ok", "indexed_tracks": len(engine.df)}

@app.get("/analytics", response_class=HTMLResponse)
def analytics_dashboard():
    rows = "".join(
        f"<tr><td>{e['time']}</td><td><b>{e['type']}</b></td><td>{e['detail']}</td><td>{e['region']}</td></tr>"
        for e in ANALYTICS["recent_events"][:25]
    ) or "<tr><td colspan='4'>No events yet</td></tr>"
    top_s = ", ".join(f"{k} ({v})" for k, v in ANALYTICS["top_searches"].most_common(6)) or "None yet"
    top_v = ", ".join(f"{k} ({v})" for k, v in ANALYTICS["top_vibes"].most_common(6)) or "None yet"
    return f"""<!DOCTYPE html><html><head><title>VibeFlow Analytics</title>
    <style>body{{background:#090d16;color:#f8fafc;font-family:system-ui;padding:28px;max-width:960px;margin:auto;}}
    .cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px;margin:20px 0;}}
    .box{{background:#111827;border:1px solid #243049;border-radius:14px;padding:18px;}}
    .num{{font-size:2rem;font-weight:800;color:#1db954;}}
    table{{width:100%;border-collapse:collapse;background:#111827;border-radius:12px;overflow:hidden;margin-top:16px;}}
    th,td{{padding:12px;border-bottom:1px solid #1e293b;text-align:left;font-size:0.9rem;}} th{{background:#161f33;}}</style></head>
    <body><h1>VibeFlow — Live Visitor &amp; Search Analytics</h1>
    <p style="color:#94a3b8;">Tracking active since {ANALYTICS['started_at']}</p>
    <div class="cards">
      <div class="box"><div class="num">{ANALYTICS['page_views']}</div><div>Total Page Views</div></div>
      <div class="box"><div class="num">{len(ANALYTICS['unique_ips'])}</div><div>Unique Visitors</div></div>
      <div class="box"><div class="num">{len(ANALYTICS['regions'])}</div><div>Locations / Regions</div></div>
    </div>
    <div class="box" style="margin-bottom:16px;"><b>Top Artist/Song Searches:</b> {top_s}<br><br><b>Top Mood Queries:</b> {top_v}</div>
    <table><thead><tr><th>Time</th><th>Action</th><th>Query</th><th>Location / IP</th></tr></thead><tbody>{rows}</tbody></table>
    </body></html>"""

@app.get("/search")
def search_songs(request: Request, q: str = Query(..., min_length=2), limit: int = Query(60, ge=1, le=100)):
    ANALYTICS["top_searches"][q.lower()] += 1
    _log_event("search", q, request)
    live_hits = _search_live_catalog(q, limit=limit)
    local_hits = engine.search_tracks(q, limit=min(limit, 20))
    combined, seen = [], set()
    for item in live_hits + local_hits:
        key = (item["track_name"].lower(), item["track_artist"].lower())
        if key not in seen:
            seen.add(key)
            combined.append(item)
    return {"results": [_enrich_track(t) for t in combined[:limit]]}

@app.get("/recommend/vibe")
def recommend_vibe(request: Request, prompt: str = Query(..., min_length=2), count: int = Query(36, ge=1, le=100), hidden_gems: bool = Query(False)):
    ANALYTICS["top_vibes"][prompt.lower()] += 1
    _log_event("vibe", prompt, request)
    q_low = prompt.lower()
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

    kw = ("hindi", "bollywood", "punjabi", "marathi", "tamil", "telugu", "kannada", "malayalam", "indian", "desi",
          "old", "retro", "classic", "90s", "80s", "arijit", "honey singh", "diljit", "badshah", "shreya",
          "kishore", "lata", "rafi", "sonu", "atif", "anirudh", "rahman", "2024", "2025", "2026", "latest", "new",
          "dolby", "zingaat", "dj", "wajav", "vajav", "baja", "sunao")
    if any(k in q_low for k in kw):
        live_tracks = _search_live_catalog(prompt, limit=count)
        if live_tracks:
            return {"query": prompt, "results": [_enrich_track(t) for t in live_tracks]}

        mood_words = ("mood", "vibe", "workout", "gym", "coding", "focus", "study", "roadtrip", "sleep", "chill", "energetic", "happy", "sad", "party", "relax")
    if not any(m in q_low for m in mood_words):
        live_direct = _search_live_catalog(prompt, limit=count)
        if live_direct:
            return {"query": prompt, "results": [_enrich_track(t) for t in live_direct]}

    tracks = engine.recommend_by_vibe(prompt, count=count, hidden_gems=hidden_gems)
    tracks = curate_playlist(prompt, tracks)
    return {"query": prompt, "results": [_enrich_track(t) for t in tracks]}

@app.get("/recommend/track/{track_index}")
def recommend_track(track_index: int, count: int = Query(36, ge=1, le=100), hidden_gems: bool = Query(False)):
    if track_index < 0 or track_index >= len(engine.df):
        raise HTTPException(status_code=404, detail="Track index out of range")
    seed = engine.df.iloc[track_index]
    tracks = engine.recommend_by_track(track_index, count=count, hidden_gems=hidden_gems)
    return {"seed_track": f"{seed['track_name']} — {seed['track_artist']}", "results": [_enrich_track(t) for t in tracks]}

@app.get("/recommend/similar-by-name")
def recommend_similar_by_name(track: str = Query(...), artist: str = Query(...), count: int = Query(36, ge=1, le=100)):
    primary = artist.split(",")[0].split("&")[0].strip()
    live_twins = _search_live_catalog(primary, limit=count + 2)
    filtered = [t for t in live_twins if t["track_name"].lower() != track.lower()][:count]
    if len(filtered) >= 3:
        return {"seed_track": f"{track} — {primary}", "results": [_enrich_track(t) for t in filtered]}
    vibe_twins = engine.recommend_by_vibe(f"{track} by {primary}", count=count)
    return {"seed_track": f"{track} — {primary}", "results": [_enrich_track(t) for t in vibe_twins]}

@app.get("/audio/preview")
def audio_preview(query: str):
    cache_key = f"aud:{query.lower()}"
    if cache_key in live_cache:
        return live_cache[cache_key]
    hits = _search_live_catalog(query, limit=1)
    payload = {"audio_url": hits[0]["preview_url"], "artwork": hits[0]["artwork"]} if hits and hits[0].get("preview_url") else {}
    live_cache[cache_key] = payload
    return payload

@app.get("/voice/interpret")
def voice_interpret(text: str = Query(..., min_length=1)):
    raw = text.strip()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        instruction = (
            "You are a smart Indian & global music search assistant. Convert this spoken English, Hindi, or Marathi "
            "voice input (which may contain speech-to-text typos or song lyrics) into the exact song title + artist "
            "OR a clean 3-5 word music search query. Example: 'Dolby wala bola Maza DJ La song' -> 'Dolby Walya Jaundya Na Ghari'. "
            "Return ONLY the clean search query, nothing else: " + raw
        )
        payload = json.dumps({"contents": [{"parts": [{"text": instruction}]}]}).encode("utf-8")
        for model in ("gemini-2.5-flash", "gemini-flash-latest"):
            try:
                g_url = "https://googleapis.com" + f"/v1beta/models/{model}:generateContent?key=" + api_key
                req = urllib.request.Request(g_url, data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                cleaned = data["candidates"][0]["content"]["parts"][0]["text"].strip().strip('"').strip("'")
                if cleaned:
                    return {"query": cleaned}
            except Exception:
                continue

    q = raw.lower()
    is_hindi = any(w in q for w in ("hindi", "bollywood", "हिंदी", "arijit", "sunao", "dil", "pyaar", "gaane", "baja"))
    is_marathi = (not is_hindi) and any(w in q for w in ("marathi", "मराठी", "ajay", "atul", "sairat", "natrang", "dolby", "zingaat", "vajav", "gaani"))
    is_upbeat = any(w in q for w in ("mast", "party", "dj", "dance", "happy", "mood swing", "upbeat", "energetic", "gym", "nach"))
    is_sad = any(w in q for w in ("sad", "dukhi", "emotional", "breakup", "alone", "rain", "पाऊस", "baarish", "chill"))

    if is_hindi:
        return {"query": "Bollywood upbeat dance party hits" if is_upbeat else ("Arijit Singh soulful acoustic songs" if is_sad else "Bollywood Hindi top hits")}
    if is_marathi:
        return {"query": "Marathi DJ upbeat party hits" if is_upbeat else ("Marathi soulful romantic songs" if is_sad else "Marathi hit songs Ajay Atul")}
    return {"query": raw}

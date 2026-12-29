import os
import json
from cachetools import TTLCache
from google import genai
from google.genai import types

_cache = TTLCache(maxsize=256, ttl=3600)

def curate_playlist(vibe_prompt: str, tracks: list) -> list:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return tracks

    cache_key = f"{vibe_prompt.lower()}:{[t['index'] for t in tracks[:9]]}"
    if cache_key in _cache:
        reason_map = _cache[cache_key]
        for t in tracks:
            if t["index"] in reason_map:
                t["live_note"] = reason_map[t["index"]]
        return tracks

    try:
        client = genai.Client(api_key=api_key)
        compact = [
            {
                "index": t["index"],
                "track": t["track_name"],
                "artist": t["track_artist"],
                "energy": round(t["energy"], 2),
                "valence": round(t["valence"], 2),
            }
            for t in tracks[:9]
        ]
        prompt = (
            f"User mood: '{vibe_prompt}'. Write a natural, human 10-word music note for why each song fits "
            f"this mood without mentioning AI or scores. Return JSON list with 'index' and 'note'.\n{json.dumps(compact)}"
        )
        resp = client.models.generate_content(
            model="gemini-flash-lite-latest",
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3),
        )
        reason_map = {item["index"]: item["note"] for item in json.loads(resp.text)}
        _cache[cache_key] = reason_map
        for t in tracks:
            if t["index"] in reason_map:
                t["live_note"] = reason_map[t["index"]]
    except Exception:
        pass
    return tracks

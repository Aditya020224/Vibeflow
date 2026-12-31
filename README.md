# 🎵 VibeFlow AI — Multilingual Music & Voice Discovery Engine

**Live App:** [https://vibeflow-g5zw.onrender.com](https://vibeflow-g5zw.onrender.com/)  
**Interactive API Docs:** [https://vibeflow-g5zw.onrender.com/docs](https://vibeflow-g5zw.onrender.com/docs)


VibeFlow is a production-ready AI music discovery web application and REST API that matches tracks by **natural mood, scene, partial lyrics, or live voice input** across **13,700+ indexed tracks** and live regional catalogs with **sub-50ms search latency**.

---

## ✨ Key Features
- **Hybrid RAG Retrieval Engine:** Combines dense **FAISS** audio-feature vector similarity with sparse **TF-IDF** lexical scoring using **Reciprocal Rank Fusion (RRF)** so mood queries match energy, valence, and tempo accurately.
- **Multilingual Gemini Voice Search (`EN / HI / MR`):** Built-in browser speech recognition paired with a **Google Gemini (`gemini-2.5-flash`)** query interpreter (`/voice/interpret`) that translates spoken English, Hindi, and Marathi phrases (including half-remembered lyrics) into clean music queries.
- **Live Catalog Enrichment & 30s Audio Previews:** Dynamically enriches recommendations with album artwork, metadata, and instant 30-second audio previews with TTL caching.
- **Full-Stack Interactive UI:** Features a custom audio player with spectrum visualizer, Hidden Gems filter, Custom Mix builder, Dark/Vinyl/Light themes, and real-time visitor analytics (`/analytics`).

---

## 🏗️ System Architecture

```text
User (Web UI / Voice Mic)
        │
        ├──► /voice/interpret ──► Google Gemini API (EN/HI/MR Lyric & Mood Normalization)
        │
        └──► /recommend/vibe  ──► Hybrid Retrieval Engine
                                      ├── Dense Search: FAISS Index (Audio Features)
                                      ├── Sparse Search: TF-IDF Vectorizer (Metadata/Lyrics)
                                      └── Reciprocal Rank Fusion (RRF) + Live Preview Enrichment
```

---

## 🚀 API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/recommend/vibe` | Hybrid mood/scene discovery (`prompt`, `count`, `hidden_gems`) |
| `GET` | `/search` | Direct song & artist search across live and indexed catalogs |
| `GET` | `/voice/interpret` | Gemini-powered multilingual voice/lyric query normalization |
| `GET` | `/recommend/similar/{id}` | Content-based nearest-neighbor recommendations |
| `GET` | `/health` | Service health check & catalog diagnostics |

---

## 🛠️ Tech Stack & Deployment
- **Backend:** Python, FastAPI, Uvicorn, Pydantic
- **AI & Search:** FAISS (`faiss-cpu`), Scikit-Learn (TF-IDF), Google Gemini API, CacheTools (TTL Cache)
- **Frontend:** Vanilla HTML5, CSS3, JavaScript (Web Speech API, HTML5 Audio Visualizer)
- **DevOps:** Docker, GitHub CI/CD, Render Cloud Hosting

---

## 💻 Local Setup

```bash
git clone https://github.com/Aditya020224/Vibeflow
cd Vibeflow
pip install -r requirements.txt
uvicorn app.main:app --reload
```


import os
import faiss
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

class HybridMusicEngine:
    def __init__(self, artifacts_dir: str = "artifacts"):
        self.df = pd.read_parquet(os.path.join(artifacts_dir, "tracks.parquet"))
        self.audio_index = faiss.read_index(os.path.join(artifacts_dir, "audio.faiss"))
        corpus = (
            self.df["track_name"].fillna("") + " "
            + self.df["track_artist"].fillna("") + " "
            + self.df["playlist_genre"].fillna("") + " "
            + self.df["lyrics"].fillna("").str.slice(0, 300)
        )
        self.vectorizer = TfidfVectorizer(stop_words="english", max_features=12000)
        self.tfidf_matrix = self.vectorizer.fit_transform(corpus)

    @staticmethod
    def _rrf_merge(ranked_lists: list, k: int = 60) -> list:
        scores = {}
        for ranked in ranked_lists:
            for rank, idx in enumerate(ranked):
                scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank + 1)
        return sorted(scores.items(), key=lambda x: x[1], reverse=True)

    def search_tracks(self, query: str, limit: int = 10) -> list:
        mask = (
            self.df["track_name"].str.contains(query, case=False, na=False)
            | self.df["track_artist"].str.contains(query, case=False, na=False)
        )
        matches = self.df[mask].sort_values(by="track_popularity", ascending=False).head(limit).copy()
        matches["index"] = matches.index
        return matches[["index", "track_name", "track_artist", "playlist_genre", "track_popularity"]].to_dict(orient="records")

    def recommend_by_vibe(self, prompt: str, count: int = 6, hidden_gems: bool = False) -> list:
        q_vec = self.vectorizer.transform([prompt])
        sims = linear_kernel(q_vec, self.tfidf_matrix).flatten()
        text_ids = np.argsort(sims)[::-1][: count * 6].tolist()
        anchor_idx = text_ids[0] if text_ids else 0

        anchor_vec = self.audio_index.reconstruct(int(anchor_idx)).reshape(1, -1)
        _, audio_ids = self.audio_index.search(anchor_vec, count * 6)
        audio_candidates = [int(i) for i in audio_ids[0] if i >= 0]

        merged = self._rrf_merge([text_ids, audio_candidates])[: count * 3]
        results = self.df.iloc[[idx for idx, _ in merged]].copy()
        results["index"] = [idx for idx, _ in merged]
        results["rrf_score"] = [round(score, 4) for _, score in merged]
        results = results.sort_values(by="track_popularity", ascending=hidden_gems).head(count)
        return results.to_dict(orient="records")

    def recommend_by_track(self, track_index: int, count: int = 6, hidden_gems: bool = False) -> list:
        a_vec = self.audio_index.reconstruct(track_index).reshape(1, -1)
        _, a_ids = self.audio_index.search(a_vec, count * 5)
        sims = linear_kernel(self.tfidf_matrix[track_index], self.tfidf_matrix).flatten()
        t_ids = [int(i) for i in np.argsort(sims)[::-1][: count * 5] if i != track_index]

        merged = self._rrf_merge([[int(i) for i in a_ids[0] if i != track_index], t_ids])[: count * 2]
        results = self.df.iloc[[idx for idx, _ in merged]].copy()
        results["index"] = [idx for idx, _ in merged]
        results["rrf_score"] = [round(score, 4) for _, score in merged]
        results = results.sort_values(by="track_popularity", ascending=hidden_gems).head(count)
        return results.to_dict(orient="records")

"""CLIP text/image embeddings (OpenAI CLIP ViT-B/32, MIT) via ONNX Runtime.

fastembed is Apache-2.0, onnxruntime is MIT. No torch, no GPU, no API key.
"""
import hashlib
import json
import os

import numpy as np

TEXT_MODEL = "Qdrant/clip-ViT-B-32-text"
VISION_MODEL = "Qdrant/clip-ViT-B-32-vision"


class ClipEmbedder:
    def __init__(self, text_model=TEXT_MODEL, vision_model=VISION_MODEL):
        self._te = None
        self._ie = None
        self.text_model = text_model
        self.vision_model = vision_model

    @property
    def te(self):
        if self._te is None:
            from fastembed import TextEmbedding
            self._te = TextEmbedding(model_name=self.text_model)
        return self._te

    @property
    def ie(self):
        if self._ie is None:
            from fastembed import ImageEmbedding
            self._ie = ImageEmbedding(model_name=self.vision_model)
        return self._ie

    def embed_texts(self, texts):
        v = np.array(list(self.te.embed(list(texts))), dtype=np.float32)
        return _norm(v)

    def embed_images(self, paths, batch=8):
        out = []
        for i in range(0, len(paths), batch):
            chunk = list(paths[i:i + batch])
            out.append(np.array(list(self.ie.embed(chunk)), dtype=np.float32))
        v = np.concatenate(out, axis=0) if out else np.zeros((0, 512), np.float32)
        return _norm(v)


def _norm(v):
    n = np.linalg.norm(v, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return v / n


def keyframe_times(scene, per_scene=3):
    """Evenly spaced sample points inside a scene (avoids the first/last frame)."""
    s, e = scene["start"], scene["end"]
    d = max(0.001, e - s)
    per_scene = max(1, int(per_scene))
    fracs = [(i + 1) / (per_scene + 1) for i in range(per_scene)]
    return [s + d * f for f in fracs]


def cache_key(film_path, scenes, per_scene, model=VISION_MODEL):
    st = os.stat(film_path)
    payload = json.dumps({
        "size": st.st_size, "mtime": int(st.st_mtime),
        "scenes": [(round(s["start"], 3), round(s["end"], 3)) for s in scenes],
        "per": per_scene, "model": model}, sort_keys=True)
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


def scene_embeddings(film_path, scenes, embedder, cache_dir, per_scene=3,
                     work_dir=None, progress=None):
    """One embedding per scene = mean of its keyframe embeddings."""
    from .media import extract_frame
    os.makedirs(cache_dir, exist_ok=True)
    ck = cache_key(film_path, scenes, per_scene)
    cache = os.path.join(cache_dir, "scenes_%s.npz" % ck)
    if os.path.exists(cache) and "kf_emb" in np.load(cache, allow_pickle=True).files:
        d = np.load(cache, allow_pickle=True)
        kf = {int(k): v for k, v in json.loads(str(d["kf_json"])).items()}
        return d["emb"], kf, d["kf_emb"], d["kf_owner"]
    work_dir = work_dir or os.path.join(cache_dir, "kf_%s" % ck)
    os.makedirs(work_dir, exist_ok=True)
    frames, owner = [], []
    for sc in scenes:
        for k, t in enumerate(keyframe_times(sc, per_scene)):
            p = os.path.join(work_dir, "s%04d_%d.jpg" % (sc["id"], k))
            extract_frame(film_path, t, p, width=384)
            frames.append(p)
            owner.append(sc["id"])
    emb = embedder.embed_images(frames)
    kf_emb = emb.copy()
    kf_owner = np.array(owner, dtype=np.int32)
    n = len(scenes)
    per = np.zeros((n, emb.shape[1]), np.float32)
    cnt = np.zeros(n, np.float32)
    for e, sid in zip(emb, owner):
        per[sid] += e
        cnt[sid] += 1
    cnt[cnt == 0] = 1
    per /= cnt[:, None]
    per = _norm(per)
    kf = {sc["id"]: keyframe_times(sc, per_scene) for sc in scenes}
    np.savez(cache, emb=per, kf_json=json.dumps({str(k): v for k, v in kf.items()}),
             kf_emb=kf_emb, kf_owner=kf_owner)
    if progress:
        progress(len(frames))
    return per, kf, kf_emb, kf_owner

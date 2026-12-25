"""One-pass visual index of the film.

A single ffmpeg decode pass extracts frames on a fixed time grid (constant
memory, no per-scene seeking), then CLIP embeds them in resumable batches.
Each scene is scored by the best matching frame inside it.
"""
import os

import numpy as np

from . import media


def grid_step(duration, max_frames=3000, min_step=0.5):
    return max(min_step, float(duration) / float(max_frames))


def extract_grid(film, duration, out_dir, step, width=320, on_progress=None):
    """ffmpeg fps filter -> one frame every `step` seconds. Returns [(t, path)]."""
    os.makedirs(out_dir, exist_ok=True)
    files = sorted(f for f in os.listdir(out_dir) if f.startswith("g_") and f.endswith(".jpg"))
    n_expected = int(duration / step) + 1
    if len(files) >= n_expected - 1 and files:
        return [(i * step, os.path.join(out_dir, f)) for i, f in enumerate(files)]
    pattern = os.path.join(out_dir, "g_%06d.jpg")
    media.run([media.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", film,
               "-vf", "fps=1/%.4f,scale=%d:-2" % (step, width), "-q:v", "4", pattern])
    files = sorted(f for f in os.listdir(out_dir) if f.startswith("g_") and f.endswith(".jpg"))
    out = [(i * step, os.path.join(out_dir, f)) for i, f in enumerate(files)]
    if on_progress:
        on_progress(len(out), len(out))
    return out


def scene_frame_map(scenes, frames):
    owner = []
    j = 0
    for t, _ in frames:
        while j < len(scenes) - 1 and t >= scenes[j]["end"]:
            j += 1
        if scenes[j]["start"] - 0.001 <= t <= scenes[j]["end"] + 0.001:
            owner.append(scenes[j]["id"])
        else:
            owner.append(-1)
    return np.array(owner, dtype=np.int32)


def build_index(film, scenes, embedder, cache_dir, duration, max_frames=3000,
                width=320, on_progress=None):
    os.makedirs(cache_dir, exist_ok=True)
    step = grid_step(duration, max_frames=max_frames)
    grid_dir = os.path.join(cache_dir, "grid_%.3f" % step)
    frames = extract_grid(film, duration, grid_dir, step, width=width)
    owner = scene_frame_map(scenes, frames)

    emb_path = os.path.join(cache_dir, "grid_emb_%.3f.npz" % step)
    E = None
    if os.path.exists(emb_path):
        d = np.load(emb_path)
        if d["emb"].shape[0] == len(frames):
            E = d["emb"]
    if E is None:
        chunks, batch, done = [], 16, 0
        for i in range(0, len(frames), batch):
            paths = [p for _, p in frames[i:i + batch]]
            chunks.append(embedder.embed_images(paths, batch=batch))
            done += len(paths)
            if on_progress:
                on_progress(done, len(frames))
        E = np.concatenate(chunks, axis=0) if chunks else np.zeros((0, 512), np.float32)
        np.savez(emb_path, emb=E)
    elif on_progress:
        on_progress(len(frames), len(frames))

    n = len(scenes)
    sums = np.zeros((n, E.shape[1]), np.float32)
    counts = np.zeros(n, np.float32)
    for e, sid in zip(E, owner):
        if sid < 0:
            continue
        sums[sid] += e
        counts[sid] += 1
    counts[counts == 0] = 1
    scene_emb = sums / counts[:, None]
    norm = np.linalg.norm(scene_emb, axis=1, keepdims=True)
    norm[norm == 0] = 1
    scene_emb /= norm
    return {"scene_emb": scene_emb, "frame_emb": E, "frame_owner": owner,
            "frame_times": np.array([t for t, _ in frames], np.float32), "step": step}

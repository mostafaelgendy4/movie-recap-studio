"""Film -> scene list (PySceneDetect, BSD-3)."""


def detect_scenes(video_path, threshold=27.0, downscale=3, min_scene_len=0.9,
                  max_seconds=0.0, fps=24.0, progress=None, start=None, end=None):
    """progress(done_frames, total_frames) is called while detecting."""
    from scenedetect import open_video, SceneManager, ContentDetector
    video = open_video(video_path)
    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=float(threshold),
                                    min_scene_len=max(2, int(round(min_scene_len * (fps or 24.0))))))
    try:
        sm.downscale = max(1, int(downscale))
    except Exception:
        pass
    total = 0
    try:
        total = video.duration.get_frames() if video.duration is not None else 0
    except Exception:
        total = 0
    kw = {"show_progress": False}
    if progress:
        def _cb(img, num):
            progress(num, total)
        kw["callback"] = _cb
    if start and start > 0:
        try:
            from scenedetect import FrameTimecode
            video.seek(FrameTimecode(start, fps=fps or 24.0))
        except Exception:
            pass
    if end and start is not None and end > start:
        kw["duration"] = float(end - start)
    elif max_seconds and max_seconds > 0:
        kw["duration"] = float(max_seconds)
    sm.detect_scenes(video, **kw)
    scenes = []
    for a, b in sm.get_scene_list():
        s, e = a.get_seconds(), b.get_seconds()
        if e - s <= 0.05:
            continue
        scenes.append({"id": len(scenes), "start": s, "end": e, "dur": e - s})
    return scenes

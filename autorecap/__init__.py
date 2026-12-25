"""AutoRecap Studio - automatic movie-recap editor.

narration audio -> transcript (faster-whisper) -> film scenes (PySceneDetect)
-> CLIP embeddings -> semantic shot matching -> EDL -> ffmpeg render -> MP4
"""
__version__ = "0.1.0"

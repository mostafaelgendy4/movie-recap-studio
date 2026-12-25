"""Thin wrappers around ffmpeg/ffprobe."""
import json
import os
import shutil
import subprocess

FFMPEG = os.environ.get("AUTORECAP_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = os.environ.get("AUTORECAP_FFPROBE") or shutil.which("ffprobe") or "ffprobe"


class FFmpegError(RuntimeError):
    pass


def run(cmd, cwd=None):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, cwd=cwd)
    if p.returncode != 0:
        tail = "\n".join((p.stderr or "").strip().splitlines()[-12:])
        raise FFmpegError("command failed (%d): %s\n%s" % (p.returncode, " ".join(cmd[:8]), tail))
    return p


def run_progress(cmd, duration, on_progress, cwd=None):
    """Run ffmpeg with -progress and report 0..1 as it encodes."""
    cmd = list(cmd)
    idx = cmd.index("-filter_complex") if "-filter_complex" in cmd else len(cmd)
    cmd = cmd[:idx] + ["-progress", "pipe:1", "-nostats"] + cmd[idx:]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, cwd=cwd)
    last = 0.0
    for line in p.stdout:
        line = line.strip()
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=")[1])
            except ValueError:
                continue
            sec = us / 1e6
            if duration and sec > last:
                last = sec
                on_progress(min(0.99, sec / duration))
    err = p.stderr.read()
    p.wait()
    if p.returncode != 0:
        tail = "\n".join((err or "").strip().splitlines()[-12:])
        raise FFmpegError("ffmpeg failed (%d)\n%s" % (p.returncode, tail))
    on_progress(1.0)
    return p


def probe(path):
    p = run([FFPROBE, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path])
    d = json.loads(p.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    if v is None:
        return {"duration": float(d["format"].get("duration", 0.0)), "width": 0, "height": 0,
                "fps": 0.0, "has_audio": a is not None, "codec": None, "audio_only": True}
    fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "25/1"
    num, den = (fr.split("/") + ["1"])[:2]
    try:
        fps = float(num) / float(den or 1)
    except Exception:
        fps = 25.0
    return {
        "duration": float(d["format"].get("duration", 0.0)),
        "width": int(v["width"]),
        "height": int(v["height"]),
        "fps": fps if fps > 0 else 25.0,
        "has_audio": a is not None,
        "codec": v["codec_name"],
        "audio_only": False,
    }


def extract_frame(path, t, out_path, width=384):
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
         "-ss", "%.3f" % max(0.0, t), "-i", path, "-frames:v", "1",
         "-vf", "scale=%d:-2" % width, "-q:v", "3", out_path])
    return out_path


def extract_clip(src, start, dur, out_path, vf, fps, crf=18):
    """Cut [start, start+dur) from src, apply vf, re-encode (frame accurate)."""
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
           "-ss", "%.3f" % max(0.0, start), "-i", src, "-t", "%.3f" % dur,
           "-an", "-sn"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(crf), "-pix_fmt", "yuv420p", out_path]
    run(cmd)
    return out_path


def concat(parts, out_path, workdir):
    lst = os.path.join(workdir, "concat.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write("file '%s'\n" % os.path.abspath(p).replace("'", "'\\''"))
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
         "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out_path])
    return out_path


def measure_loudness(path):
    """Integrated loudness + true peak from ffmpeg's loudnorm analysis pass."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", path,
                        "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    txt = p.stderr or ""
    i, j = txt.rfind("{"), txt.rfind("}")
    out = {"input_i": None, "input_tp": None, "input_lra": None}
    if i != -1 and j != -1:
        try:
            d = json.loads(txt[i:j + 1])
            out = {"input_i": float(d.get("input_i", "nan")),
                   "input_tp": float(d.get("input_tp", "nan")),
                   "input_lra": float(d.get("input_lra", "nan"))}
        except Exception:
            pass
    return out

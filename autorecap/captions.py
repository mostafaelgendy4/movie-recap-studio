"""Burned-in captions: narration beats -> ASS subtitle file."""
import os


def _ts(t):
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def _chunks(words, fallback_text, max_chars=42, max_seconds=2.6):
    """Group word timings into caption lines."""
    if not words:
        return []
    lines, cur = [], []
    for w in words:
        cand = (" ".join(x["word"] for x in cur + [w])).strip()
        dur = w["end"] - cur[0]["start"] if cur else (w["end"] - w["start"])
        if cur and (len(cand) > max_chars or dur > max_seconds):
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
        if w["word"].endswith((".", "!", "?", "…", ",", "؟")) and len(cur) >= 2:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    return [{"start": l[0]["start"], "end": l[-1]["end"],
             "text": " ".join(x["word"] for x in l).strip()} for l in lines if l]


def build_ass(beats, rules, out_path):
    W, H = rules.out_w, rules.out_h
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: %d
PlayResY: %d
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,%s,%d,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,0,0,0,0,100,100,0.4,0,1,3,%d,2,72,72,%d,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" % (W, H, rules.caption_font, rules.caption_size, rules.caption_shadow, rules.caption_margin_v)

    events = []
    for b in beats:
        lines = _chunks(b.get("words") or [], b["text"],
                        max_chars=rules.caption_max_chars,
                        max_seconds=rules.caption_max_seconds)
        if not lines:
            txt = (b["text"] or "").strip()
            if txt:
                lines = [{"start": b["start"], "end": b["end"], "text": txt}]
        for ln in lines:
            text = ln["text"].replace("\n", " ").replace("{", "(").replace("}", ")")
            if not text:
                continue
            events.append("Dialogue: 0,%s,%s,Default,,0,0,0,,%s"
                          % (_ts(ln["start"]), _ts(ln["end"]), text))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return out_path, len(events)

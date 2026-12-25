"""Turn narration text into something CLIP can match well.

CLIP was trained on short caption-like phrases, so long narrative sentences and
raw transcripts both match poorly. We keep the sentence for context, add a
keyword variant, and average several prompt templates (prompt ensembling).
"""
import re

STOP = set("""a an the and or but if then than that this these those of in on at to for with from by
as is are was were be been being it its he she they them his her their our your my we you i
him us do does did doing have has had having will would can could should shall may might must
not no nor so very just about into over under out up down off again more most other some any
there here when where while who whom which what how why all both each few own same too also
""".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")


def keywords(text, max_words=12):
    words = [w.lower() for w in _WORD.findall(text or "")]
    keep = [w for w in words if w not in STOP and len(w) > 2]
    if not keep:
        keep = words[:max_words]
    return " ".join(keep[:max_words])


def prompt_ensemble(text):
    t = (text or "").strip().rstrip(".")
    return ["a photo of %s" % t,
            "%s, a scene from a movie" % t,
            "a cinematic still showing %s" % t]

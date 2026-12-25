"""Live local web UI: upload, watch every stage, preview the montage, export."""
import json
import os
import queue as queuelib
import threading
import time
import traceback
import uuid

from flask import Flask, Response, jsonify, request, send_file

from .config import EditRules
from .pipeline import STAGES, Job

HERE = os.path.dirname(os.path.abspath(__file__))


class Worker:
    """One job at a time: keeps the UI responsive and stops CPU thrash."""

    def __init__(self, store):
        self.store = store
        self.q = queuelib.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, jid):
        self.q.put(jid)

    def _loop(self):
        while True:
            jid = self.q.get()
            try:
                self.store.run(jid)
            except Exception:
                pass
            finally:
                self.q.task_done()


class JobStore:
    def __init__(self, root):
        self.root = root
        self.jobs = {}
        self.lock = threading.Lock()

    def new(self, **kw):
        jid = uuid.uuid4().hex[:12]
        work = os.path.join(self.root, "work", jid)
        out = os.path.join(self.root, "outputs")
        os.makedirs(out, exist_ok=True)
        job = Job(jid, kw["film"], kw["narration"], kw.get("music"), work, out,
                  rules=kw.get("rules"), emit=None)
        st = {"events": [], "cond": threading.Condition(), "job": job, "running": False, "queued": True, "cancel": False,
              "started": time.time(), "stages": {k: {"pct": 0.0, "detail": "", "done": False}
                                                 for k, _ in STAGES}}
        job.emit = lambda e: self.push(jid, e)
        self.jobs[jid] = st
        return jid

    def push(self, jid, event):
        st = self.jobs[jid]
        with st["cond"]:
            event["seq"] = len(st["events"])
            st["events"].append(event)
            if event.get("type") == "stage":
                s = st["stages"].setdefault(event["key"], {"pct": 0, "detail": "", "done": False})
                s["pct"] = event.get("pct", 0)
                s["detail"] = event.get("detail", "")
                s["done"] = event.get("pct", 0) >= 1.0
            if event.get("type") in ("error", "done", "final"):
                st["running"] = False
            st["cond"].notify_all()

    def run(self, jid):
        st = self.jobs[jid]
        st["running"] = True
        st["queued"] = False
        st["job"].should_cancel = lambda: st["cancel"]
        try:
            st["job"].run()
        except Exception:
            self.push(jid, {"type": "error", "stage": st["job"].stage,
                            "message": "خطأ غير متوقع", "trace": traceback.format_exc()[-2000:]})
        finally:
            st["running"] = False

    def snapshot(self, jid):
        st = self.jobs[jid]
        return {"id": jid, "running": st["running"], "stages": st["stages"],
                "error": st["job"].error, "stats": st["job"].stats,
                "seq": len(st["events"])}


def create_app(root=None, demo=None):
    root = root or os.environ.get("AUTORECAP_HOME") or os.path.abspath(".")
    for d in ("uploads", "outputs", "work"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    app = Flask(__name__)
    store = JobStore(root)
    app.config["STORE"] = store
    worker = Worker(store)
    app.config["WORKER"] = worker
    app.config["ROOT"] = root
    app.config["RULES"] = EditRules()
    app.config["DEMO"] = demo or {}

    @app.get("/")
    def index():
        with open(os.path.join(HERE, "ui.html"), encoding="utf-8") as f:
            html = f.read()
        demo_ready = bool(app.config["DEMO"].get("film"))
        return Response(html.replace("__DEMO_READY__", "true" if demo_ready else "false")
                        .replace("__RULES_JSON__", json.dumps(app.config["RULES"].to_dict(), indent=2)),
                        mimetype="text/html")

    @app.post("/api/upload")
    def upload():
        kind = request.form.get("kind", "film")
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify({"error": "مفيش ملف"}), 400
        safe = os.path.basename(f.filename).replace(" ", "_")
        path = os.path.join(root, "uploads", "%s_%s" % (kind, safe))
        f.save(path)
        return jsonify({"path": path, "name": safe,
                        "size_mb": round(os.path.getsize(path) / 1e6, 1)})

    @app.post("/api/rules")
    def rules():
        d = request.get_json(force=True, silent=True) or {}
        try:
            app.config["RULES"] = EditRules.from_dict(d)
        except Exception as e:
            return jsonify({"error": "إعدادات غير صحيحة: %s" % e}), 400
        return jsonify(app.config["RULES"].to_dict())

    @app.post("/api/start")
    def start():
        d = request.get_json(force=True, silent=True) or {}
        if d.get("demo"):
            demo = app.config["DEMO"]
            film, narration = demo.get("film"), demo.get("narration")
            if not film or not os.path.exists(film):
                return jsonify({"error": "مادة الاختبار مش موجودة على الجهاز"}), 400
        else:
            film, narration = d.get("film"), d.get("narration")
            if not film or not os.path.exists(film):
                return jsonify({"error": "ارفع ملف الفيلم الأول"}), 400
            if not narration or not os.path.exists(narration):
                return jsonify({"error": "ارفع ملف صوت التعليق الأول"}), 400
        music = d.get("music") or None
        if music and not os.path.exists(music):
            music = None
        rules = app.config["RULES"]
        jid = store.new(film=film, narration=narration, music=music, rules=rules)
        worker.submit(jid)
        return jsonify({"job": jid})

    @app.get("/api/current")
    def current():
        with store.lock:
            ids = list(store.jobs.keys())
        if not ids:
            return jsonify({"job": None})
        jid = ids[-1]
        st = store.jobs[jid]
        return jsonify({"job": jid, "running": st["running"],
                        "error": st["job"].error, "stats": st["job"].stats})

    @app.get("/api/poll/<jid>")
    def poll(jid):
        if jid not in store.jobs:
            return jsonify({"error": "no such job"}), 404
        st = store.jobs[jid]
        since = int(request.args.get("since", 0) or 0)
        with st["cond"]:
            evs = st["events"][since:]
            running = st["running"]
            queued = st.get("queued", False)
            cancel = st.get("cancel", False)
        return jsonify({"events": evs, "running": running, "queued": queued,
                        "cancel": cancel, "seq": since + len(evs)})

    @app.post("/api/cancel/<jid>")
    def cancel(jid):
        if jid not in store.jobs:
            return jsonify({"error": "no such job"}), 404
        store.jobs[jid]["cancel"] = True
        return jsonify({"cancelled": True})

    @app.post("/api/upload/init")
    def upload_init():
        d = request.get_json(force=True, silent=True) or {}
        kind = d.get("kind", "film")
        name = os.path.basename(d.get("name") or "upload.bin")
        token = uuid.uuid4().hex[:16]
        path = os.path.join(root, "uploads", "%s_%s_%s" % (kind, token, name))
        open(path, "wb").close()
        return jsonify({"upload_id": token, "path": path})

    @app.post("/api/upload/chunk")
    def upload_chunk():
        token = request.form.get("upload_id")
        path = request.form.get("path")
        if not token or not path or not os.path.exists(path):
            return jsonify({"error": "bad upload"}), 400
        f = request.files.get("chunk")
        if not f:
            return jsonify({"error": "no chunk"}), 400
        with open(path, "ab") as fh:
            fh.write(f.read())
        return jsonify({"size": os.path.getsize(path)})

    @app.post("/api/upload/complete")
    def upload_complete():
        d = request.get_json(force=True, silent=True) or {}
        path = d.get("path")
        if not path or not os.path.exists(path):
            return jsonify({"error": "upload missing"}), 400
        return jsonify({"path": path, "size_mb": round(os.path.getsize(path) / 1e6, 1)})

    @app.get("/api/state/<jid>")
    def state(jid):
        if jid not in store.jobs:
            return jsonify({"error": "مفيش مهمة بالرقم ده"}), 404
        return jsonify(store.snapshot(jid))

    @app.get("/api/events/<jid>")
    def events(jid):
        if jid not in store.jobs:
            return jsonify({"error": "مفيش مهمة بالرقم ده"}), 404
        st = store.jobs[jid]

        since = int(request.args.get("since", 0) or 0)

        def gen():
            i = since
            last_ping = time.time()
            while True:
                with st["cond"]:
                    if i >= len(st["events"]):
                        st["cond"].wait(timeout=10)
                    batch = st["events"][i:]
                if batch:
                    for e in batch:
                        yield "data: %s\n\n" % json.dumps(e, ensure_ascii=False)
                        i += 1
                    last_ping = time.time()
                elif time.time() - last_ping > 8:
                    yield ": ping\n\n"
                    last_ping = time.time()
                if not st["running"] and i >= len(st["events"]):
                    break

        return Response(gen(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/media/<jid>/<path:rel>")
    def media_file(jid, rel):
        if jid not in store.jobs:
            return jsonify({"error": "not found"}), 404
        path = os.path.join(store.jobs[jid]["job"].workdir, rel)
        if not os.path.exists(path):
            return jsonify({"error": "not found"}), 404
        return send_file(path, conditional=True)

    @app.get("/api/download/<jid>")
    def download(jid):
        if jid not in store.jobs:
            return jsonify({"error": "not found"}), 404
        j = store.jobs[jid]["job"]
        if not j.final_path or not os.path.exists(j.final_path):
            return jsonify({"error": "الفيديو لسه بيتجهز"}), 404
        return send_file(j.final_path, as_attachment=True,
                         download_name="recap_%s.mp4" % jid, conditional=True)

    @app.get("/api/watch/<jid>")
    def watch(jid):
        if jid not in store.jobs:
            return jsonify({"error": "not found"}), 404
        j = store.jobs[jid]["job"]
        if not j.final_path or not os.path.exists(j.final_path):
            return jsonify({"error": "الفيديو لسه بيتجهز"}), 404
        return send_file(j.final_path, conditional=True)

    @app.get("/api/outputs")
    def outputs():
        d = os.path.join(root, "outputs")
        items = []
        for f in sorted(os.listdir(d), reverse=True):
            if f.endswith(".mp4"):
                p = os.path.join(d, f)
                items.append({"name": f, "size_mb": round(os.path.getsize(p) / 1e6, 1),
                              "mtime": int(os.path.getmtime(p))})
        return jsonify({"items": items})

    return app

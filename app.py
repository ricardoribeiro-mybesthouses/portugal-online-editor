"""
app.py - Portugal Online Editor (plataforma)
Dashboard web (mobile + desktop) com login, upload de takes, biblioteca de
vídeos com miniatura e download. Edição automática por IA heurística:
por padrão preserva os takes quase inteiros (para não cortar frases no
meio); há uma opção para ligar o corte automático de trechos escuros/com
erro/silêncio longo.

Rodar:
    pip install -r requirements.txt
    python3 app.py
Depois abrir http://localhost:8088 (desktop) ou http://<ip-da-rede>:8088 (mobile).

Senha padrão de acesso: definida em APP_PASSWORD abaixo (troque à vontade).
"""
import json
import os
import threading
import time
import uuid
from functools import wraps

from flask import (Flask, jsonify, request, send_from_directory,
                    render_template, session, redirect, url_for)

import pipeline

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JOBS_DIR = os.path.join(BASE_DIR, "jobs")
os.makedirs(JOBS_DIR, exist_ok=True)
INDEX_PATH = os.path.join(BASE_DIR, "jobs_index.json")

# ---------------------------------------------------------------------------
# Configuração simples de acesso
# ---------------------------------------------------------------------------
APP_PASSWORD = os.environ.get("PORTUGAL_EDITOR_PASSWORD", "SaboresDoCampo2026")
SECRET_KEY = os.environ.get("PORTUGAL_EDITOR_SECRET", "troque-esta-chave-" + uuid.uuid4().hex)

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024 * 1024  # 4GB
app.secret_key = SECRET_KEY

JOBS = {}  # job_id -> dict em memória (durante o processamento)

CATEGORY_ORDER = ["fachada", "cardapio", "couvert", "entrada", "prato", "vinho", "sobremesa", "outro"]
CATEGORY_LABELS = {
    "fachada": "Fachada / Ambiente",
    "cardapio": "Cardápio",
    "couvert": "Couvert",
    "entrada": "Entrada",
    "prato": "Prato principal",
    "vinho": "Vinho",
    "sobremesa": "Sobremesa",
    "outro": "Outro",
}


def job_dir(job_id):
    d = os.path.join(JOBS_DIR, job_id)
    os.makedirs(d, exist_ok=True)
    os.makedirs(os.path.join(d, "raw"), exist_ok=True)
    os.makedirs(os.path.join(d, "trim"), exist_ok=True)
    os.makedirs(os.path.join(d, "thumbs"), exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# Biblioteca (persistência simples em JSON)
# ---------------------------------------------------------------------------

def load_index():
    if not os.path.exists(INDEX_PATH):
        return []
    try:
        with open(INDEX_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_to_index(entry):
    items = load_index()
    items = [i for i in items if i["job_id"] != entry["job_id"]]
    items.insert(0, entry)
    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Autenticação simples (senha compartilhada)
# ---------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        pwd = request.form.get("password", "")
        if pwd == APP_PASSWORD:
            session["logged_in"] = True
            nxt = request.args.get("next") or url_for("home")
            return redirect(nxt)
        error = "Senha incorreta."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Páginas
# ---------------------------------------------------------------------------

@app.route("/")
@login_required
def home():
    items = load_index()
    return render_template("home.html", total_videos=len(items))


@app.route("/novo")
@login_required
def novo():
    return render_template("index.html")


@app.route("/biblioteca")
@login_required
def biblioteca():
    items = load_index()
    return render_template("library.html", items=items)


@app.route("/api/trends")
@login_required
def api_trends():
    with open(os.path.join(BASE_DIR, "trends.json"), encoding="utf-8") as f:
        return jsonify(json.load(f))


@app.route("/api/categories")
@login_required
def api_categories():
    return jsonify([{"id": c, "label": CATEGORY_LABELS[c]} for c in CATEGORY_ORDER])


@app.route("/api/library")
@login_required
def api_library():
    return jsonify(load_index())


# ---------------------------------------------------------------------------
# Upload + análise
# ---------------------------------------------------------------------------

@app.route("/api/jobs", methods=["POST"])
@login_required
def create_job():
    job_id = uuid.uuid4().hex[:10]
    d = job_dir(job_id)
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "Nenhum arquivo enviado"}), 400

    clips = []
    for i, f in enumerate(files):
        ext = os.path.splitext(f.filename)[1] or ".mp4"
        clip_id = f"clip{i:02d}"
        raw_path = os.path.join(d, "raw", clip_id + ext)
        f.save(raw_path)
        clips.append({
            "clip_id": clip_id,
            "filename": f.filename,
            "raw_path": raw_path,
            "category": "outro",
            "caption": "",
            "status": "uploaded",
        })

    JOBS[job_id] = {
        "id": job_id,
        "dir": d,
        "clips": clips,
        "status": "uploaded",
        "orientation": "vertical",
        "sensitivity": "medio",
        "auto_cut": False,
        "final_path": None,
        "error": None,
        "created_at": time.time(),
    }
    return jsonify({"job_id": job_id, "clips": [c["clip_id"] for c in clips]})


def _analyze_job(job_id, sensitivity, auto_cut):
    job = JOBS[job_id]
    job["status"] = "analisando"
    try:
        for clip in job["clips"]:
            clip["status"] = "analisando"
            result = pipeline.analyze_clip_fast(clip["raw_path"], sensitivity=sensitivity, auto_cut=auto_cut)
            clip["analysis"] = result
            thumb_path = os.path.join(job["dir"], "thumbs", clip["clip_id"] + ".jpg")
            pipeline.make_thumbnail(clip["raw_path"], thumb_path, t=min(1.0, result["duration_original"] / 2))
            clip["thumb"] = f"/api/jobs/{job_id}/thumb/{clip['clip_id']}"
            clip["status"] = "analisado"
        job["status"] = "analisado"
    except Exception as e:
        job["status"] = "erro"
        job["error"] = str(e)


@app.route("/api/jobs/<job_id>/analyze", methods=["POST"])
@login_required
def analyze_job(job_id):
    if job_id not in JOBS:
        return jsonify({"error": "job não encontrado"}), 404
    data = request.get_json(silent=True) or {}
    sensitivity = data.get("sensitivity", "medio")
    auto_cut = bool(data.get("auto_cut", False))
    JOBS[job_id]["sensitivity"] = sensitivity
    JOBS[job_id]["auto_cut"] = auto_cut
    t = threading.Thread(target=_analyze_job, args=(job_id, sensitivity, auto_cut), daemon=True)
    t.start()
    return jsonify({"status": "iniciado"})


def _serialize_clip(clip):
    out = {
        "clip_id": clip["clip_id"],
        "filename": clip["filename"],
        "category": clip["category"],
        "caption": clip["caption"],
        "status": clip["status"],
        "thumb": clip.get("thumb"),
    }
    if "analysis" in clip:
        a = clip["analysis"]
        out["duration_original"] = a["duration_original"]
        out["duration_kept"] = a["duration_kept"]
        out["duration_removed"] = a["duration_removed"]
        out["bad_ranges"] = a["bad_ranges"]
    return out


@app.route("/api/jobs/<job_id>", methods=["GET"])
@login_required
def get_job(job_id):
    if job_id not in JOBS:
        return jsonify({"error": "job não encontrado"}), 404
    job = JOBS[job_id]
    return jsonify({
        "id": job["id"],
        "status": job["status"],
        "error": job["error"],
        "orientation": job["orientation"],
        "sensitivity": job["sensitivity"],
        "auto_cut": job["auto_cut"],
        "final_ready": job["final_path"] is not None,
        "clips": [_serialize_clip(c) for c in job["clips"]],
    })


@app.route("/api/jobs/<job_id>/clip/<clip_id>", methods=["PATCH"])
@login_required
def update_clip(job_id, clip_id):
    if job_id not in JOBS:
        return jsonify({"error": "job não encontrado"}), 404
    job = JOBS[job_id]
    clip = next((c for c in job["clips"] if c["clip_id"] == clip_id), None)
    if not clip:
        return jsonify({"error": "clip não encontrado"}), 404
    data = request.get_json(force=True)
    if "category" in data:
        clip["category"] = data["category"]
    if "caption" in data:
        clip["caption"] = data["caption"]
    return jsonify({"ok": True})


@app.route("/api/jobs/<job_id>/thumb/<clip_id>")
@login_required
def get_thumb(job_id, clip_id):
    job = JOBS.get(job_id)
    if not job:
        return "", 404
    return send_from_directory(os.path.join(job["dir"], "thumbs"), clip_id + ".jpg")


# ---------------------------------------------------------------------------
# Render final
# ---------------------------------------------------------------------------

def _render_job(job_id, orientation, video_title):
    job = JOBS[job_id]
    job["status"] = "renderizando"
    try:
        # Resolução reduzida de propósito: o plano gratuito do Render tem só
        # 512MB de RAM, e decodificar vídeo 4K consome muita memória. Usar
        # uma resolução menor evita que o serviço estoure o limite e reinicie
        # no meio do processamento. Ainda fica com boa qualidade para
        # Reels/Shorts/YouTube.
        target_w, target_h = (720, 1280) if orientation == "vertical" else (1280, 720)

        ordered = sorted(
            job["clips"],
            key=lambda c: CATEGORY_ORDER.index(c["category"]) if c["category"] in CATEGORY_ORDER else 999
        )

        trimmed_paths = []
        for clip in ordered:
            a = clip.get("analysis")
            good_ranges = a["good_ranges"] if a else [[0.0, pipeline.ffprobe_info(clip["raw_path"])["duration"]]]
            out_path = os.path.join(job["dir"], "trim", clip["clip_id"] + ".mp4")
            pipeline.trim_and_normalize(
                clip["raw_path"], good_ranges, out_path,
                target_w=target_w, target_h=target_h, fps=30,
                caption_text=clip.get("caption") or None,
            )
            trimmed_paths.append(out_path)

        final_path = os.path.join(job["dir"], "final.mp4")
        pipeline.concat_clips(trimmed_paths, final_path)
        job["final_path"] = final_path

        thumb_path = os.path.join(job["dir"], "thumbs", "_final.jpg")
        pipeline.make_thumbnail(final_path, thumb_path, t=1.0)

        info = pipeline.ffprobe_info(final_path)
        save_to_index({
            "job_id": job_id,
            "title": video_title or f"Vídeo {job_id}",
            "created_at": job["created_at"],
            "duration": info["duration"],
            "orientation": orientation,
            "thumb_url": f"/api/jobs/{job_id}/finalthumb",
            "download_url": f"/api/jobs/{job_id}/download",
            "preview_url": f"/api/jobs/{job_id}/preview",
        })

        job["status"] = "pronto"
    except Exception as e:
        job["status"] = "erro"
        job["error"] = str(e)


@app.route("/api/jobs/<job_id>/render", methods=["POST"])
@login_required
def render_job(job_id):
    if job_id not in JOBS:
        return jsonify({"error": "job não encontrado"}), 404
    data = request.get_json(silent=True) or {}
    orientation = data.get("orientation", JOBS[job_id]["orientation"])
    video_title = data.get("title", "")
    JOBS[job_id]["orientation"] = orientation
    t = threading.Thread(target=_render_job, args=(job_id, orientation, video_title), daemon=True)
    t.start()
    return jsonify({"status": "iniciado"})


@app.route("/api/jobs/<job_id>/download")
@login_required
def download_job(job_id):
    job = JOBS.get(job_id)
    final_path = None
    if job and job["final_path"]:
        final_path = job["final_path"]
    else:
        final_path = os.path.join(JOBS_DIR, job_id, "final.mp4")
    if not os.path.exists(final_path):
        return jsonify({"error": "vídeo final não disponível"}), 404
    folder, fname = os.path.split(final_path)
    return send_from_directory(folder, fname, as_attachment=True,
                                download_name=f"portugalonline_{job_id}.mp4")


@app.route("/api/jobs/<job_id>/preview")
@login_required
def preview_job(job_id):
    final_path = os.path.join(JOBS_DIR, job_id, "final.mp4")
    if not os.path.exists(final_path):
        return jsonify({"error": "vídeo final não disponível"}), 404
    folder, fname = os.path.split(final_path)
    return send_from_directory(folder, fname)


@app.route("/api/jobs/<job_id>/finalthumb")
@login_required
def get_final_thumb(job_id):
    thumb_path = os.path.join(JOBS_DIR, job_id, "thumbs", "_final.jpg")
    if not os.path.exists(thumb_path):
        return "", 404
    folder, fname = os.path.split(thumb_path)
    return send_from_directory(folder, fname)


if __name__ == "__main__":
    # Render (e hospedagens em nuvem em geral) definem a porta via variável de
    # ambiente PORT. Localmente, sem essa variável, cai no 8088 de sempre.
    port = int(os.environ.get("PORT", 8088))
    app.run(host="0.0.0.0", port=port, debug=False)

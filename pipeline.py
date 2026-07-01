"""
pipeline.py
Núcleo de processamento de vídeo: detecção de qualidade (escuro / tremido /
desfocado / silêncio), corte automático dos trechos ruins, normalização,
legendas/preço embutidos e concatenação final.

Depende de: ffmpeg, ffprobe (binário). O OpenCV (cv2) só é necessário se a
função legada `analyze_clip` (baseada em amostragem de frames) for usada; o
caminho padrão da plataforma usa `analyze_clip_fast`, que só depende do
ffmpeg — por isso o import do cv2 é feito de forma tardia (lazy), lá dentro
da função que precisa dele, evitando exigir essa dependência pesada em
hospedagens simples (como o Render).
"""
import json
import math
import os
import re
import subprocess
import shutil


# ---------------------------------------------------------------------------
# Utilidades básicas
# ---------------------------------------------------------------------------

def run(cmd):
    """Executa um comando e devolve (returncode, stdout, stderr)."""
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return p.returncode, p.stdout, p.stderr


def ffprobe_info(path):
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,duration",
        "-show_entries", "format=duration",
        "-of", "json", path,
    ]
    rc, out, err = run(cmd)
    data = json.loads(out) if out else {}
    info = {"width": 0, "height": 0, "fps": 30.0, "duration": 0.0}
    streams = data.get("streams", [])
    if streams:
        s = streams[0]
        info["width"] = int(s.get("width", 0) or 0)
        info["height"] = int(s.get("height", 0) or 0)
        rf = s.get("r_frame_rate", "30/1")
        try:
            n, d = rf.split("/")
            info["fps"] = float(n) / float(d) if float(d) else 30.0
        except Exception:
            info["fps"] = 30.0
        if s.get("duration"):
            info["duration"] = float(s["duration"])
    if not info["duration"]:
        fmt = data.get("format", {})
        if fmt.get("duration"):
            info["duration"] = float(fmt["duration"])
    return info


# ---------------------------------------------------------------------------
# Detecção visual: escuro, desfocado, tremido
# ---------------------------------------------------------------------------

def detect_visual_issues(path, info, sample_rate=2.0,
                          brightness_thresh=40.0,
                          blur_thresh=60.0,
                          shake_thresh=28.0):
    """
    Amostra frames a `sample_rate` por segundo e classifica cada amostra.
    Retorna lista de dicts: {t, brightness, blur, shake, bad, reasons}
    """
    import cv2  # import tardio: só é exigido se esta função legada for chamada
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return []

    fps = info["fps"] or 30.0
    duration = info["duration"] or 0.0
    step = max(1, int(round(fps / sample_rate)))

    samples = []
    prev_small = None
    frame_idx = 0
    t = 0.0

    while True:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, frame = cap.read()
        if not ok:
            break
        t = frame_idx / fps
        if duration and t > duration:
            break

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = float(gray.mean())
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        small = cv2.resize(gray, (160, 90))
        shake = 0.0
        if prev_small is not None:
            shake = float(cv2.absdiff(small, prev_small).mean())
        prev_small = small

        reasons = []
        if brightness < brightness_thresh:
            reasons.append("escuro")
        if blur < blur_thresh:
            reasons.append("desfocado")
        if shake > shake_thresh:
            reasons.append("tremido")

        samples.append({
            "t": round(t, 2),
            "brightness": round(brightness, 1),
            "blur": round(blur, 1),
            "shake": round(shake, 1),
            "bad": bool(reasons),
            "reasons": reasons,
        })

        frame_idx += step
        if duration and frame_idx / fps > duration:
            break

    cap.release()
    return samples


def detect_silence(path, noise_db=-35, min_silence=1.5):
    """Usa ffmpeg silencedetect para achar trechos de silêncio/possíveis erros."""
    cmd = [
        "ffmpeg", "-i", path, "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f", "null", "-",
    ]
    rc, out, err = run(cmd)
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", err)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", err)]
    segments = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else s + min_silence
        segments.append((s, e))
    return segments


# ---------------------------------------------------------------------------
# Consolidação de segmentos bons/ruins
# ---------------------------------------------------------------------------

def samples_to_bad_ranges(samples, merge_gap=1.0, pad=0.2):
    bad_points = [s["t"] for s in samples if s["bad"]]
    if not bad_points:
        return []
    ranges = []
    start = prev = bad_points[0]
    for t in bad_points[1:]:
        if t - prev <= merge_gap:
            prev = t
            continue
        ranges.append([max(0.0, start - pad), prev + pad])
        start = prev = t
    ranges.append([max(0.0, start - pad), prev + pad])
    return ranges


def merge_all_ranges(*range_lists, gap=0.3):
    all_ranges = sorted([r for rl in range_lists for r in rl], key=lambda r: r[0])
    if not all_ranges:
        return []
    merged = [all_ranges[0]]
    for s, e in all_ranges[1:]:
        if s <= merged[-1][1] + gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def invert_ranges(bad_ranges, duration, min_len=0.5):
    """Dado os trechos ruins, devolve os trechos bons (complemento)."""
    good = []
    cursor = 0.0
    for s, e in sorted(bad_ranges, key=lambda r: r[0]):
        s = max(0.0, min(s, duration))
        e = max(0.0, min(e, duration))
        if s > cursor and (s - cursor) >= min_len:
            good.append([cursor, s])
        cursor = max(cursor, e)
    if duration - cursor >= min_len:
        good.append([cursor, duration])
    if not good:
        # segurança: se tudo foi marcado como ruim, mantém o clipe inteiro
        good = [[0.0, duration]]
    return good


def detect_bad_ranges_fast(path, info, sensitivity="medio"):
    """
    Detecção rápida (passagem única, sem OpenCV) usando filtros nativos do
    ffmpeg: blackdetect (escuro), freezedetect (imagem parada/travada) e
    silencedetect (silêncio longo). É bem mais rápida que amostrar frame a
    frame com OpenCV, o que importa muito em vídeos 4K longos.
    """
    presets = {
        "baixo": dict(black_th=0.10, silence_db=-45, min_silence=2.5),
        "medio": dict(black_th=0.15, silence_db=-38, min_silence=1.8),
        "alto": dict(black_th=0.20, silence_db=-30, min_silence=1.0),
    }
    p = presets.get(sensitivity, presets["medio"])
    cmd = [
        "ffmpeg", "-i", path,
        "-vf", f"blackdetect=d=0.3:pic_th={p['black_th']},freezedetect=n=-30dB:d=1.2",
        "-af", f"silencedetect=noise={p['silence_db']}dB:d={p['min_silence']}",
        "-an" if False else "-sn",
        "-f", "null", "-",
    ]
    rc, out, err = run(cmd)

    black = list(zip(
        [float(m) for m in re.findall(r"black_start:([0-9.]+)", err)],
        [float(m) for m in re.findall(r"black_end:([0-9.]+)", err)],
    ))
    freeze = list(zip(
        [float(m) for m in re.findall(r"freeze_start:\s*([0-9.]+)", err)],
        [float(m) for m in re.findall(r"freeze_end:\s*([0-9.]+)", err)],
    ))
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", err)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", err)]
    silence = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else s + p["min_silence"]
        silence.append((s, e))

    bad_ranges = merge_all_ranges(
        [list(r) for r in black],
        [list(r) for r in freeze],
        [list(r) for r in silence],
    )
    return bad_ranges


def analyze_clip_fast(path, sensitivity="medio", auto_cut=True):
    """
    Versão de produção usada pela plataforma: rápida (uma única passagem de
    ffmpeg) e, por padrão de design, conservadora — só corta se `auto_cut`
    for True. Por experiência real de uso, cortar automaticamente demais
    tende a cortar frases no meio; por isso o corte automático é uma opção
    que o usuário liga conscientemente, não o padrão.
    """
    info = ffprobe_info(path)
    duration = info["duration"]

    if not auto_cut:
        return {
            "info": info,
            "bad_ranges": [],
            "good_ranges": [[0.0, duration]],
            "duration_original": round(duration, 2),
            "duration_kept": round(duration, 2),
            "duration_removed": 0.0,
        }

    bad_ranges = detect_bad_ranges_fast(path, info, sensitivity=sensitivity)
    good_ranges = invert_ranges(bad_ranges, duration)
    kept = sum(e - s for s, e in good_ranges)
    removed = max(0.0, duration - kept)
    return {
        "info": info,
        "bad_ranges": bad_ranges,
        "good_ranges": good_ranges,
        "duration_original": round(duration, 2),
        "duration_kept": round(kept, 2),
        "duration_removed": round(removed, 2),
    }


def analyze_clip(path, sensitivity="medio"):
    """
    sensitivity: 'baixo' (corta pouco), 'medio', 'alto' (corta mais)
    Retorna dict completo com info, amostras, trechos ruins e bons.
    """
    presets = {
        "baixo": dict(brightness_thresh=25.0, blur_thresh=35.0, shake_thresh=40.0),
        "medio": dict(brightness_thresh=40.0, blur_thresh=60.0, shake_thresh=28.0),
        "alto": dict(brightness_thresh=55.0, blur_thresh=90.0, shake_thresh=18.0),
    }
    params = presets.get(sensitivity, presets["medio"])

    info = ffprobe_info(path)
    samples = detect_visual_issues(path, info, **params)
    visual_bad = samples_to_bad_ranges(samples)
    silence_bad = detect_silence(path)
    bad_ranges = merge_all_ranges(visual_bad, silence_bad)
    good_ranges = invert_ranges(bad_ranges, info["duration"])

    kept = sum(e - s for s, e in good_ranges)
    removed = max(0.0, info["duration"] - kept)

    return {
        "info": info,
        "bad_ranges": bad_ranges,
        "good_ranges": good_ranges,
        "duration_original": round(info["duration"], 2),
        "duration_kept": round(kept, 2),
        "duration_removed": round(removed, 2),
    }


# ---------------------------------------------------------------------------
# Edição: trim, normalização, legenda/preço, concatenação
# ---------------------------------------------------------------------------

def build_select_expr(ranges):
    parts = [f"between(t,{s:.2f},{e:.2f})" for s, e in ranges]
    return "+".join(parts) if parts else "1"


def trim_and_normalize(path, good_ranges, out_path, target_w=1080, target_h=1920,
                        fps=30, caption_text=None):
    """Remove os trechos ruins, normaliza resolução/fps e opcionalmente
    grava um texto (prato/preço) nos primeiros segundos do clipe."""
    select_expr = build_select_expr(good_ranges)

    vf_chain = [
        f"select='{select_expr}'",
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease:flags=fast_bilinear",
        f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black",
        "setpts=N/FRAME_RATE/TB",
    ]
    if caption_text:
        safe = caption_text.replace("'", "\\'").replace(":", "\\:")
        vf_chain.append(
            "drawtext=text='%s':fontcolor=white:fontsize=54:"
            "box=1:boxcolor=black@0.5:boxborderw=18:"
            "x=(w-text_w)/2:y=h-220:enable='lt(t,3)'" % safe
        )
    vf = ",".join(vf_chain)
    af = f"aselect='{select_expr}',asetpts=N/SR/TB"

    # -threads 1 e preset ultrafast: reduzem bastante o pico de memória do
    # ffmpeg (importante em hospedagens com pouca RAM, como o plano
    # gratuito do Render, que tem só 512MB). Fica um pouco mais lento, mas
    # evita o processo ser encerrado por estourar o limite de memória.
    cmd = [
        "ffmpeg", "-y", "-threads", "1", "-i", path,
        "-vf", vf, "-af", af,
        "-r", str(fps),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-threads", "1",
        "-c:a", "aac", "-ar", "44100",
        out_path,
    ]
    rc, out, err = run(cmd)
    if rc != 0:
        raise RuntimeError(f"ffmpeg falhou em trim_and_normalize: {err[-2000:]}")
    return out_path


def make_thumbnail(path, out_path, t=1.0):
    cmd = ["ffmpeg", "-y", "-ss", str(t), "-i", path, "-frames:v", "1",
           "-vf", "scale=320:-1", out_path]
    run(cmd)
    return out_path


def concat_clips(clip_paths, out_path):
    """Concatena clipes já normalizados (mesmo codec/resolução) via concat demuxer.

    A lista de arquivos é escrita em /tmp (fora da pasta de saída montada do
    usuário) porque algumas pastas de saída montadas não permitem apagar
    arquivos depois de criados.
    """
    import tempfile
    fd, list_path = tempfile.mkstemp(suffix=".txt", prefix="concat_")
    try:
        with os.fdopen(fd, "w") as f:
            for p in clip_paths:
                f.write(f"file '{os.path.abspath(p)}'\n")
        # -c copy: como os clipes já foram normalizados (mesmo codec/
        # resolução/fps) na etapa anterior, dá para só "colar" os arquivos
        # sem decodificar/recodificar de novo. É muito mais rápido e usa
        # bem menos memória — importante em hospedagens com pouca RAM.
        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
            "-c", "copy",
            out_path,
        ]
        rc, out, err = run(cmd)
        if rc != 0:
            raise RuntimeError(f"ffmpeg falhou em concat_clips: {err[-2000:]}")
        return out_path
    finally:
        try:
            os.remove(list_path)
        except OSError:
            pass

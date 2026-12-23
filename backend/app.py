"""API do DownloadVideo para hospedagem no Render (ou qualquer servidor com Docker).

O site (front-end + blog) fica no Cloudflare Pages e chama esta API por HTTPS.
Downloads rodam em tarefas de fundo para que a interface acompanhe o progresso.
YouTube usa seleção explícita de vídeo + áudio; o Facebook é recodificado para
H.264/AAC para maior compatibilidade no Windows.

Configuração por variáveis de ambiente (todas opcionais):
  ALLOWED_ORIGINS      Origens liberadas no CORS, separadas por vírgula.
                       Ex.: https://seusite.com.br,https://www.seusite.com.br
  ENABLED_PLATFORMS    Plataformas aceitas. Padrão: youtube,facebook,instagram,twitch
  MAX_DURATION_MIN     Duração máxima baixada de uma vez (vídeo inteiro ou trecho), em minutos. Padrão: 30
  MAX_SOURCE_HOURS     Duração máxima do vídeo original para baixar um trecho, em horas. Padrão: 24
  MAX_FILESIZE_MB      Tamanho máximo do arquivo em MB. Padrão: 500
  MAX_WORKERS          Downloads simultâneos. Padrão: 2
  MAX_QUEUE            Tarefas na fila ou em andamento. Padrão: 6
  RATE_LIMIT_PER_HOUR  Downloads por visitante por hora. Padrão: 15

Privacidade: o IP do visitante nunca é guardado. Ele é transformado num código
irreversível (HMAC-SHA256) com uma chave aleatória que existe só na memória do
servidor e muda a cada reinício. Esse código serve só para o limite de downloads
e é apagado automaticamente em até 1 hora. Quando o visitante fecha o site, as
tarefas e os arquivos dele são excluídos.
  JOB_TTL_MIN          Minutos até uma tarefa expirar. Padrão: 30
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import re
import shutil
import subprocess
import tempfile
import threading
import time
import copy
import uuid
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


ALL_PLATFORMS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be"),
    "facebook": ("facebook.com", "fb.watch"),
    "instagram": ("instagram.com",),
    "twitch": ("twitch.tv",),
}
_enabled = [p.strip().lower() for p in os.environ.get("ENABLED_PLATFORMS", ",".join(ALL_PLATFORMS)).split(",")]
PLATFORMS = {name: hosts for name, hosts in ALL_PLATFORMS.items() if name in _enabled}

MAX_DURATION = _env_int("MAX_DURATION_MIN", 30) * 60
MAX_SOURCE = _env_int("MAX_SOURCE_HOURS", 24) * 3600
MAX_FILESIZE = _env_int("MAX_FILESIZE_MB", 500) * 1024 * 1024
MAX_WORKERS = _env_int("MAX_WORKERS", 2)
MAX_QUEUE = _env_int("MAX_QUEUE", 6)
RATE_LIMIT = _env_int("RATE_LIMIT_PER_HOUR", 15)
JOB_TTL = _env_int("JOB_TTL_MIN", 30) * 60
ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]

EXECUTOR = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="downloadvideo")
JOB_LOCK = threading.Lock()
JOBS: dict[str, dict] = {}
RATE_LOCK = threading.Lock()
RATE_HITS: dict[str, deque] = defaultdict(deque)
# Chave secreta só na memória: nunca é gravada em disco nem enviada a ninguém.
_VISITOR_KEY = secrets.token_bytes(32)

app = FastAPI(title="DownloadVideo API", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    # Sem ALLOWED_ORIGINS configurado, libera apenas testes locais.
    allow_origins=ORIGINS or ["http://localhost:8788", "http://127.0.0.1:8788",
                              "http://localhost:8080", "http://127.0.0.1:8080"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    expose_headers=["Content-Disposition", "Content-Length"],
    max_age=3600,
)


class LinkRequest(BaseModel):
    platform: str = Field(min_length=1, max_length=20)
    url: str = Field(min_length=8, max_length=2048)


class DownloadRequest(LinkRequest):
    media_type: str = Field(pattern="^(MP4|MP3)$")
    resolution: int | None = Field(default=None, ge=144, le=4320)
    # Trecho opcional, em segundos (obrigatório quando o vídeo passa de MAX_DURATION)
    start: float | None = Field(default=None, ge=0, le=7 * 24 * 3600)
    end: float | None = Field(default=None, gt=0, le=7 * 24 * 3600)


# ---------------------------------------------------------------- utilidades

def visitor_id(request: Request) -> str:
    """Código irreversível do visitante. O IP é usado só aqui, em memória, e descartado."""
    # O Render repassa o IP real no X-Forwarded-For (primeiro item).
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "")
    return hmac.new(_VISITOR_KEY, ip.encode("utf-8"), hashlib.sha256).hexdigest()


def prune_rate_limits() -> None:
    """Apaga códigos de visitantes sem atividade na última hora."""
    now = time.time()
    with RATE_LOCK:
        for key in [k for k, hits in RATE_HITS.items() if not hits or now - hits[-1] > 3600]:
            del RATE_HITS[key]


def check_rate_limit(visitor: str) -> None:
    now = time.time()
    with RATE_LOCK:
        hits = RATE_HITS[visitor]
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if len(hits) >= RATE_LIMIT:
            raise HTTPException(429, "Muitos downloads em pouco tempo. Aguarde alguns minutos e tente de novo.")
        hits.append(now)


def validate_url(platform: str, value: str) -> str:
    allowed = PLATFORMS.get(platform)
    if not allowed:
        raise HTTPException(400, "Esta plataforma não está disponível no momento.")
    clean = value.strip()
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.port:
        raise HTTPException(400, "Informe um link HTTPS válido e público.")
    if not any(host == domain or host.endswith("." + domain) for domain in allowed):
        raise HTTPException(400, f"O link não parece ser da plataforma selecionada ({platform.title()}).")
    return clean


def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidate = Path(r"C:\ffmpeg\bin\ffmpeg.exe")  # instalação local no Windows
    return str(candidate) if candidate.is_file() else None


def ffprobe_path() -> str | None:
    ffmpeg = ffmpeg_path()
    if ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.lower().endswith(".exe") else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe")


def ydl_options() -> dict:
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 2,
        "fragment_retries": 2,
        "max_filesize": MAX_FILESIZE,
        "cachedir": False,
        # Mais rápido: baixa vários pedaços ao mesmo tempo e em blocos grandes
        "concurrent_fragment_downloads": 4,
        "http_chunk_size": 10 * 1024 * 1024,
    }
    ffmpeg = ffmpeg_path()
    if ffmpeg:
        options["ffmpeg_location"] = ffmpeg
    return options


def friendly_error(exc: Exception) -> str:
    text = str(exc).lower()
    if "sign in to confirm" in text or "not a bot" in text:
        return ("A plataforma bloqueou temporariamente o acesso a partir do servidor. "
                "Tente novamente mais tarde.")
    if "private" in text or "login" in text or "log in" in text:
        return "Este conteúdo é privado ou exige login, e não é suportado."
    if "unavailable" in text or "removed" in text:
        return "Este conteúdo não está disponível ou foi removido."
    return "Não foi possível ler este conteúdo. Confirme se é público e tente novamente."


# Guarda por alguns minutos o resultado de "Verificar link" para o download não ler o link de novo
INFO_CACHE: dict[str, tuple[float, dict]] = {}
INFO_CACHE_LOCK = threading.Lock()
INFO_CACHE_TTL = 8 * 60


def cached_info(url: str) -> dict | None:
    now = time.time()
    with INFO_CACHE_LOCK:
        for key in [k for k, (t, _) in INFO_CACHE.items() if now - t > INFO_CACHE_TTL]:
            INFO_CACHE.pop(key, None)
        hit = INFO_CACHE.get(url)
    return copy.deepcopy(hit[1]) if hit else None


def extract(url: str, use_cache: bool = False) -> dict:
    if use_cache:
        hit = cached_info(url)
        if hit is not None:
            return hit
    try:
        with yt_dlp.YoutubeDL({**ydl_options(), "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        # Não usa cookies nem tenta contornar conteúdo privado ou login.
        raise RuntimeError(friendly_error(exc)) from exc
    if info.get("is_live"):
        raise RuntimeError("Transmissões ao vivo não são suportadas. Aguarde a gravação ficar disponível.")
    duration = info.get("duration")
    if isinstance(duration, (int, float)) and duration > MAX_SOURCE:
        raise RuntimeError(f"Vídeos com mais de {MAX_SOURCE // 3600} horas não são aceitos no site. "
                           "Use o aplicativo para Android ou Windows.")
    with INFO_CACHE_LOCK:
        if len(INFO_CACHE) > 100:
            INFO_CACHE.pop(next(iter(INFO_CACHE)), None)
        INFO_CACHE[url] = (time.time(), copy.deepcopy(info))
    return info


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}h{s % 3600 // 60:02d}m{s % 60:02d}s"


def clip_range(request: "DownloadRequest", duration: float | None) -> tuple[float, float] | None:
    """Valida o trecho pedido. Devolve (início, fim) ou None para o vídeo inteiro."""
    limit_min = MAX_DURATION // 60
    if request.start is None and request.end is None:
        if duration and duration > MAX_DURATION:
            raise RuntimeError(f"Este vídeo passa de {limit_min} minutos. Escolha um trecho de até "
                               f"{limit_min} minutos ou use o aplicativo para baixar o vídeo inteiro.")
        return None
    start = float(request.start or 0)
    end = float(request.end if request.end is not None else (duration or 0))
    if duration:
        end = min(end, duration)
    if end <= start:
        raise RuntimeError("O fim do trecho precisa ser depois do início.")
    if end - start > MAX_DURATION + 1:
        raise RuntimeError(f"O trecho pode ter no máximo {limit_min} minutos.")
    if duration and start >= duration:
        raise RuntimeError("O início do trecho passa do fim do vídeo.")
    return start, end


def update_job(job_id: str, **changes) -> None:
    with JOB_LOCK:
        job = JOBS.get(job_id)
        if job is not None:
            job.update(changes)


def active_jobs() -> int:
    with JOB_LOCK:
        return sum(1 for job in JOBS.values() if job.get("state") in {"queued", "downloading", "processing"})


def probe_streams(path: Path) -> list[dict]:
    probe = ffprobe_path()
    if not probe:
        raise RuntimeError("FFprobe não foi encontrado no servidor.")
    result = subprocess.run(
        [probe, "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout).get("streams", [])


def recode_facebook(source: Path, destination: Path, job_id: str, duration: float | None) -> None:
    """Recodifica somente Facebook com codecs explícitos; mantém progresso do FFmpeg."""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("A conversão do Facebook requer FFmpeg no servidor.")
    command = [
        ffmpeg, "-hide_banner", "-nostats", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "ultrafast",
        "-crf", "23", "-pix_fmt", "yuv420p", "-threads", "2",
        # Limita a 1080 no lado menor: evita estourar a memória do servidor gratuito
        "-vf", "scale='if(gt(iw,ih),-2,min(1080,iw))':'if(gt(iw,ih),min(1080,ih),-2)'",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", "-progress", "pipe:1", str(destination),
    ]
    update_job(job_id, state="processing", percent=88, message="Convertendo para H.264/AAC…")
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as error_log:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error_log, text=True, bufsize=1)
        try:
            assert process.stdout is not None
            for line in process.stdout:
                if line.startswith("out_time_us=") and duration and duration > 0:
                    try:
                        fraction = min(1.0, int(line.partition("=")[2]) / (duration * 1_000_000))
                        update_job(job_id, percent=min(98, 88 + round(fraction * 10)))
                    except ValueError:
                        pass
            return_code = process.wait(timeout=max(600, int((duration or 0) * 3)))
        except Exception:
            process.kill()
            process.wait()
            raise
        if return_code:
            error_log.seek(0)
            details = error_log.read()[-3000:]
            if "libx264" in details and "Unknown encoder" in details:
                raise RuntimeError("O FFmpeg do servidor não inclui libx264.")
            raise RuntimeError("Não foi possível converter o vídeo do Facebook.")


def ensure_youtube_aac(source: Path, destination: Path, job_id: str, duration: float | None) -> None:
    """Conserva o vídeo e converte apenas o áudio se não estiver em AAC."""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("A correção de áudio requer FFmpeg no servidor.")
    update_job(job_id, state="processing", percent=88, message="Garantindo áudio AAC compatível…")
    command = [
        ffmpeg, "-hide_banner", "-nostats", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-c:a", "aac",
        "-b:a", "192k", "-movflags", "+faststart", str(destination),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=max(600, int((duration or 0) * 3)), check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("A conversão do áudio excedeu o tempo limite.") from exc
    if result.returncode:
        raise RuntimeError("Não foi possível garantir a faixa de áudio AAC.")


def _download_progress(job_id: str, data: dict) -> None:
    with JOB_LOCK:
        job = JOBS.get(job_id)
        # Tarefa apagada ou marcada como cancelada (visitante fechou o site)
        cancelled = job is None or bool(job.get("cancelled"))
    if cancelled:
        # O visitante fechou o site: interrompe o download.
        raise yt_dlp.utils.DownloadCancelled("Cancelado pelo visitante")
    status = data.get("status")
    if status == "downloading":
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        downloaded = data.get("downloaded_bytes", 0)
        percent = min(85, int(downloaded * 85 / total)) if total else 5
        update_job(job_id, state="downloading", percent=percent, message="Baixando vídeo e áudio…")
    elif status == "finished":
        update_job(job_id, state="processing", percent=87, message="Unindo faixas e finalizando o arquivo…")


# ---------------------------------------------------------------- tarefa

def run_download(job_id: str, request: DownloadRequest, work: Path) -> None:
    try:
        info = extract(request.url, use_cache=True)
        available = info.get("formats") or []
        options = ydl_options()
        options.update({
            "outtmpl": str(work / "%(title).150B [%(id)s].%(ext)s"),
            "overwrites": True,
            "restrictfilenames": True,
            "progress_hooks": [lambda data: _download_progress(job_id, data)],
        })
        duration = info.get("duration")
        duration = float(duration) if isinstance(duration, (int, float)) and duration > 0 else None
        section = clip_range(request, duration)
        if section:
            start, end = section
            # Baixa só os pedaços do trecho (no HLS da Twitch não baixa o VOD inteiro)
            options["download_ranges"] = yt_dlp.utils.download_range_func(None, [(start, end)])
            options["outtmpl"] = str(work / f"%(title).120B [%(id)s] {hms(start)}-{hms(end)}.%(ext)s")
            duration = end - start

        if request.media_type == "MP3":
            if not ffmpeg_path():
                raise RuntimeError("MP3 requer FFmpeg no servidor.")
            if not any(f.get("acodec") not in (None, "none") for f in available):
                raise RuntimeError("Este conteúdo não oferece uma faixa de áudio acessível.")
            options["format"] = "bestaudio/best"
            options["postprocessors"] = [{
                "key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192",
            }]
        else:
            if request.resolution is None:
                raise RuntimeError("Escolha uma resolução antes de baixar.")
            if request.platform in {"youtube", "facebook"} and not ffmpeg_path():
                raise RuntimeError("MP4 com áudio requer FFmpeg no servidor.")
            offered = {
                f.get("height") for f in available
                if f.get("vcodec") not in (None, "none") and isinstance(f.get("height"), int)
            }
            if request.resolution not in offered:
                raise RuntimeError("A resolução não está disponível. Verifique os formatos novamente.")
            h = request.resolution
            if request.platform == "facebook":
                # Prefere faixas que já vêm em H.264 + AAC: evita recodificar (pesado no servidor gratuito)
                options["format"] = (
                    f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio/"
                    f"best[height<={h}][vcodec^=avc1]/"
                    f"bestvideo[height<={h}]+bestaudio/best[height<={h}]"
                )
            else:
                options["format"] = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]"
            options["merge_output_format"] = "mp4"

        update_job(job_id, state="downloading", percent=0, message="Baixando vídeo e áudio…")
        with yt_dlp.YoutubeDL(options) as ydl:
            try:
                # Reaproveita a leitura do link feita em "Verificar link" (evita repetir a parte lenta)
                ydl.process_ie_result(info, download=True)
                result = 0
            except yt_dlp.utils.DownloadCancelled:
                raise
            except Exception:
                # Endereços do vídeo expiraram: lê o link de novo e baixa
                shutil.rmtree(work, ignore_errors=True)
                work.mkdir(parents=True, exist_ok=True)
                result = ydl.download([request.url])
        if result:
            raise RuntimeError("O download não foi concluído.")

        candidates = [
            path for path in work.iterdir()
            if path.is_file() and not path.name.endswith((".part", ".ytdl"))
        ]
        if not candidates:
            raise RuntimeError(f"O arquivo não foi gerado. Ele pode ultrapassar o limite de {MAX_FILESIZE // 1048576} MB.")
        result_path = max(candidates, key=lambda path: path.stat().st_mtime)

        if request.media_type == "MP4":
            streams = probe_streams(result_path)
            video_streams = [s for s in streams if s.get("codec_type") == "video"]
            audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
            if not video_streams:
                raise RuntimeError("O arquivo baixado não contém uma faixa de vídeo válida.")
            if request.platform == "youtube":
                if not audio_streams:
                    raise RuntimeError("Não houve áudio mesclável para este vídeo; nenhum arquivo sem som foi entregue.")
                if audio_streams[0].get("codec_name") != "aac":
                    fixed = work / f"{result_path.stem}_aac.mp4"
                    ensure_youtube_aac(result_path, fixed, job_id, duration)
                    fixed_audio = [s for s in probe_streams(fixed) if s.get("codec_type") == "audio"]
                    if not fixed_audio or fixed_audio[0].get("codec_name") != "aac":
                        raise RuntimeError("A faixa de áudio não foi convertida para AAC.")
                    result_path.unlink(missing_ok=True)
                    result_path = fixed
            if request.platform == "facebook":
                if not audio_streams:
                    raise RuntimeError("O Facebook não forneceu uma faixa de áudio para converter.")
                vcodec = video_streams[0].get("codec_name")
                acodec = audio_streams[0].get("codec_name")
                if vcodec == "h264" and acodec == "aac":
                    converted = None  # já compatível: entrega como veio, sem recodificar
                elif vcodec == "h264":
                    converted = work / f"{result_path.stem}_aac.mp4"
                    ensure_youtube_aac(result_path, converted, job_id, duration)  # só o áudio
                else:
                    converted = work / f"{result_path.stem}_H264_AAC.mp4"
                    recode_facebook(result_path, converted, job_id, duration)
            if request.platform == "facebook" and converted is not None:
                conv = probe_streams(converted)
                vcodecs = [s.get("codec_name") for s in conv if s.get("codec_type") == "video"]
                acodecs = [s.get("codec_name") for s in conv if s.get("codec_type") == "audio"]
                if not vcodecs or vcodecs[0] != "h264" or not acodecs or acodecs[0] != "aac":
                    raise RuntimeError("A conversão não confirmou as faixas H.264 e AAC esperadas.")
                result_path.unlink(missing_ok=True)
                result_path = converted

        safe_name = re.sub(r"[\r\n\"]", "_", result_path.name)[:180]
        update_job(job_id, state="ready", percent=90, message="Arquivo pronto; iniciando transferência.",
                   result_path=str(result_path), filename=safe_name)
    except Exception as exc:
        shutil.rmtree(work, ignore_errors=True)
        message = str(exc) if isinstance(exc, RuntimeError) else friendly_error(exc)
        update_job(job_id, state="failed", message=message or "Falha ao preparar o arquivo.")


def cleanup_job(job_id: str, work: str) -> None:
    shutil.rmtree(work, ignore_errors=True)
    with JOB_LOCK:
        JOBS.pop(job_id, None)


def _reaper() -> None:
    """Remove tarefas e arquivos temporários esquecidos (ex.: usuário fechou a aba)."""
    while True:
        time.sleep(60)
        now = time.time()
        with JOB_LOCK:
            expired = [(jid, job["work"]) for jid, job in JOBS.items()
                       if job.get("state") in {"ready", "failed"}
                       and (job.get("cancelled") or now - job.get("created", now) > JOB_TTL)]
        for jid, work in expired:
            cleanup_job(jid, work)
        prune_rate_limits()


threading.Thread(target=_reaper, daemon=True, name="downloadvideo-reaper").start()


# ---------------------------------------------------------------- rotas

@app.get("/")
def root() -> dict:
    return {"service": "DownloadVideo API", "ok": True}


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "ffmpeg": ffmpeg_path() is not None, "ffprobe": ffprobe_path() is not None,
            "platforms": list(PLATFORMS), "max_duration_min": MAX_DURATION // 60,
            "max_source_hours": MAX_SOURCE // 3600,
            "max_filesize_mb": MAX_FILESIZE // 1048576}


@app.post("/api/formats")
def formats(request: LinkRequest) -> dict:
    url = validate_url(request.platform, request.url)
    try:
        info = extract(url)
    except RuntimeError as exc:
        raise HTTPException(422, str(exc)) from exc
    available = info.get("formats") or []
    heights = sorted({
        f.get("height") for f in available
        if f.get("vcodec") not in (None, "none") and isinstance(f.get("height"), int)
    }, reverse=True)
    has_audio = any(f.get("acodec") not in (None, "none") for f in available)
    return {"title": info.get("title") or "Vídeo", "heights": heights, "has_audio": has_audio,
            "ffmpeg": ffmpeg_path() is not None, "duration": info.get("duration"),
            "max_clip_min": MAX_DURATION // 60,
            "needs_clip": isinstance(info.get("duration"), (int, float)) and info["duration"] > MAX_DURATION,
            "thumbnail": info.get("thumbnail")}


@app.post("/api/download")
def start_download(request: DownloadRequest, http: Request) -> dict:
    url = validate_url(request.platform, request.url)
    clean_request = request.model_copy(update={"url": url})
    if clean_request.media_type == "MP4" and clean_request.platform in {"youtube", "facebook"} and not ffmpeg_path():
        raise HTTPException(400, "Esta operação requer FFmpeg no servidor.")
    if active_jobs() >= MAX_QUEUE:
        raise HTTPException(503, "O servidor está ocupado. Tente novamente em alguns minutos.")
    visitor = visitor_id(http)
    check_rate_limit(visitor)
    job_id = uuid.uuid4().hex
    work = Path(tempfile.mkdtemp(prefix="downloadvideo-"))
    with JOB_LOCK:
        JOBS[job_id] = {"state": "queued", "percent": 0, "message": "Na fila…",
                        "work": str(work), "created": time.time(), "owner": visitor,
                        "cancelled": False}
    EXECUTOR.submit(run_download, job_id, clean_request, work)
    return {"job_id": job_id}


@app.post("/api/session/end")
async def end_session(http: Request) -> dict:
    """Chamado quando o visitante fecha o site: apaga as tarefas e os arquivos dele."""
    visitor = visitor_id(http)
    try:
        raw = await http.body()
        ids = json.loads(raw[:10_000] or b"{}").get("jobs", [])
    except (ValueError, AttributeError):
        ids = []
    ids = [i for i in ids if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{32}", i)][:20]
    to_clean = []
    with JOB_LOCK:
        for job_id in ids:
            job = JOBS.get(job_id)
            if not job or not hmac.compare_digest(job.get("owner", ""), visitor):
                continue
            if job.get("state") in {"ready", "failed"}:
                to_clean.append((job_id, job["work"]))
            else:
                job["cancelled"] = True  # o reaper apaga quando a tarefa parar
    for job_id, work in to_clean:
        cleanup_job(job_id, work)
    return {"ok": True}


@app.get("/api/download/{job_id}/status")
def download_status(job_id: str) -> dict:
    with JOB_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "Esta tarefa não existe ou já expirou.")
        return {key: job[key] for key in ("state", "percent", "message") if key in job}


@app.get("/api/download/{job_id}/file")
def download_file(job_id: str):
    with JOB_LOCK:
        job = JOBS.get(job_id)
        if not job or job.get("state") != "ready":
            raise HTTPException(409, "O arquivo ainda não está pronto.")
        path = Path(job["result_path"])
        filename = job["filename"]
        work = job["work"]
    if not path.is_file():
        raise HTTPException(410, "O arquivo expirou. Gere o download novamente.")
    return FileResponse(path, filename=filename,
                        background=BackgroundTask(cleanup_job, job_id, work))

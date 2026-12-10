"""Transcrição com Whisper (faster-whisper) no serviço `blog` da VPS — decisão do Rafael (opção C, 05/12/2026).

A VPS tem pouca memória: o serviço `blog` roda com limite de 1,5 GB, um vídeo por vez, modelo `small` int8 com
2 threads, e o modelo é solto da memória depois de cada guia. O áudio vem do `media_url` do Instagram (pedido de
novo, porque expira) ou do yt-dlp (YouTube e TikTok). Os arquivos ficam numa pasta temporária apagada no fim.
"""
from __future__ import annotations

import asyncio
import gc
import os
import shutil
import tempfile
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from app.blog.tipos import Video


class TranscritorWhisper:
    def __init__(self, media_url_instagram: Callable[[str], Awaitable[str | None]] | None = None):
        self.media_url_instagram = media_url_instagram
        self.modelo_nome = os.environ.get("BLOG_WHISPER_MODELO") or "small"
        self._modelo = None

    def _carregar(self):
        if self._modelo is None:
            from faster_whisper import WhisperModel
            self._modelo = WhisperModel(self.modelo_nome, device="cpu", compute_type="int8", cpu_threads=2)
        return self._modelo

    def soltar(self) -> None:
        self._modelo = None
        gc.collect()

    async def _baixar(self, v: Video, pasta: Path) -> Path:
        return await baixar(v, pasta, self.media_url_instagram, so_audio=True)

    def _transcrever_arquivo(self, arq: Path) -> tuple[str, list]:
        segmentos, _ = self._carregar().transcribe(str(arq), language="pt", vad_filter=True)
        segs = [{"ini": round(s.start, 2), "fim": round(s.end, 2), "texto": s.text.strip()} for s in segmentos]
        return " ".join(s["texto"] for s in segs).strip(), segs

    async def transcrever(self, v: Video) -> tuple[str, list]:
        pasta = Path(tempfile.mkdtemp(prefix="blog-video-"))
        try:
            arq = await self._baixar(v, pasta)
            return await asyncio.to_thread(self._transcrever_arquivo, arq)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)


async def baixar(v: Video, pasta: Path, media_url_instagram: Callable[[str], Awaitable[str | None]] | None = None,
                 *, so_audio: bool = False) -> Path:
    """O arquivo do vídeo: do Instagram pelo `media_url` (pedido de novo, porque expira); do YouTube e do TikTok pelo
    yt-dlp (só o áudio para o Whisper; o vídeo até 720p para o Gemini assistir)."""
    if v.rede == "instagram":
        url = (await media_url_instagram(v.id_rede)) if media_url_instagram else None
        url = url or v.media_url
        if not url:
            raise RuntimeError(f"o Instagram não devolveu o arquivo do vídeo {v.url} (Reel com música licenciada vem sem media_url)")
        arq = pasta / f"{v.id_rede}.mp4"
        async with httpx.AsyncClient(timeout=180, follow_redirects=True) as c:
            r = await c.get(url)
            r.raise_for_status()
            arq.write_bytes(r.content)
        return arq
    formato = "ba/b" if so_audio else "b[height<=720][ext=mp4]/b[height<=720]/b"
    proc = await asyncio.create_subprocess_exec(
        "yt-dlp", "-f", formato, "--no-playlist", "--no-warnings", "-o", str(pasta / "midia.%(ext)s"), v.url,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(proc.communicate(), timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp falhou em {v.url}: {err.decode(errors='replace').strip().splitlines()[-1:]}")
    arquivos = sorted(pasta.glob("midia.*"))
    if not arquivos:
        raise RuntimeError(f"yt-dlp não gravou o arquivo de {v.url}")
    return arquivos[0]

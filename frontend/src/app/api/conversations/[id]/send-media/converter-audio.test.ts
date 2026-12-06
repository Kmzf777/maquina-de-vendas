import { describe, expect, it } from "vitest";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import ffmpegPath from "ffmpeg-static";
import { converterParaOggVoz } from "./converter-audio";
import { validarOggOpus } from "./ogg-opus";

// ffmpeg de verdade (ffmpeg-static) sobre um WebM gravado pelo MediaRecorder do Chrome
// (tom de 330 Hz, 2,4 s, sem voz).

const ARQUIVO = join(__dirname, "__fixtures__", "gravacao-chrome-tom.webm");
const WEBM_DO_CHROME = readFileSync(ARQUIVO);

describe("conversão do áudio gravado no Chrome", () => {
  it("o comando ANTIGO reproduz o defeito neste arquivo (1ª página com menos amostras)", () => {
    const pasta = mkdtempSync(join(tmpdir(), "mv_audio_teste_"));
    try {
      const saida = join(pasta, "antigo.ogg");
      // Exatamente o que a rota fazia até 12/2026.
      execFileSync(ffmpegPath as string, ["-loglevel", "error", "-y", "-i", ARQUIVO, "-c:a", "libopus", "-b:a", "64k", saida]);
      expect(validarOggOpus(new Uint8Array(readFileSync(saida)))).toMatchObject({
        valido: false,
        motivo: "primeira-pagina",
      });
    } finally {
      rmSync(pasta, { recursive: true, force: true });
    }
  }, 30_000);

  it.each(["direto", "via-wav"] as const)("modo %s gera OGG/Opus mono válido", async (modo) => {
    const ogg = await converterParaOggVoz(WEBM_DO_CHROME, "audio/webm;codecs=opus", { modo, kbps: 32 });
    expect(validarOggOpus(new Uint8Array(ogg))).toMatchObject({ valido: true, canais: 1 });
  }, 30_000);

  it("16 kbps sai menor que 32 kbps (é o que faz o áudio longo caber em 512 KB)", async () => {
    const a32 = await converterParaOggVoz(WEBM_DO_CHROME, "audio/webm", { modo: "direto", kbps: 32 });
    const a16 = await converterParaOggVoz(WEBM_DO_CHROME, "audio/webm", { modo: "direto", kbps: 16 });
    expect(a16.length).toBeLessThan(a32.length);
  }, 30_000);

  it("entrada que não é áudio vira erro, não arquivo", async () => {
    await expect(
      converterParaOggVoz(Buffer.from("isto não é áudio"), "audio/webm", { modo: "direto", kbps: 32 }),
    ).rejects.toThrow(/conversão de áudio/i);
  }, 30_000);
});

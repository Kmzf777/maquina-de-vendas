// Conversão de áudio para mensagem de voz do WhatsApp: OGG/Opus, mono, 48 kHz.
// Só chama o ffmpeg. Quem decide se a saída presta é `validarOggOpus` (ogg-opus.ts).

import ffmpegPath from 'ffmpeg-static';
import { execFile } from 'child_process';
import { promisify } from 'util';
import { writeFile, readFile, unlink } from 'fs/promises';
import { tmpdir } from 'os';
import { join } from 'path';
import { randomBytes } from 'crypto';

const execFileAsync = promisify(execFile);

export type OpcoesConversao = {
  /**
   * `direto`: uma passada, refazendo o tempo das amostras do zero (`asetpts=N/SR/TB`).
   *   O WebM do Chrome traz o tempo em milissegundos; sem refazer, o ffmpeg grava a 1ª
   *   página do OGG com posição menor que as amostras (reproduzido em 05/12/2026 com o
   *   ffmpeg 7.0.2 de produção e com o 6.1.1).
   * `via-wav`: o outro jeito, usado quando o `direto` sai inválido. Passa por um WAV,
   *   que não carrega carimbo de tempo nenhum.
   */
  modo: 'direto' | 'via-wav';
  /** Taxa do Opus em kbps. */
  kbps: number;
};

const SAIDA_VOZ = (kbps: number) => ['-c:a', 'libopus', '-application', 'voip', '-b:a', `${kbps}k`, '-f', 'ogg'];

async function ffmpeg(args: string[]): Promise<void> {
  await execFileAsync(ffmpegPath as string, ['-loglevel', 'error', '-y', ...args], { maxBuffer: 50 * 1024 * 1024 });
}

export async function converterParaOggVoz(
  entrada: Buffer,
  mimeEntrada: string,
  { modo, kbps }: OpcoesConversao,
): Promise<Buffer> {
  const id = randomBytes(8).toString('hex');
  const ext = mimeEntrada.includes('webm') ? 'webm' : mimeEntrada.includes('ogg') ? 'ogg' : 'bin';
  const inputPath = join(tmpdir(), `mv_audio_${id}.${ext}`);
  const wavPath = join(tmpdir(), `mv_audio_${id}.wav`);
  const outputPath = join(tmpdir(), `mv_audio_${id}.out.ogg`);
  try {
    await writeFile(inputPath, entrada);
    if (modo === 'direto') {
      await ffmpeg(['-i', inputPath, '-vn', '-af', 'asetpts=N/SR/TB', '-ac', '1', '-ar', '48000', ...SAIDA_VOZ(kbps), outputPath]);
    } else {
      await ffmpeg(['-i', inputPath, '-vn', '-ac', '1', '-ar', '48000', '-c:a', 'pcm_s16le', '-f', 'wav', wavPath]);
      await ffmpeg(['-i', wavPath, ...SAIDA_VOZ(kbps), outputPath]);
    }
    return await readFile(outputPath);
  } catch (err) {
    const details = err instanceof Error ? err.message : String(err);
    const stderr = (err as { stderr?: string }).stderr ?? '';
    console.error(`[converterParaOggVoz] ffmpeg falhou (${modo}, ${kbps}k):`, details, stderr ? `\nstderr: ${stderr}` : '');
    throw new Error(`Falha na conversão de áudio: ${details}`);
  } finally {
    await Promise.all([inputPath, wavPath, outputPath].map((p) => unlink(p).catch(() => {})));
  }
}

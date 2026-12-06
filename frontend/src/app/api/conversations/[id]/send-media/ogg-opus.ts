// Validador de OGG/Opus: função pura, sem ffmpeg e sem rede.
//
// Por que existe: em 2026, cerca de 1 em cada 10 áudios gravados pelo vendedor saía da
// conversão com a 1ª página de áudio declarando MENOS amostras do que contém. A RFC 7845
// §4.5 manda o tocador tratar esse arquivo como inválido, e era o que o WhatsApp do
// cliente fazia: a mensagem aparecia como "entregue" e não tocava. A rota confere todo
// OGG com esta função antes de mandar para a Meta.

export type ResultadoOgg =
  | { valido: true; canais: number; amostras: number }
  | { valido: false; motivo: MotivoOggInvalido; detalhe: string };

export type MotivoOggInvalido =
  | "nao-e-ogg" // não começa com uma página OGG
  | "ilegivel" // página cortada, lixo no meio ou soma de verificação errada
  | "nao-e-opus" // OGG de outro codec (a Meta só aceita Opus)
  | "sem-audio" // só cabeçalhos
  | "primeira-pagina" // o defeito de produção (RFC 7845 §4.5)
  | "sem-fim"; // fluxo sem a marca de fim

const TABELA_CRC = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let r = i << 24;
    for (let j = 0; j < 8; j++) r = r & 0x80000000 ? (r << 1) ^ 0x04c11db7 : r << 1;
    t[i] = r >>> 0;
  }
  return t;
})();

/** Soma de verificação da página OGG (calculada com o campo do CRC zerado). */
function crcDaPagina(b: Uint8Array, inicio: number, fim: number): number {
  let c = 0;
  for (let i = inicio; i < fim; i++) {
    const x = i >= inicio + 22 && i < inicio + 26 ? 0 : b[i];
    c = ((c << 8) ^ TABELA_CRC[((c >>> 24) ^ x) & 0xff]) >>> 0;
  }
  return c;
}

/** Amostras (a 48 kHz) de um pacote Opus, lidas dos dois primeiros bytes (RFC 6716 §3.1). */
function amostrasDoPacote(toc: number, segundo: number): number {
  const config = toc >> 3;
  const porQuadro =
    config < 12 ? [480, 960, 1920, 2880][config & 3] : config < 16 ? [480, 960][config & 1] : [120, 240, 480, 960][config & 3];
  const codigo = toc & 3;
  const quadros = codigo === 0 ? 1 : codigo < 3 ? 2 : segundo & 63;
  return porQuadro * quadros;
}

const comeca = (b: Uint8Array, off: number, texto: string) =>
  off + texto.length <= b.length && [...texto].every((ch, i) => b[off + i] === ch.charCodeAt(0));

const invalido = (motivo: MotivoOggInvalido, detalhe: string): ResultadoOgg => ({ valido: false, motivo, detalhe });

export function validarOggOpus(arquivo: Uint8Array): ResultadoOgg {
  if (!comeca(arquivo, 0, "OggS")) return invalido("nao-e-ogg", "não começa com OggS");

  const dados = new DataView(arquivo.buffer, arquivo.byteOffset, arquivo.byteLength);
  let pos = 0;
  let pacote = 0; // índice do pacote em montagem: 0 = OpusHead, 1 = OpusTags, 2+ = áudio
  let tamanhoPacote = 0; // bytes já vistos do pacote em montagem
  let toc = 0;
  let segundo = 0;
  let canais = 0;
  let amostras = 0;
  let primeiraConferida = false;
  let fim = false;

  while (pos < arquivo.length) {
    if (!comeca(arquivo, pos, "OggS") || pos + 27 > arquivo.length) {
      return invalido("ilegivel", `página cortada ou lixo no byte ${pos}`);
    }
    const nSegmentos = arquivo[pos + 26];
    const inicioCorpo = pos + 27 + nSegmentos;
    if (inicioCorpo > arquivo.length) return invalido("ilegivel", `página cortada no byte ${pos}`);
    let tamanhoCorpo = 0;
    for (let i = 0; i < nSegmentos; i++) tamanhoCorpo += arquivo[pos + 27 + i];
    const fimPagina = inicioCorpo + tamanhoCorpo;
    if (fimPagina > arquivo.length) return invalido("ilegivel", `página cortada no byte ${pos}`);
    if (crcDaPagina(arquivo, pos, fimPagina) !== dados.getUint32(pos + 22, true)) {
      return invalido("ilegivel", `soma de verificação errada na página do byte ${pos}`);
    }

    const tipo = arquivo[pos + 5];
    const posicao = dados.getBigInt64(pos + 6, true);
    let amostrasDaPagina = 0;
    let completouAudio = false;
    let off = inicioCorpo;

    for (let i = 0; i < nSegmentos; i++) {
      const laco = arquivo[pos + 27 + i];
      // Guarda os dois primeiros bytes do pacote, que podem estar em segmentos diferentes.
      for (let k = 0; k < laco && tamanhoPacote + k < 2; k++) {
        if (tamanhoPacote + k === 0) toc = arquivo[off + k];
        else segundo = arquivo[off + k];
      }
      if (pacote === 0 && tamanhoPacote === 0) {
        if (!comeca(arquivo, off, "OpusHead") || laco < 19) return invalido("nao-e-opus", "o 1º pacote não é OpusHead");
        canais = arquivo[off + 9];
      }
      if (pacote === 1 && tamanhoPacote === 0 && !comeca(arquivo, off, "OpusTags")) {
        return invalido("nao-e-opus", "o 2º pacote não é OpusTags");
      }
      tamanhoPacote += laco;
      off += laco;
      if (laco < 255) {
        // pacote completo nesta página
        if (pacote >= 2 && tamanhoPacote > 0) {
          amostrasDaPagina += amostrasDoPacote(toc, segundo);
          completouAudio = true;
        }
        pacote++;
        tamanhoPacote = 0;
      }
    }

    if (completouAudio) {
      // RFC 7845 §4.5: na 1ª página de áudio com pacote completo, a posição não pode ser
      // menor que as amostras dos pacotes que terminam nela (salvo se for também a última).
      if (!primeiraConferida) {
        primeiraConferida = true;
        if (posicao < BigInt(amostrasDaPagina) && !(tipo & 0x04)) {
          return invalido(
            "primeira-pagina",
            `a 1ª página de áudio declara ${posicao} amostras e contém ${amostrasDaPagina}`,
          );
        }
      }
      amostras += amostrasDaPagina;
    }
    fim = (tipo & 0x04) !== 0;
    pos = fimPagina;
  }

  if (pacote < 2) return invalido("nao-e-opus", "faltam os cabeçalhos do Opus");
  if (amostras === 0) return invalido("sem-audio", "nenhum pacote de áudio");
  if (!fim) return invalido("sem-fim", "a última página não marca o fim do fluxo");
  return { valido: true, canais, amostras };
}

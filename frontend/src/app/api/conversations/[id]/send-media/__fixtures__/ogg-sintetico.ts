// Montador de OGG/Opus sintético para os testes (byte a byte, sem voz de ninguém).
// Fica fora de `ogg-opus.ts` de propósito: o teste não pode montar o arquivo com o
// mesmo código que o valida.

const TABELA_CRC = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let r = i << 24;
    for (let j = 0; j < 8; j++) r = r & 0x80000000 ? (r << 1) ^ 0x04c11db7 : r << 1;
    t[i] = r >>> 0;
  }
  return t;
})();

function crcOgg(b: Uint8Array): number {
  let c = 0;
  for (const x of b) c = ((c << 8) ^ TABELA_CRC[((c >>> 24) ^ x) & 0xff]) >>> 0;
  return c;
}

export function pagina(o: { tipo: number; posicao: bigint; seq: number; pacotes: Uint8Array[] }): Uint8Array {
  const lacos: number[] = [];
  for (const p of o.pacotes) {
    let resto = p.length;
    while (resto >= 255) { lacos.push(255); resto -= 255; }
    lacos.push(resto);
  }
  const corpo = o.pacotes.reduce((n, p) => n + p.length, 0);
  const pg = new Uint8Array(27 + lacos.length + corpo);
  const v = new DataView(pg.buffer);
  pg.set([0x4f, 0x67, 0x67, 0x53], 0); // "OggS"
  pg[5] = o.tipo;
  v.setBigInt64(6, o.posicao, true);
  v.setUint32(14, 0x1234, true); // número de série do fluxo
  v.setUint32(18, o.seq, true);
  pg[26] = lacos.length;
  pg.set(lacos, 27);
  let off = 27 + lacos.length;
  for (const p of o.pacotes) { pg.set(p, off); off += p.length; }
  v.setUint32(22, crcOgg(pg), true);
  return pg;
}

export function opusHead(canais: number): Uint8Array {
  const h = new Uint8Array(19);
  h.set(new TextEncoder().encode("OpusHead"), 0);
  h[8] = 1;
  h[9] = canais;
  new DataView(h.buffer).setUint16(10, 312, true); // pre-skip
  new DataView(h.buffer).setUint32(12, 48000, true);
  return h;
}

export function opusTags(): Uint8Array {
  const t = new Uint8Array(16);
  t.set(new TextEncoder().encode("OpusTags"), 0);
  return t;
}

/** Pacote Opus de 20 ms: TOC 0xF8 (CELT, banda cheia, 1 quadro) + enchimento. */
function pacote20ms(bytes: number): Uint8Array {
  const p = new Uint8Array(bytes).fill(0xaa);
  p[0] = 0xf8;
  return p;
}

/**
 * OGG/Opus sintético: OpusHead, OpusTags e `paginas` páginas de áudio, cada uma com
 * 50 pacotes de 20 ms (48.000 amostras). `posicaoPrimeira` é o que a 1ª página de áudio
 * DECLARA: 48.000 é o correto; menos que isso é o defeito de produção.
 */
export function oggSintetico(o: {
  posicaoPrimeira: bigint;
  canais?: number;
  fim?: boolean;
  paginas?: number;
  bytesPorPacote?: number;
}): Uint8Array {
  const n = o.paginas ?? 2;
  const partes = [
    pagina({ tipo: 0x02, posicao: BigInt(0), seq: 0, pacotes: [opusHead(o.canais ?? 1)] }),
    pagina({ tipo: 0x00, posicao: BigInt(0), seq: 1, pacotes: [opusTags()] }),
  ];
  for (let i = 0; i < n; i++) {
    const ultima = i === n - 1;
    partes.push(
      pagina({
        tipo: ultima && o.fim !== false ? 0x04 : 0x00,
        posicao: o.posicaoPrimeira + BigInt(48000 * i),
        seq: 2 + i,
        pacotes: Array.from({ length: 50 }, () => pacote20ms(o.bytesPorPacote ?? 3)),
      }),
    );
  }
  return juntar(partes);
}

export function juntar(partes: Uint8Array[]): Uint8Array {
  const tudo = new Uint8Array(partes.reduce((n, p) => n + p.length, 0));
  let off = 0;
  for (const p of partes) { tudo.set(p, off); off += p.length; }
  return tudo;
}

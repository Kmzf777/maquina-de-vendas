import { describe, expect, it } from "vitest";
import { validarOggOpus } from "./ogg-opus";
import { juntar, oggSintetico, opusHead, opusTags, pagina } from "./__fixtures__/ogg-sintetico";

// Arquivos sintéticos de `__fixtures__/ogg-sintetico.ts`: 48.000 amostras por página de áudio.
// O defeito de produção (69 de 645 áudios, 2026): a 1ª página de áudio declara uma
// posição MENOR que as amostras que contém. A RFC 7845 §4.5 manda tratar como inválido.

describe("validarOggOpus", () => {
  it("aceita o arquivo cuja 1ª página de áudio declara as amostras que contém", () => {
    const r = validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(48000) }));
    expect(r).toMatchObject({ valido: true, canais: 1 });
  });

  it("recusa o MESMO arquivo quando a 1ª página declara menos amostras do que contém", () => {
    // 47.688 = 48.000 - 312: um dos dois formatos do defeito visto em produção.
    const r = validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(47688) }));
    expect(r).toMatchObject({ valido: false, motivo: "primeira-pagina" });
  });

  it("recusa também quando faltam só 24 amostras (o outro formato do defeito)", () => {
    const r = validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(47976) }));
    expect(r).toMatchObject({ valido: false, motivo: "primeira-pagina" });
  });

  it("aceita posição MAIOR que as amostras (a regra só proíbe menor)", () => {
    expect(validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(48312) })).valido).toBe(true);
  });

  it("informa os canais, para a rota exigir mono", () => {
    expect(validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(48000), canais: 2 }))).toMatchObject({
      valido: true,
      canais: 2,
    });
  });

  it("recusa o que não é OGG (ex.: o WebM enviado sem converter)", () => {
    const webm = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3, 4]);
    expect(validarOggOpus(webm)).toMatchObject({ valido: false, motivo: "nao-e-ogg" });
    expect(validarOggOpus(new Uint8Array(0))).toMatchObject({ valido: false, motivo: "nao-e-ogg" });
  });

  it("recusa arquivo cortado no meio", () => {
    const inteiro = oggSintetico({ posicaoPrimeira: BigInt(48000) });
    const r = validarOggOpus(inteiro.slice(0, inteiro.length - 40));
    expect(r).toMatchObject({ valido: false, motivo: "ilegivel" });
  });

  it("recusa arquivo com byte trocado (soma de verificação da página não bate)", () => {
    const sujo = oggSintetico({ posicaoPrimeira: BigInt(48000) });
    sujo[sujo.length - 1] ^= 0xff;
    expect(validarOggOpus(sujo)).toMatchObject({ valido: false, motivo: "ilegivel" });
  });

  it("recusa fluxo sem a marca de fim", () => {
    const r = validarOggOpus(oggSintetico({ posicaoPrimeira: BigInt(48000), fim: false }));
    expect(r).toMatchObject({ valido: false, motivo: "sem-fim" });
  });

  it("recusa OGG que não é Opus", () => {
    const vorbis = new Uint8Array(30);
    vorbis.set(new TextEncoder().encode("\x01vorbis"), 0);
    const arquivo = pagina({ tipo: 0x06, posicao: BigInt(0), seq: 0, pacotes: [vorbis] });
    expect(validarOggOpus(arquivo)).toMatchObject({ valido: false, motivo: "nao-e-opus" });
  });

  it("recusa OGG só com cabeçalhos, sem áudio", () => {
    const partes = [
      pagina({ tipo: 0x02, posicao: BigInt(0), seq: 0, pacotes: [opusHead(1)] }),
      pagina({ tipo: 0x04, posicao: BigInt(0), seq: 1, pacotes: [opusTags()] }),
    ];
    expect(validarOggOpus(juntar(partes))).toMatchObject({ valido: false, motivo: "sem-audio" });
  });
});

import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

// Caminho de falha do áudio: aqui o conversor (ffmpeg) é simulado para devolver o que
// cada cenário precisa. O validador é o de verdade.

vi.mock("@/lib/supabase/api", () => ({ getServiceSupabase: vi.fn() }));
vi.mock("@/lib/supabase/lead-blocked", () => ({
  isLeadBlocked: vi.fn(async () => false),
  MENSAGEM_LEAD_BLOQUEADO: "bloqueado",
}));
vi.mock("./converter-audio", () => ({ converterParaOggVoz: vi.fn() }));

import { POST } from "./route";
import { converterParaOggVoz } from "./converter-audio";
import { validarOggOpus } from "./ogg-opus";
import { oggSintetico } from "./__fixtures__/ogg-sintetico";
import { getServiceSupabase } from "@/lib/supabase/api";

const BOM = Buffer.from(oggSintetico({ posicaoPrimeira: BigInt(48000) }));
const DEFEITUOSO = Buffer.from(oggSintetico({ posicaoPrimeira: BigInt(47688) }));
const ESTEREO = Buffer.from(oggSintetico({ posicaoPrimeira: BigInt(48000), canais: 2 }));
// 10 páginas x 50 pacotes x 1.200 bytes = ~600 KB: válido, mas acima do limite do ícone de voz.
const BOM_GRANDE = Buffer.from(oggSintetico({ posicaoPrimeira: BigInt(48000), paginas: 10, bytesPorPacote: 1200 }));

const LEAD = {
  id: "lead-1",
  phone: "5537932140027",
  wa_id: "553732140027",
  wa_id_confirmed_at: "2026-09-23T14:29:31Z",
  last_customer_message_at: null,
  bsuid: null,
  opt_out: false,
};

const inseridos: Record<string, unknown>[] = [];

function instalar() {
  inseridos.length = 0;
  const conv = {
    id: "conv-1",
    stage: "secretaria",
    leads: LEAD,
    channels: { id: "ch-1", provider: "meta_cloud", provider_config: { phone_number_id: "pn", access_token: "tok" } },
  };
  const from = () => {
    const b: Record<string, unknown> = {};
    for (const m of ["select", "eq", "limit", "update", "order"]) b[m] = () => b;
    b.single = async () => ({ data: conv, error: null });
    b.maybeSingle = async () => ({ data: null, error: null });
    b.insert = (linha: Record<string, unknown>) => {
      inseridos.push(linha);
      return Promise.resolve({ data: null, error: null });
    };
    b.then = (ok: (r: unknown) => unknown) => Promise.resolve({ data: null, error: null }).then(ok);
    return b;
  };
  const storage = {
    from: () => ({
      upload: async () => ({ error: null }),
      getPublicUrl: () => ({ data: { publicUrl: "https://storage/x.ogg" } }),
    }),
  };
  vi.mocked(getServiceSupabase).mockResolvedValue({ from, storage } as never);
  global.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    json: async () => ({ id: "media-1", messages: [{ id: "wamid.X" }] }),
    text: async () => "",
  })) as never;
}

const enviar = (arquivo: File) => {
  const form = new FormData();
  form.append("file", arquivo, arquivo.name);
  form.append("filename", arquivo.name);
  return POST(
    new NextRequest("http://localhost/api/conversations/conv-1/send-media", { method: "POST", body: form }),
    { params: Promise.resolve({ id: "conv-1" }) },
  );
};

const gravacao = () => new File([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 9, 9])], "audio.webm", { type: "audio/webm;codecs=opus" });

function chamadas(sufixo: "/media" | "/messages"): RequestInit[] {
  const todas = vi.mocked(global.fetch).mock.calls as unknown as [string, RequestInit][];
  return todas.filter(([url]) => String(url).endsWith(sufixo)).map(([, init]) => init);
}

async function arquivoEnviado(): Promise<Buffer> {
  const upload = chamadas("/media")[0].body as FormData;
  return Buffer.from(await (upload.get("file") as File).arrayBuffer());
}

const modos = () => vi.mocked(converterParaOggVoz).mock.calls.map(([, , o]) => `${o.modo}@${o.kbps}`);

afterEach(() => vi.resetAllMocks());

describe("POST send-media — áudio que sai inválido da conversão", () => {
  it("reconverte uma vez de outro jeito (via WAV) e envia o arquivo bom", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValueOnce(DEFEITUOSO).mockResolvedValueOnce(BOM);

    const res = await enviar(gravacao());

    expect(res.status).toBe(200);
    expect(modos()).toEqual(["direto@32", "via-wav@32"]);
    expect((await arquivoEnviado()).equals(BOM)).toBe(true);
    expect(JSON.parse(String(chamadas("/messages")[0].body)).audio).toEqual({ id: "media-1", voice: true });
  });

  it("se continuar inválido, NÃO envia nada e avisa o vendedor para gravar de novo", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValue(DEFEITUOSO);

    const res = await enviar(gravacao());

    expect(res.status).toBe(422);
    const { error } = await res.json();
    expect(error).toMatch(/não foi enviado/i);
    expect(error).toMatch(/grave de novo/i);
    expect(modos()).toEqual(["direto@32", "via-wav@32"]);
    expect(chamadas("/media")).toHaveLength(0);
    expect(chamadas("/messages")).toHaveLength(0);
    expect(inseridos).toHaveLength(0);
  });

  it("se a conversão falhar nas duas tentativas, também não envia e avisa", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockRejectedValue(new Error("ffmpeg saiu com erro"));

    const res = await enviar(gravacao());

    expect(res.status).toBe(422);
    expect((await res.json()).error).toMatch(/grave de novo/i);
    expect(chamadas("/media")).toHaveLength(0);
    expect(chamadas("/messages")).toHaveLength(0);
  });

  it("saída estéreo conta como inválida (voz exige mono)", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValueOnce(ESTEREO).mockResolvedValueOnce(BOM);

    const res = await enviar(gravacao());

    expect(res.status).toBe(200);
    expect((await arquivoEnviado()).equals(BOM)).toBe(true);
  });
});

describe("POST send-media — limite de 512 KB do ícone de voz", () => {
  it("acima de 512 KB, recodifica mais leve (16 kbps) e envia a versão que cabe", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValueOnce(BOM_GRANDE).mockResolvedValueOnce(BOM);

    const res = await enviar(gravacao());

    expect(res.status).toBe(200);
    expect(modos()).toEqual(["direto@32", "direto@16"]);
    expect((await arquivoEnviado()).equals(BOM)).toBe(true);
  });

  it("se nem a 16 kbps couber (áudio muito longo), envia assim mesmo como voz: toca, só troca o ícone", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValue(BOM_GRANDE);

    const res = await enviar(gravacao());

    expect(res.status).toBe(200);
    expect(modos()).toEqual(["direto@32", "direto@16"]);
    expect(validarOggOpus(await arquivoEnviado()).valido).toBe(true);
    expect(JSON.parse(String(chamadas("/messages")[0].body)).audio).toEqual({ id: "media-1", voice: true });
  });

  it("se a versão leve sair inválida, fica com a de 32 kbps que já era válida", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValueOnce(BOM_GRANDE).mockResolvedValueOnce(DEFEITUOSO);

    const res = await enviar(gravacao());

    expect(res.status).toBe(200);
    expect((await arquivoEnviado()).equals(BOM_GRANDE)).toBe(true);
  });
});

describe("POST send-media — arquivo que já chega em OGG", () => {
  it("OGG/Opus mono válido segue sem conversão, como voz", async () => {
    instalar();
    const res = await enviar(new File([new Uint8Array(BOM)], "audio.ogg", { type: "audio/ogg" }));

    expect(res.status).toBe(200);
    expect(converterParaOggVoz).not.toHaveBeenCalled();
    expect((await arquivoEnviado()).equals(BOM)).toBe(true);
    expect(JSON.parse(String(chamadas("/messages")[0].body)).audio).toEqual({ id: "media-1", voice: true });
  });

  it("OGG com a 1ª página errada não é repassado: passa pela conversão", async () => {
    instalar();
    vi.mocked(converterParaOggVoz).mockResolvedValueOnce(BOM);

    const res = await enviar(new File([new Uint8Array(DEFEITUOSO)], "audio.ogg", { type: "audio/ogg;codecs=opus" }));

    expect(res.status).toBe(200);
    expect(modos()).toEqual(["direto@32"]);
    expect((await arquivoEnviado()).equals(BOM)).toBe(true);
  });
});

/**
 * @vitest-environment jsdom
 *
 * Pop-up de repasse (E24/E27): o hook consulta /api/me/repasses-pendentes a cada 20 s e
 * quando o realtime de `deals` avisa. Rede e realtime são dublês: nada sai da máquina.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

const rt = vi.hoisted(() => ({
  aoMudar: null as null | (() => void),
  aoStatus: null as null | ((s: string) => void),
  canais: [] as string[],
  removidos: 0,
  filtro: null as unknown,
}));
const aviso = vi.hoisted(() => ({
  tocarSomDeLeadNovo: vi.fn(),
  notificarNavegador: vi.fn(),
  permissaoDeNotificacao: vi.fn(() => "granted"),
  pedirPermissaoDeNotificacao: vi.fn(async () => "granted"),
}));

vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    channel: (nome: string) => {
      rt.canais.push(nome);
      const canal = {
        on: (_tipo: string, filtro: unknown, cb: () => void) => {
          rt.filtro = filtro;
          rt.aoMudar = cb;
          return canal;
        },
        subscribe: (cb: (s: string) => void) => {
          rt.aoStatus = cb;
          return canal;
        },
      };
      return canal;
    },
    removeChannel: () => {
      rt.removidos += 1;
    },
  }),
}));
vi.mock("@/lib/repasse-aviso", () => aviso);

import { INTERVALO_MS, useRepassesPendentes } from "./use-repasses-pendentes";
import { lerRepassesEsperando, limparRepassesEsperando } from "@/lib/repasses-store";

const JOAO = "joao-id";
const JANELAS = [{ user_id: JOAO, startMin: 600, endMin: 960, weekdays: [1, 2, 3, 4, 5], excludedDates: [] }];

function repasse(id: string, occurredAt: string, meu = true) {
  return {
    id, lead_id: `lead-${id}`, primeiro_nome: "Marcos", segmento: "atacado",
    motivo_codigo: "pediu_vendedor", motivo: null, qualificado_regra: null, pediu_humano: null,
    resumo: null, occurred_at: occurredAt, vendedor_id: JOAO, vendedor: "João Brás", meu,
  };
}

let resposta: { ok: boolean; corpo: unknown };
const fetchMock = vi.fn(async () => ({ ok: resposta.ok, status: resposta.ok ? 200 : 500, json: async () => resposta.corpo }));

function responder(repasses: unknown[], extra: Record<string, unknown> = {}) {
  resposta = { ok: true, corpo: { user_id: JOAO, papel: "vendedor", recebe_repasse: true, janelas: JANELAS, repasses, ...extra } };
}

async function passar(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-07T11:00:00-03:00")); // segunda, dentro do horário
  vi.stubGlobal("fetch", fetchMock);
  localStorage.clear();
  rt.aoMudar = null;
  rt.aoStatus = null;
  rt.canais = [];
  rt.removidos = 0;
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  responder([]);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("useRepassesPendentes", () => {
  it("repasse novo no horário vira pop-up e toca o som uma vez", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(fetchMock).toHaveBeenCalledWith("/api/me/repasses-pendentes", expect.anything());
    expect(result.current.popups.map((r) => r.id)).toEqual(["a"]);
    expect(aviso.tocarSomDeLeadNovo).toHaveBeenCalledTimes(1);
  });

  it("consulta de novo a cada 20 s e não repete o aviso do mesmo repasse", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    await passar(INTERVALO_MS);
    await passar(INTERVALO_MS);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(aviso.tocarSomDeLeadNovo).toHaveBeenCalledTimes(1);
    expect(result.current.popups).toHaveLength(1);
  });

  it("realtime: mudança em deals acorda a consulta sem esperar os 20 s", async () => {
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(result.current.popups).toEqual([]);
    expect(rt.filtro).toMatchObject({ schema: "public", table: "deals" });

    responder([repasse("b", "2026-12-07T11:00:00-03:00")]);
    // O card nasce em 2 ou 3 gravações: várias mudanças seguidas viram UMA consulta.
    act(() => {
      rt.aoMudar!();
      rt.aoMudar!();
      rt.aoMudar!();
    });
    await passar(2000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.popups.map((r) => r.id)).toEqual(["b"]);
    expect(aviso.tocarSomDeLeadNovo).toHaveBeenCalledTimes(1);
  });

  it("realtime: reconexão do canal consulta de novo (o realtime não tem replay)", async () => {
    renderHook(() => useRepassesPendentes());
    await passar(0);
    act(() => rt.aoStatus!("SUBSCRIBED")); // primeira entrada: nada
    await passar(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    act(() => rt.aoStatus!("SUBSCRIBED")); // voltou de uma queda
    await passar(0);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("admin vê o pop-up sem som e sem notificação do navegador", async () => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    responder([repasse("a", "2026-12-07T10:59:40-03:00", false)], { papel: "admin", user_id: "adm", recebe_repasse: false });
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(result.current.popups).toHaveLength(1);
    expect(aviso.tocarSomDeLeadNovo).not.toHaveBeenCalled();
    expect(aviso.notificarNavegador).not.toHaveBeenCalled();
  });

  it("aba em segundo plano: manda a notificação do navegador", async () => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(aviso.notificarNavegador).toHaveBeenCalledTimes(1);
    expect(aviso.notificarNavegador).toHaveBeenCalledWith(expect.objectContaining({ id: "a" }));
  });

  it("aba na frente: não manda notificação do navegador", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(aviso.notificarNavegador).not.toHaveBeenCalled();
  });

  it("'Depois' tira do pop-up, põe na lista e sobrevive a recarregar a página", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    const { result, unmount } = renderHook(() => useRepassesPendentes());
    await passar(0);
    act(() => result.current.adiar("a"));
    expect(result.current.popups).toEqual([]);
    expect(result.current.esperando.map((r) => r.id)).toEqual(["a"]);
    unmount();

    const outra = renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(outra.result.current.popups).toEqual([]);
    expect(outra.result.current.esperando.map((r) => r.id)).toEqual(["a"]);
    expect(aviso.tocarSomDeLeadNovo).toHaveBeenCalledTimes(1);
  });

  // H32 (Rafael, 07/12/2026): sem cartão de "N leads chegaram fora do horário". Quem chega
  // fora do horário vai calado para a lista do bloco; nada flutua, nada toca, o título não muda.
  it("fora do horário: vai calado para a lista, sem cartão, sem som e sem mexer no título", async () => {
    vi.setSystemTime(new Date("2026-12-07T22:00:00-03:00"));
    document.title = "CRM Canastra";
    responder([repasse("n1", "2026-12-07T21:59:50-03:00"), repasse("n2", "2026-12-07T21:30:00-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    expect(result.current.popups).toEqual([]);
    expect(result.current.esperando.map((r) => r.id)).toEqual(["n2", "n1"]);
    expect(lerRepassesEsperando().esperando.map((r) => r.id)).toEqual(["n2", "n1"]);
    expect(aviso.tocarSomDeLeadNovo).not.toHaveBeenCalled();
    expect(aviso.notificarNavegador).not.toHaveBeenCalled();
    expect(document.title).toBe("CRM Canastra");
    // O contrato do hook não oferece mais resumo nem "reconhecer".
    expect(result.current).not.toHaveProperty("mostrarResumo");
    expect(result.current).not.toHaveProperty("fora");
    expect(result.current).not.toHaveProperty("reconhecerResumo");
  });

  it("no começo do horário os que chegaram de noite continuam na lista, sem virar pop-up", async () => {
    vi.setSystemTime(new Date("2026-12-07T09:59:50-03:00"));
    responder([repasse("n1", "2026-12-07T09:55:00-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    await passar(INTERVALO_MS); // 10h00: dentro do horário
    expect(result.current.popups).toEqual([]);
    expect(result.current.esperando.map((r) => r.id)).toEqual(["n1"]);
    expect(aviso.tocarSomDeLeadNovo).not.toHaveBeenCalled();
  });

  it("falha da rota mantém o que estava na tela", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    resposta = { ok: false, corpo: {} };
    await passar(INTERVALO_MS);
    expect(result.current.popups.map((r) => r.id)).toEqual(["a"]);
  });

  it("repasse respondido some da tela na consulta seguinte", async () => {
    responder([repasse("a", "2026-12-07T10:59:40-03:00")]);
    const { result } = renderHook(() => useRepassesPendentes());
    await passar(0);
    responder([]);
    await passar(INTERVALO_MS);
    expect(result.current.popups).toEqual([]);
    expect(result.current.esperando).toEqual([]);
  });

  it("desmontar solta o canal e para o relógio", async () => {
    const { unmount } = renderHook(() => useRepassesPendentes());
    await passar(0);
    unmount();
    expect(rt.removidos).toBe(1);
    await passar(INTERVALO_MS * 3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  // H1(a): o contador mora em /conversas; o hook (um só, no shell) entrega a lista a ele.
  it("publica a lista de espera para o bloco de /conversas e limpa ao desmontar", async () => {
    limparRepassesEsperando();
    responder([repasse("velho", "2026-12-07T10:20:00-03:00"), repasse("novo", "2026-12-07T10:59:40-03:00")]);
    const { result, unmount } = renderHook(() => useRepassesPendentes());
    await passar(0);
    // "velho" (mais de 10 min) vai direto para a lista; "novo" é pop-up.
    expect(lerRepassesEsperando().esperando.map((r) => r.id)).toEqual(["velho"]);
    expect(lerRepassesEsperando().agoraMs).toBe(new Date("2026-12-07T11:00:00-03:00").getTime());
    act(() => result.current.adiar("novo"));
    expect(lerRepassesEsperando().esperando.map((r) => r.id)).toEqual(["velho", "novo"]);
    unmount();
    expect(lerRepassesEsperando().esperando).toEqual([]);
  });
});

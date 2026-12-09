/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  dispensar,
  EVENTO_ERRO_ENVIO,
  lerDispensados,
  lerFalhasLocais,
  limparFalhasDaConversa,
  registrarFalhaLocal,
} from "./erro-envio-local";

afterEach(() => {
  localStorage.clear();
  vi.useRealTimers();
});

const BASE = { conversation_id: "c1", lead_id: "l1", primeiro_nome: "Marcos", tipo: "texto" as const };

describe("falhas na hora, guardadas no navegador", () => {
  it("registra com origem local, avisa a tela por evento e sobrevive a recarregar", () => {
    const ouvinte = vi.fn();
    window.addEventListener(EVENTO_ERRO_ENVIO, ouvinte);
    registrarFalhaLocal({ ...BASE, codigo: 131047, http: 500, texto_servidor: "Meta API error: {…}" });
    window.removeEventListener(EVENTO_ERRO_ENVIO, ouvinte);

    expect(ouvinte).toHaveBeenCalledTimes(1);
    const [f] = lerFalhasLocais();
    expect(f).toMatchObject({ ...BASE, codigo: 131047, origem: "local", status: "local", http: 500 });
    expect(f.id).toMatch(/^local_/);
    expect(typeof f.created_at).toBe("string");
  });

  it("não guarda o texto da mensagem (só tipo e motivo)", () => {
    registrarFalhaLocal({ ...BASE, codigo: null });
    expect(localStorage.getItem("crm:erro-envio:locais")).not.toContain("tabela");
    expect(Object.keys(lerFalhasLocais()[0])).not.toContain("content");
  });

  it("um envio que deu certo na mesma conversa limpa as falhas dela, e só dela", () => {
    registrarFalhaLocal({ ...BASE, codigo: null });
    registrarFalhaLocal({ ...BASE, conversation_id: "c2", codigo: null });
    limparFalhasDaConversa("c1");
    expect(lerFalhasLocais().map((f) => f.conversation_id)).toEqual(["c2"]);
  });

  it("guarda a falha por 30 dias, igual à janela do servidor, e descarta depois", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-08T10:00:00Z"));
    registrarFalhaLocal({ ...BASE, codigo: null });
    vi.setSystemTime(new Date("2026-12-08T09:59:59Z"));
    expect(lerFalhasLocais()).toHaveLength(1);
    vi.setSystemTime(new Date("2026-12-08T10:00:01Z"));
    expect(lerFalhasLocais()).toEqual([]);
  });

  it("guarda no máximo 20 (as mais novas)", () => {
    for (let i = 0; i < 25; i++) registrarFalhaLocal({ ...BASE, conversation_id: `c${i}`, codigo: null });
    const lista = lerFalhasLocais();
    expect(lista).toHaveLength(20);
    expect(lista.some((f) => f.conversation_id === "c24")).toBe(true);
    expect(lista.some((f) => f.conversation_id === "c0")).toBe(false);
  });

  it("localStorage estragado não quebra", () => {
    localStorage.setItem("crm:erro-envio:locais", "{nao é json");
    expect(lerFalhasLocais()).toEqual([]);
  });
});

describe("'Ok, vi' por usuário", () => {
  it("guarda os ids vistos por usuário e avisa a tela", () => {
    const ouvinte = vi.fn();
    window.addEventListener(EVENTO_ERRO_ENVIO, ouvinte);
    dispensar("joao", ["m1", "m2"]);
    window.removeEventListener(EVENTO_ERRO_ENVIO, ouvinte);
    expect(ouvinte).toHaveBeenCalled();
    expect([...lerDispensados("joao")].sort()).toEqual(["m1", "m2"]);
    expect(lerDispensados("rafa").size).toBe(0);
  });

  it("acumula e não passa de 500 ids", () => {
    dispensar("joao", Array.from({ length: 600 }, (_, i) => `m${i}`));
    expect(lerDispensados("joao").size).toBe(500);
    expect(lerDispensados("joao").has("m599")).toBe(true);
  });

  it("dispensar uma falha local também a apaga do navegador", () => {
    registrarFalhaLocal({ ...BASE, codigo: null });
    const [f] = lerFalhasLocais();
    dispensar("joao", [f.id]);
    expect(lerFalhasLocais()).toEqual([]);
  });
});

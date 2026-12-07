/**
 * @vitest-environment jsdom
 *
 * Bloco do Dashboard, só para administrador (H31, resposta 14 A): quanto o João já respondeu
 * do aviso "João, leia", o que está em "não sei", e as últimas respostas com desfazer.
 * Mora na prateleira `AvisosDoTopo`: ocupa lugar na página, nunca flutua.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { PendenciasAdminBloco } from "./pendencias-admin-bloco";

let status: number;
let corpo: unknown;
const chamadas: { url: string; metodo: string }[] = [];

const RESUMO = {
  total: 311, faltam: 270, resolvidas: 37, nao_sei: 4, caducaram: 4,
  por_tipo: {
    segmento: { total: 93, faltam: 80, resolvidas: 10, nao_sei: 1, caducaram: 2 },
    venda: { total: 143, faltam: 120, resolvidas: 20, nao_sei: 2, caducaram: 1 },
  },
  ultimas: [
    { id: "p9", tipo: "segmento", primeiro_nome: "José", resposta: "private_label", rotulo: "Private label", estado: "resolvida", respondida_em: "2026-12-08T13:00:00Z" },
  ],
};

beforeEach(() => {
  status = 200;
  corpo = RESUMO;
  chamadas.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    chamadas.push({ url, metodo: init?.method ?? "GET" });
    return new Response(JSON.stringify(init?.method === "POST" ? { ok: true } : corpo), { status: init?.method === "POST" ? 200 : status });
  }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("PendenciasAdminBloco", () => {
  it("vendedor (403): não desenha nada", async () => {
    status = 403;
    const { container } = render(<PendenciasAdminBloco />);
    await waitFor(() => expect(chamadas).toHaveLength(1));
    expect(container.innerHTML).toBe("");
  });

  it("sem pendência carregada: não desenha nada", async () => {
    corpo = { ...RESUMO, total: 0, ultimas: [], por_tipo: {} };
    const { container } = render(<PendenciasAdminBloco />);
    await waitFor(() => expect(chamadas).toHaveLength(1));
    expect(container.innerHTML).toBe("");
  });

  it("mostra quanto falta, por tipo, e se explica sozinho", async () => {
    render(<PendenciasAdminBloco />);
    expect(await screen.findByText(/faltam 270 de 311/i)).toBeTruthy();
    expect(screen.getByText(/aviso "joão, leia"/i)).toBeTruthy();
    expect(screen.getByText(/4 em "não sei"/i)).toBeTruthy();
    expect(screen.getByText(/segmento do cliente/i)).toBeTruthy();
    expect(screen.getByText(/kit, pedido ou venda real/i)).toBeTruthy();
  });

  it("não flutua", async () => {
    const { container } = render(<PendenciasAdminBloco />);
    await screen.findByText(/faltam 270/i);
    expect(container.innerHTML).not.toMatch(/\b(fixed|absolute|sticky)\b/);
  });

  it("última resposta com desfazer: chama a rota e relê", async () => {
    render(<PendenciasAdminBloco />);
    expect(await screen.findByText(/José/)).toBeTruthy();
    expect(screen.getByText(/Private label/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /desfazer/i }));
    await waitFor(() => expect(chamadas.some((c) => c.url === "/api/me/pendencias/p9/desfazer" && c.metodo === "POST")).toBe(true));
    await waitFor(() => expect(chamadas.filter((c) => c.metodo === "GET")).toHaveLength(2));
  });
});

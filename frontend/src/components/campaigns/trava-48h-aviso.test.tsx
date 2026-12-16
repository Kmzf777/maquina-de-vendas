/**
 * @vitest-environment jsdom
 *
 * Aviso da trava 1 da H117 no detalhe do disparo (16/12/2026).
 *
 * "9 A 10 A 11 A e opção de enviar mesmo assim": quem recebeu mensagem automática do João
 * nas últimas 48 h sai do disparo sozinho (o servidor garante). A tela mostra quantos e
 * quem saiu (nome, último toque) e oferece "Enviar mesmo assim", que reinclui todos com
 * um clique.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { Trava48hAviso } from "./trava-48h-aviso";

type Sai = { lead_id: string; nome: string | null; telefone: string; ultimo_toque_em: string; template: string | null };

const ANA: Sai = {
  lead_id: "ana", nome: "Ana", telefone: "5534990000001",
  ultimo_toque_em: "2026-12-15T13:30:00.000Z", template: "joao_novo_atacado_1",
};

function servidor(saemPrimeiro: Sai[]) {
  let saem = saemPrimeiro;
  const chamadas: Array<{ url: string; metodo: string }> = [];
  const fetchFalso = vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? "GET";
    chamadas.push({ url, metodo });
    if (metodo === "POST") {
      const n = saem.length;
      saem = [];
      return new Response(JSON.stringify({ liberados: n }), { status: 200 });
    }
    return new Response(JSON.stringify({ saem }), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchFalso);
  return chamadas;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Trava48hAviso", () => {
  it("mostra quantos e quem sai, com o último toque", async () => {
    servidor([ANA]);
    render(<Trava48hAviso broadcastId="natal" />);
    expect(await screen.findByText(/1 lead sai deste disparo/)).toBeTruthy();
    expect(screen.getByText(/receberam mensagem automática do João nas últimas 48 h/)).toBeTruthy();
    expect(screen.getByText("Ana")).toBeTruthy();
    expect(screen.getByText(/15\/12/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Enviar mesmo assim" })).toBeTruthy();
  });

  it("enviar mesmo assim libera todos com um clique e o aviso diz que voltaram", async () => {
    const chamadas = servidor([ANA]);
    const onMudou = vi.fn();
    render(<Trava48hAviso broadcastId="natal" onMudou={onMudou} />);
    fireEvent.click(await screen.findByRole("button", { name: "Enviar mesmo assim" }));
    await waitFor(() => expect(screen.getByText(/1 lead voltou para o disparo/)).toBeTruthy());
    expect(chamadas.some((c) => c.metodo === "POST" && c.url === "/api/broadcasts/natal/trava-48h")).toBe(true);
    expect(onMudou).toHaveBeenCalled();
  });

  it("ninguém sai: não mostra nada", async () => {
    const chamadas = servidor([]);
    const { container } = render(<Trava48hAviso broadcastId="natal" />);
    await waitFor(() => expect(chamadas.length).toBe(1));
    expect(container.textContent).toBe("");
  });
});

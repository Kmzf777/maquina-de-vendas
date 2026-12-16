/**
 * @vitest-environment jsdom
 *
 * "Iniciar" do disparo com a trava de 48 h da H117 (16/12/2026).
 *
 * O Rafael escolheu, palavras dele: "Sim, perguntar". O botão Iniciar PARA e pergunta, como
 * o modal de spam: se há leads na trava (receberam mensagem automática do João nas últimas
 * 48 h), mostra "N leads saem deste disparo" com a lista e duas opções:
 *   - "Iniciar sem eles": inicia; o worker pula esses leads;
 *   - "Enviar mesmo assim": libera todos (POST /trava-48h) e inicia.
 * Sem leads na trava, inicia como hoje. Na lista de disparos, como no spam, o Iniciar leva
 * ao detalhe, onde a pergunta é feita.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn(), back: vi.fn() }) }));

import { BroadcastDetail } from "./broadcast-detail";
import { BroadcastList } from "./broadcast-list";
import { Trava48hModal } from "./trava-48h-modal";
import type { Broadcast } from "@/lib/types";

type Sai = { lead_id: string; nome: string | null; telefone: string; ultimo_toque_em: string; template: string | null };

const ANA: Sai = {
  lead_id: "ana", nome: "Ana", telefone: "5534990000001",
  ultimo_toque_em: "2026-12-15T13:30:00.000Z", template: "joao_novo_atacado_1",
};

const DISPARO: Broadcast = {
  id: "natal", name: "Natal", channel_id: "ch", template_name: "promo_natal", template_preset_id: null,
  template_variables: {}, total_leads: 2, sent: 0, failed: 0, delivered: 0, template_language_code: "pt_BR",
  status: "draft", scheduled_at: null, send_interval_min: 0, send_interval_max: 0, cadence_id: null,
  agent_profile_id: null, move_to_stage_id: null, created_at: "2026-12-16T10:00:00Z", updated_at: "2026-12-16T10:00:00Z",
};

let saem: Sai[] = [];
let chamadas: Array<{ url: string; metodo: string }> = [];

function json(body: unknown) {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

beforeEach(() => {
  chamadas = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? "GET";
    chamadas.push({ url, metodo });
    if (url.endsWith("/trava-48h")) {
      if (metodo === "POST") {
        const n = saem.length;
        saem = [];
        return json({ liberados: n });
      }
      return json({ saem });
    }
    if (url.endsWith("/spam-check")) return json({ conflicts: [] });
    if (url.endsWith("/start")) return json({ status: "started" });
    if (url.endsWith("/leads")) return json([]);
    if (url.endsWith("/metrics")) return json({});
    return json(DISPARO);
  }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  push.mockReset();
});

const iniciou = () => chamadas.some((c) => c.url === "/api/broadcasts/natal/start" && c.metodo === "POST");
const liberou = () => chamadas.some((c) => c.url === "/api/broadcasts/natal/trava-48h" && c.metodo === "POST");

async function clicarIniciarNoDetalhe() {
  render(<BroadcastDetail broadcastId="natal" />);
  fireEvent.click(await screen.findByRole("button", { name: /Iniciar/ }));
}

describe("Trava48hModal", () => {
  it("mostra quantos saem, a lista e as duas opções", () => {
    const semEles = vi.fn();
    const mesmoAssim = vi.fn();
    render(<Trava48hModal saem={[ANA]} ocupado={false} onSemEles={semEles} onMesmoAssim={mesmoAssim} onFechar={vi.fn()} />);
    const modal = screen.getByRole("dialog");
    expect(within(modal).getByText(/1 lead sai deste disparo/)).toBeTruthy();
    expect(within(modal).getByText("Ana")).toBeTruthy();
    fireEvent.click(within(modal).getByRole("button", { name: "Iniciar sem eles" }));
    fireEvent.click(within(modal).getByRole("button", { name: "Enviar mesmo assim" }));
    expect(semEles).toHaveBeenCalledOnce();
    expect(mesmoAssim).toHaveBeenCalledOnce();
  });
});

describe("Iniciar no detalhe do disparo", () => {
  it("com leads na trava: para e pergunta, sem iniciar", async () => {
    saem = [ANA];
    await clicarIniciarNoDetalhe();
    const modal = await screen.findByRole("dialog");
    expect(within(modal).getByText(/1 lead sai deste disparo/)).toBeTruthy();
    expect(iniciou()).toBe(false);
  });

  it("Iniciar sem eles: inicia sem liberar", async () => {
    saem = [ANA];
    await clicarIniciarNoDetalhe();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Iniciar sem eles" }));
    await waitFor(() => expect(iniciou()).toBe(true));
    expect(liberou()).toBe(false);
  });

  it("Enviar mesmo assim: libera e inicia, nessa ordem", async () => {
    saem = [ANA];
    await clicarIniciarNoDetalhe();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Enviar mesmo assim" }));
    await waitFor(() => expect(iniciou()).toBe(true));
    const iLibera = chamadas.findIndex((c) => c.url.endsWith("/trava-48h") && c.metodo === "POST");
    const iInicia = chamadas.findIndex((c) => c.url.endsWith("/start"));
    expect(iLibera).toBeGreaterThan(-1);
    expect(iLibera).toBeLessThan(iInicia);
  });

  it("sem leads na trava: inicia como hoje, sem pergunta", async () => {
    saem = [];
    await clicarIniciarNoDetalhe();
    await waitFor(() => expect(iniciou()).toBe(true));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("Iniciar na lista de disparos", () => {
  it("com leads na trava: leva ao detalhe, sem iniciar", async () => {
    saem = [ANA];
    render(<BroadcastList broadcasts={[DISPARO]} onRefresh={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Iniciar/ }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/campanhas/disparos/natal"));
    expect(iniciou()).toBe(false);
  });

  it("sem leads na trava: inicia como hoje", async () => {
    saem = [];
    render(<BroadcastList broadcasts={[DISPARO]} onRefresh={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Iniciar/ }));
    await waitFor(() => expect(iniciou()).toBe(true));
  });
});

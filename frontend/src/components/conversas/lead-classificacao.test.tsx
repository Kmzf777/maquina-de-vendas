/**
 * @vitest-environment jsdom
 *
 * S5 (05/12/2026): "lead bom" com um toque e segmento editável no cabeçalho da conversa.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { LeadClassificacao } from "./lead-classificacao";

type Estado = Record<string, unknown>;
const BASE: Estado = {
  lead_id: "lead-1", lead_bom: false, lead_bom_em: null, lead_bom_por: null,
  segmento: "atacado", segmento_fonte: null, segmento_por: null, segmento_em: null,
};

let chamadas: { url: string; init?: RequestInit }[];
let respostas: Record<string, { status?: number; corpo: unknown }>;

function resposta(url: string) {
  const chave = Object.keys(respostas).find((k) => url.endsWith(k));
  const r = chave ? respostas[chave] : { status: 404, corpo: {} };
  const status = r.status ?? 200;
  return { ok: status < 400, status, json: async () => r.corpo } as Response;
}

beforeEach(() => {
  chamadas = [];
  respostas = { "/classificacao": { corpo: BASE } };
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    chamadas.push({ url, init });
    return resposta(url);
  }) as unknown as typeof fetch;
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const posts = () => chamadas.filter((c) => c.init?.method === "POST");
const corpo = (c: { init?: RequestInit }) => JSON.parse(String(c.init?.body));

describe("LeadClassificacao — lead bom", () => {
  it("um toque marca e o botão fica aceso com quem e quando", async () => {
    respostas["/lead-bom"] = {
      corpo: { ...BASE, lead_bom: true, lead_bom_por: "joao@cafecanastra.com", lead_bom_em: "2026-12-05T17:10:00+00:00", mudou: true },
    };
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Lead bom" });
    expect(botao.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(botao);
    await waitFor(() => expect(botao.getAttribute("aria-pressed")).toBe("true"));
    expect(posts()).toHaveLength(1);
    expect(posts()[0].url).toBe("/api/leads/lead-1/lead-bom");
    expect(corpo(posts()[0])).toEqual({ marcado: true });
    expect(botao.getAttribute("title")).toContain("joao@cafecanastra.com");
  });

  it("desmarcar pede confirmação; sem confirmar, nada é enviado", async () => {
    respostas["/classificacao"] = { corpo: { ...BASE, lead_bom: true, lead_bom_por: "joao@x" } };
    const confirma = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Lead bom" });
    expect(botao.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(botao);
    expect(confirma).toHaveBeenCalled();
    expect(posts()).toHaveLength(0);

    confirma.mockReturnValue(true);
    respostas["/lead-bom"] = { corpo: { ...BASE, lead_bom: false, mudou: true } };
    fireEvent.click(botao);
    await waitFor(() => expect(botao.getAttribute("aria-pressed")).toBe("false"));
    expect(corpo(posts()[0])).toEqual({ marcado: false });
  });

  it("se o servidor recusar, o botão volta ao estado anterior", async () => {
    respostas["/lead-bom"] = { status: 503, corpo: { detail: "indisponível" } };
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Lead bom" });
    fireEvent.click(botao);
    await waitFor(() => expect(posts()).toHaveLength(1));
    await waitFor(() => expect(botao.getAttribute("aria-pressed")).toBe("false"));
  });

  it("banco sem a migração (503 na leitura): não mostra controle nenhum", async () => {
    respostas["/classificacao"] = { status: 503, corpo: {} };
    const { container } = render(<LeadClassificacao leadId="lead-1" />);
    await waitFor(() => expect(chamadas).toHaveLength(1));
    expect(container.querySelector("button")).toBeNull();
  });

  it("trocar de conversa busca o estado do outro lead", async () => {
    const { rerender } = render(<LeadClassificacao leadId="lead-1" />);
    await screen.findByRole("button", { name: "Lead bom" });
    rerender(<LeadClassificacao leadId="lead-2" />);
    await waitFor(() => expect(chamadas.some((c) => c.url === "/api/leads/lead-2/classificacao")).toBe(true));
  });
});

describe("LeadClassificacao — segmento", () => {
  it("mostra o segmento atual; sem segmento mostra 'A definir'", async () => {
    render(<LeadClassificacao leadId="lead-1" />);
    expect((await screen.findByRole("button", { name: "Segmento do lead" })).textContent).toContain("Atacado");
    cleanup();
    respostas["/classificacao"] = { corpo: { ...BASE, segmento: null } };
    render(<LeadClassificacao leadId="lead-1" />);
    expect((await screen.findByRole("button", { name: "Segmento do lead" })).textContent).toContain("A definir");
  });

  it("abre as quatro opções, sem brinde, com a dica do brinde", async () => {
    render(<LeadClassificacao leadId="lead-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Segmento do lead" }));
    const opcoes = screen.getAllByRole("menuitem").map((o) => o.textContent);
    expect(opcoes).toEqual(["Atacado", "Private Label", "Consumo", "Exportação"]);
    expect(screen.getByText(/Brinde\? Use Private Label/)).toBeTruthy();
  });

  it("escolher envia a troca, mostra o novo segmento e avisa do card movido", async () => {
    respostas["/segmento"] = {
      corpo: {
        ...BASE, segmento: "private_label", segmento_fonte: "manual", segmento_por: "joao@x", mudou: true,
        cards: [{ deal_id: "d1", acao: "mover", destino: "João - Private Label", etapa: "respondeu", motivo: "segmento", feito: true }],
      },
    };
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Segmento do lead" });
    fireEvent.click(botao);
    fireEvent.click(screen.getByRole("menuitem", { name: "Private Label" }));
    await waitFor(() => expect(botao.textContent).toContain("Private Label"));
    expect(posts()[0].url).toBe("/api/leads/lead-1/segmento");
    expect(corpo(posts()[0])).toEqual({ segmento: "private_label" });
    expect(screen.getByRole("status").textContent).toContain("João - Private Label");
    expect(screen.queryByRole("menuitem")).toBeNull();
  });

  it("erro do servidor aparece e o segmento não muda", async () => {
    respostas["/segmento"] = { status: 400, corpo: { detail: "Segmento inválido" } };
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Segmento do lead" });
    fireEvent.click(botao);
    fireEvent.click(screen.getByRole("menuitem", { name: "Consumo" }));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Segmento inválido"));
    expect(botao.textContent).toContain("Atacado");
  });

  it("segmento manual mostra quem definiu", async () => {
    respostas["/classificacao"] = { corpo: { ...BASE, segmento_fonte: "manual", segmento_por: "joao@x" } };
    render(<LeadClassificacao leadId="lead-1" />);
    const botao = await screen.findByRole("button", { name: "Segmento do lead" });
    expect(botao.getAttribute("title")).toContain("joao@x");
  });
});

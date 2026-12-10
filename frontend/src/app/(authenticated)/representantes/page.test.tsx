/**
 * @vitest-environment jsdom
 *
 * /representantes: lista os cadastros do formulário do site e abre o WhatsApp Web direto no
 * número, em nova aba (nunca pela integração de WhatsApp do CRM).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const papel = vi.hoisted(() => ({ role: "admin", loading: false }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("@/hooks/use-current-role", () => ({ useCurrentRole: () => papel }));

import RepresentantesPage from "./page";

const LINHAS = [
  {
    id: "b",
    nome: "Maria Souza",
    whatsapp: "34999999999",
    email: "maria@emporio.com.br",
    atende_cafeterias: true,
    atende_emporios: false,
    atende_supermercados: true,
    atende_outros: true,
    outros_pontos: "padarias",
    marcas_que_vende: "2 a 5",
    vende_por_mes: "R$ 10 a 20 mil",
    origem: "site-representante",
    criado_em: "2026-12-08T15:00:00Z",
  },
  {
    id: "a",
    nome: "José Lima",
    whatsapp: "3433334444",
    email: null,
    atende_cafeterias: false,
    atende_emporios: false,
    atende_supermercados: false,
    atende_outros: false,
    outros_pontos: null,
    marcas_que_vende: null,
    vende_por_mes: null,
    origem: "site",
    criado_em: "2026-12-07T15:00:00Z",
  },
];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("RepresentantesPage", () => {
  it("admin vê todos os cadastros com as informações e o botão do WhatsApp Web", async () => {
    papel.role = "admin";
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => LINHAS }));
    vi.stubGlobal("fetch", fetchMock);
    render(<RepresentantesPage />);

    expect(await screen.findByText("Maria Souza")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith("/api/admin/representantes", expect.anything());
    expect(screen.getByText("José Lima")).toBeTruthy();
    expect(screen.getByText("(34) 99999-9999")).toBeTruthy();
    expect(screen.getByText("maria@emporio.com.br")).toBeTruthy();
    expect(screen.getByText("Cafeterias, Supermercados, Outros: padarias")).toBeTruthy();
    expect(screen.getByText("2 a 5")).toBeTruthy();
    expect(screen.getByText("R$ 10 a 20 mil")).toBeTruthy();
    expect(screen.getByText("site-representante")).toBeTruthy();

    // Mais novos primeiro: a ordem da API é mantida.
    const nomes = screen.getAllByTestId("representante-nome").map((n) => n.textContent);
    expect(nomes).toEqual(["Maria Souza", "José Lima"]);

    const botoes = screen.getAllByRole("link", { name: /WhatsApp Web/ });
    expect(botoes).toHaveLength(2);
    expect(botoes[0].getAttribute("href")).toBe("https://web.whatsapp.com/send?phone=5534999999999");
    expect(botoes[0].getAttribute("target")).toBe("_blank");
    expect(botoes[0].getAttribute("rel")).toContain("noopener");
    expect(botoes[1].getAttribute("href")).toBe("https://web.whatsapp.com/send?phone=553433334444");
  });

  it("lista vazia avisa", async () => {
    papel.role = "admin";
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, json: async () => [] })));
    render(<RepresentantesPage />);
    expect(await screen.findByText(/Nenhum cadastro ainda/)).toBeTruthy();
  });

  it("vendedor não vê nada e a API nem é chamada", async () => {
    papel.role = "vendedor";
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<RepresentantesPage />);
    expect(screen.getByText(/Acesso restrito a administradores/)).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

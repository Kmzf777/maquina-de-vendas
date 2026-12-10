/**
 * @vitest-environment jsdom
 *
 * S13 (H11, 07/12/2026): produto sem nome não entra na lista da venda. No espelho do Bling
 * há 3 produtos ativos com nome vazio (conta padrão); a lista vem por ordem de nome, então
 * eles apareciam no topo como "sem SKU · R$ 2,90 · saldo 0".
 * Popover trocado pelo dublê, como em `bling-order-form.kits.test.tsx`.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

vi.mock("@/components/ui/popover", async () => {
  const { dublePopover } = await import("./popover-duble.test-utils");
  return dublePopover();
});

import { BlingOrderForm } from "./bling-order-form";
import { comNome } from "./produtos-com-nome";

const META = { leadId: "lead-1", dealId: null, soldAt: "2026-10-06", soldBy: null, notes: "" };
const produto = (id: number, nome: string | null, preco = 10) => ({
  id, nome, codigo: null, preco, unidade: "UN", saldo_virtual: 0, imagem_url: null,
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("comNome", () => {
  it("tira nome vazio, só espaços ou nulo; mantém a ordem do resto", () => {
    const lista = [produto(1, ""), produto(2, "Café A"), produto(3, "   "), produto(4, null), produto(5, "Café B")];
    expect(comNome(lista).map((p) => p.id)).toEqual([2, 5]);
  });
});

describe("BlingOrderForm — produto sem nome fica fora da lista", () => {
  it("a lista mostra só os produtos com nome", async () => {
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const data = url.startsWith("/api/bling/products") && !url.includes("q=")
        ? [produto(901, "", 2.9), produto(902, "  ", 21.25), produto(1, "Café Clássico Moído 250g", 28.7)]
        : [];
      return { ok: true, json: async () => ({ data }) } as Response;
    }) as unknown as typeof fetch;

    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    await screen.findByText("Café Clássico Moído 250g");
    expect(screen.queryByText(/R\$ 2,90/)).toBeNull();
    expect(screen.queryByText(/R\$ 21,25/)).toBeNull();
  });
});

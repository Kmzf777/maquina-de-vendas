/**
 * @vitest-environment jsdom
 *
 * O `Popover` do Radix é trocado por um dublê que só mostra/esconde o
 * conteúdo: abrir o Popover de verdade no jsdom prende o worker num laço do
 * posicionamento (floating-ui sem layout) — mesmo motivo de
 * `bling-order-form.test.tsx` não abrir o Select. O que se testa aqui é a
 * lista de produtos, não o posicionamento.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";

vi.mock("@/components/ui/popover", async () => {
  const { dublePopover } = await import("./popover-duble.test-utils");
  return dublePopover();
});

import { BlingOrderForm } from "./bling-order-form";

const META = { leadId: "lead-1", dealId: null, soldAt: "2026-10-06", soldBy: null, notes: "" };
const produto = (id: number, nome: string, preco = 10) => ({
  id, nome, codigo: null, preco, unidade: "UN", saldo_virtual: null, imagem_url: null,
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const KIT_1 = 16637692216; // um dos quatro ids de kit degustação (decisão KIT)
const KIT_ANTIGO = 16536419853; // "Kit Degustação" antigo: fora da lista, por decisão do Rafael

function mockCatalogo() {
  const urls: string[] = [];
  global.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    urls.push(url);
    let data: unknown[] = [];
    if (url.includes("q=kit%20degust"))
      data = [produto(KIT_ANTIGO, "Kit Degustação", 60), produto(KIT_1, "KIT DEGUSTAÇÃO 1°", 80)];
    else if (url.startsWith("/api/bling/products"))
      data = [produto(1, "Café Clássico Moído 250g", 28.7), produto(KIT_ANTIGO, "Kit Degustação", 60)];
    return { ok: true, json: async () => ({ data }) } as Response;
  }) as unknown as typeof fetch;
  return urls;
}

const opcoes = () =>
  screen
    .getAllByRole("button")
    .filter((b) => /KIT|Kit|Café/.test(b.textContent ?? ""))
    .filter((b) => !/Selecione/.test(b.textContent ?? ""));

describe("BlingOrderForm — kits degustação em destaque e no topo (P4.5; E5 de 05/12/2026)", () => {
  it("o kit dos quatro ids é o PRIMEIRO produto da lista, antes de tudo", async () => {
    const urls = mockCatalogo();
    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    expect(await screen.findByText("Kits degustação")).toBeTruthy();
    await screen.findByText("Café Clássico Moído 250g");
    const nomes = opcoes().map((b) => b.textContent ?? "");
    expect(nomes[0]).toContain("KIT DEGUSTAÇÃO 1°");
    expect(urls.some((u) => u.includes("q=kit%20degust"))).toBe(true);
  });

  it("o kit tem marca visual de destaque; os outros produtos não", async () => {
    mockCatalogo();
    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    const kit = (await screen.findByText("KIT DEGUSTAÇÃO 1°")).closest("button")!;
    expect(kit.getAttribute("data-kit")).toBe("true");
    expect(within(kit).getByText("Kit degustação")).toBeTruthy();
    const cafe = (await screen.findByText("Café Clássico Moído 250g")).closest("button")!;
    expect(cafe.getAttribute("data-kit")).toBeNull();
    expect(within(cafe).queryByText("Kit degustação")).toBeNull();
  });

  it("kit antigo, que só tem o nome, não sobe nem ganha destaque", async () => {
    mockCatalogo();
    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    await screen.findByText("Café Clássico Moído 250g");
    const antigos = opcoes().filter((b) => (b.textContent ?? "").startsWith("Kit Degustação"));
    expect(antigos).toHaveLength(1);
    expect(antigos[0].getAttribute("data-kit")).toBeNull();
    const nomes = opcoes().map((b) => b.textContent ?? "");
    expect(nomes.findIndex((t) => t.includes("KIT DEGUSTAÇÃO 1°"))).toBeLessThan(
      nomes.findIndex((t) => t.startsWith("Kit Degustação")),
    );
  });

  it("escolher um kit que só veio pela busca de kits preenche a linha", async () => {
    mockCatalogo();
    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    const kit = await screen.findByText("KIT DEGUSTAÇÃO 1°");
    fireEvent.click(kit.closest("button")!);
    const linha = screen.getByRole("button", { name: /KIT DEGUSTAÇÃO 1°/ });
    expect(within(linha).getByText("KIT DEGUSTAÇÃO 1°")).toBeTruthy();
  });
});

/**
 * Cartão 7615bf70: na lista de busca o nome aparecia cortado com "…" e a lista
 * tinha a largura da coluna. Agora o nome quebra linha e a lista é mais larga.
 */
describe("BlingOrderForm — nome do produto inteiro na lista de busca", () => {
  const NOME_LONGO =
    "Café Canastra Especial Torra Média Moído 500g Caixa com 12 Unidades";

  it("na lista de busca o nome quebra linha e a lista é mais larga que a coluna", async () => {
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const data = url.startsWith("/api/bling/products")
        ? [{ id: 77, codigo: "CC-500-12", nome: NOME_LONGO, preco: 10, unidade: "CX", saldo_virtual: 5, imagem_url: null }]
        : [];
      return { ok: true, json: async () => ({ data }) } as Response;
    }) as unknown as typeof fetch;
    render(<BlingOrderForm meta={META} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Selecione o produto/ }));
    const opcao = await screen.findByText(NOME_LONGO);
    expect(opcao.className).not.toMatch(/\btruncate\b/);
    expect(opcao.className).toMatch(/\bbreak-words\b/);
    expect(screen.getByTestId("popover").className).toMatch(/\bmin-w-\[420px\]/);
  });
});

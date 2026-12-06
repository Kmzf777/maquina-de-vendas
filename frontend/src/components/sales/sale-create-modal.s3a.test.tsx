/**
 * @vitest-environment jsdom
 *
 * S3a (05/12/2026): venda manual (sem pedido no Bling). Decisões K4 e K5 do Rafael: o produto é
 * escolhido no catálogo, o tipo (kit ou pedido) sai do produto e o vendedor pode corrigir.
 */
/* eslint-disable @typescript-eslint/no-explicit-any, @typescript-eslint/no-unused-vars -- dublês de teste */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const h = vi.hoisted(() => ({
  maybeSingle: vi.fn(),
  status: { enabled: false, accounts: [], loading: false, error: null as string | null },
}));

vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    from: () => ({ select: () => ({ eq: () => ({ maybeSingle: h.maybeSingle }) }) }),
  }),
}));
vi.mock("@/hooks/use-bling-status", () => ({ useBlingStatus: () => h.status }));

import { SaleCreateModal } from "./sale-create-modal";

const KIT = { id: 16637692216, codigo: "K1", nome: "KIT DEGUSTAÇÃO 1°", preco: 59.9, unidade: "UN", saldo_virtual: 10 };
const CAFE = { id: 111, codigo: "C250", nome: "Café Clássico 250g", preco: 25, unidade: "UN", saldo_virtual: 10 };

type Chamada = { url: string; method: string; body: any };
let chamadas: Chamada[] = [];

function mockFetch() {
  chamadas = [];
  global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    chamadas.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
    const json = (status: number, corpo: unknown) =>
      ({ ok: status < 300, status, headers: new Headers({ "content-type": "application/json" }), json: async () => corpo }) as Response;
    if (url.startsWith("/api/bling/products")) return json(200, { data: [CAFE, KIT] });
    if (url === "/api/sales" && method === "POST") return json(201, {});
    if (url.startsWith("/api/sales/") && method === "PATCH") return json(200, {});
    return json(200, []);
  }) as unknown as typeof fetch;
}

function abrir(extra: Partial<React.ComponentProps<typeof SaleCreateModal>> = {}) {
  return render(
    <SaleCreateModal
      leadId="lead-1"
      lockedDealId="deal-1"
      lockedDealTitle="Empório X"
      currentUserEmail="joao@cafecanastra.com"
      onClose={vi.fn()}
      onSaved={vi.fn()}
      {...extra}
    />,
  );
}

// O painel lateral abre por portal: o formulário fica no documento, fora do contêiner do teste.
const enviar = (_container: HTMLElement) => fireEvent.submit(document.querySelector("form")!);
const vendaEnviada = () => chamadas.find((c) => c.url === "/api/sales" && c.method === "POST");

beforeEach(() => {
  h.maybeSingle.mockReset();
  h.maybeSingle.mockResolvedValue({
    data: { id: "lead-1", name: "Iago", phone: "5531999998888", ja_era_cliente: true, ja_era_cliente_fonte: "auto" },
    error: null,
  });
  mockFetch();
});
afterEach(() => cleanup());

describe("venda manual — produto do catálogo (K4)", () => {
  it("não existe mais o campo de texto livre do produto", async () => {
    abrir();
    await screen.findByPlaceholderText("Buscar produto no catálogo");
    expect(screen.queryByPlaceholderText("Ex: Café especial 5kg")).toBeNull();
  });

  it("os kits aparecem primeiro e marcados", async () => {
    abrir();
    const opcoes = await screen.findAllByRole("option");
    expect(opcoes[0].textContent).toContain("KIT DEGUSTAÇÃO 1°");
    expect(opcoes[0].textContent).toContain("Kit degustação");
  });

  it("sem escolher o produto a venda não é enviada", async () => {
    const { container } = abrir();
    await screen.findAllByRole("option");
    fireEvent.change(screen.getByPlaceholderText("0,00"), { target: { value: "100" } });
    enviar(container);
    expect(await screen.findByText("Escolha o produto no catálogo")).toBeTruthy();
    expect(vendaEnviada()).toBeUndefined();
  });

  it("escolher o kit marca o tipo e envia o id do produto", async () => {
    const { container } = abrir();
    fireEvent.click(await screen.findByRole("option", { name: /KIT DEGUSTAÇÃO 1°/ }));
    expect(screen.getByRole("radio", { name: "Kit degustação" })).toHaveProperty("checked", true);
    // o preço do catálogo entra como sugestão de valor
    expect((screen.getByPlaceholderText("0,00") as HTMLInputElement).value).toBe("59.9");
    enviar(container);
    await waitFor(() => expect(vendaEnviada()).toBeTruthy());
    expect(vendaEnviada()!.body).toMatchObject({
      product: "KIT DEGUSTAÇÃO 1°", bling_product_id: 16637692216, tipo: "kit", value: 59.9,
    });
  });

  it("produto comum é pedido, e o vendedor pode corrigir para kit", async () => {
    const { container } = abrir();
    fireEvent.click(await screen.findByRole("option", { name: /Café Clássico 250g/ }));
    expect(screen.getByRole("radio", { name: "Pedido" })).toHaveProperty("checked", true);
    fireEvent.click(screen.getByRole("radio", { name: "Kit degustação" }));
    enviar(container);
    await waitFor(() => expect(vendaEnviada()).toBeTruthy());
    expect(vendaEnviada()!.body).toMatchObject({ bling_product_id: 111, tipo: "kit" });
  });

  it("venda de kit avisa que o card não fecha como Ganho", async () => {
    abrir();
    fireEvent.click(await screen.findByRole("option", { name: /KIT DEGUSTAÇÃO 1°/ }));
    expect(screen.getByText(/não fecha o card como Ganho/)).toBeTruthy();
  });
});

describe("edição de venda manual — corrigir o tipo (K5)", () => {
  const antiga = {
    id: "S9", lead_id: "lead-1", sold_at: "2026-09-10T12:00:00Z", value: 59.9,
    product: "kit degustação", sold_by: null, deal_id: "deal-1", conversation_id: null,
    notes: null, created_at: "2026-09-10T12:00:00Z", origin: "manual", tipo: null,
  };

  it("venda sem tipo abre como não classificada e grava a escolha", async () => {
    const { container } = abrir({ editingSale: antiga as any });
    expect(screen.getByRole("radio", { name: "Kit degustação" })).toHaveProperty("checked", false);
    expect(screen.getByRole("radio", { name: "Pedido" })).toHaveProperty("checked", false);
    fireEvent.click(screen.getByRole("radio", { name: "Kit degustação" }));
    enviar(container);
    await waitFor(() => expect(chamadas.some((c) => c.method === "PATCH")).toBe(true));
    const patch = chamadas.find((c) => c.method === "PATCH")!;
    expect(patch.url).toBe("/api/sales/S9");
    expect(patch.body.tipo).toBe("kit");
  });

  it("sem mexer no tipo, a edição não envia tipo", async () => {
    const { container } = abrir({ editingSale: { ...antiga, tipo: "pedido" } as any });
    enviar(container);
    await waitFor(() => expect(chamadas.some((c) => c.method === "PATCH")).toBe(true));
    expect(chamadas.find((c) => c.method === "PATCH")!.body).not.toHaveProperty("tipo");
  });
});

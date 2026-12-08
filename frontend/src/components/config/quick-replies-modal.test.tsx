/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QuickRepliesModal } from "@/components/config/quick-replies-modal";

/**
 * Gerenciador de respostas rápidas (N16, J5, H2). O João dizia que não conseguia editar:
 * o lápis e a lixeira existiam, escondidos atrás do "Criar". Agora a lista abre primeiro,
 * com "Editar" e "Apagar" escritos, e o erro aparece na tela.
 */

const LONGO = "Olá! Pedido mínimo: R$500,00 no primeiro pedido (pode misturar os produtos).\nFrete a partir de R$55.";
let lista: Array<Record<string, unknown>>;
let chamadas: Array<{ url: string; metodo: string; corpo?: unknown }>;
let falhar: null | { status: number; erro: string };

beforeEach(() => {
  lista = [
    { id: "q1", title: "Atacado", shortcut: null, content: LONGO },
    { id: "q2", title: "PIXCafeRural", shortcut: "pix", content: "Chave PIX: ..." },
  ];
  chamadas = [];
  falhar = null;
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? "GET";
    chamadas.push({ url, metodo, corpo: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (metodo === "GET") return new Response(JSON.stringify(lista), { status: 200 });
    if (falhar) return new Response(JSON.stringify({ error: falhar.erro }), { status: falhar.status });
    if (metodo === "DELETE") lista = lista.filter((q) => !url.endsWith(String(q.id)));
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const abrir = async () => {
  render(<QuickRepliesModal open onClose={() => {}} />);
  await screen.findByText("Atacado");
};
const cartao = (titulo: string) => screen.getByText(titulo).closest("li") as HTMLElement;

describe("QuickRepliesModal", () => {
  it("abre na lista, com o texto inteiro e botões escritos 'Editar' e 'Apagar' em cada resposta", async () => {
    await abrir();
    const c = within(cartao("Atacado"));
    expect(c.getByText(/Frete a partir de R\$55/)).toBeTruthy();
    expect(c.getByRole("button", { name: "Editar Atacado" }).textContent).toContain("Editar");
    expect(c.getByRole("button", { name: "Apagar Atacado" }).textContent).toContain("Apagar");
    expect(screen.queryByPlaceholderText("Título")).toBeNull();
  });

  it("Editar: abre o formulário preenchido e salva com PUT", async () => {
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Editar Atacado" }));
    const titulo = screen.getByPlaceholderText("Título") as HTMLInputElement;
    expect(titulo.value).toBe("Atacado");
    fireEvent.change(screen.getByPlaceholderText(/Mensagem/), { target: { value: "texto novo" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(chamadas.some((c) => c.metodo === "PUT")).toBe(true));
    expect(chamadas.find((c) => c.metodo === "PUT")).toEqual({
      url: "/api/quick-replies/q1", metodo: "PUT", corpo: { shortcut: null, title: "Atacado", content: "texto novo" },
    });
  });

  it("Apagar: pede confirmação com o nome da resposta e só então apaga", async () => {
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Apagar PIXCafeRural" }));
    const pergunta = screen.getByRole("alertdialog");
    expect(pergunta.textContent).toContain("PIXCafeRural");
    expect(chamadas.some((c) => c.metodo === "DELETE")).toBe(false);
    fireEvent.click(within(pergunta).getByRole("button", { name: "Apagar" }));
    await waitFor(() => expect(screen.queryByText("PIXCafeRural")).toBeNull());
    expect(chamadas.find((c) => c.metodo === "DELETE")?.url).toBe("/api/quick-replies/q2");
  });

  it("Apagar e desistir: nada é apagado", async () => {
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Apagar PIXCafeRural" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Não apagar" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(chamadas.some((c) => c.metodo === "DELETE")).toBe(false);
  });

  it("erro ao salvar aparece na tela (antes falhava calado)", async () => {
    falhar = { status: 403, erro: "Permissão insuficiente" };
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Editar Atacado" }));
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/Permissão insuficiente/);
  });

  it("erro ao apagar aparece na tela e a resposta continua na lista", async () => {
    falhar = { status: 500, erro: "falhou" };
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Apagar Atacado" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Apagar" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("Atacado")).toBeTruthy();
  });

  it("'+ Nova resposta' continua criando com POST", async () => {
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "+ Nova resposta" }));
    fireEvent.change(screen.getByPlaceholderText("Título"), { target: { value: "Frete" } });
    fireEvent.change(screen.getByPlaceholderText(/Mensagem/), { target: { value: "R$ 55" } });
    fireEvent.click(screen.getByRole("button", { name: "Criar" }));
    await waitFor(() => expect(chamadas.some((c) => c.metodo === "POST")).toBe(true));
  });
});

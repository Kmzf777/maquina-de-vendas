/**
 * @vitest-environment jsdom
 *
 * O aviso "João, leia" montado no shell: cobre o CRM enquanto houver pergunta (H31, tudo de
 * uma vez), mas nunca impede de atender: fica numa camada ABAIXO do pop-up de lead novo e
 * do aviso de mensagem (z-50), e "Preciso atender um cliente" libera o CRM por 15 minutos.
 */
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const nav = vi.hoisted(() => ({ pathname: "/dashboard", push: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: nav.push, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

import { AvisoJoao } from "./aviso-joao";
import { CHAVE_LICENCA } from "@/hooks/use-aviso-joao";
import { ATRASOS } from "@/lib/consulta-espalhada";

// A espera da 1ª consulta (fatia 3 da S18) tem teste próprio; aqui o aviso consulta na hora.
const ATRASO_ORIGINAL = ATRASOS.avisoJoao;

type Resp = { status?: number; corpo: unknown };
let respostas: Record<string, Resp[]>;
let chamadas: { url: string; metodo: string; corpo: unknown }[];

function fila(total: number, nomes: string[] = ["José", "Ana"]) {
  return {
    corpo: {
      total,
      itens: nomes.slice(0, total).map((n, i) => ({
        id: `p${i + 1}`, tipo: "segmento", lead_id: `lead-${i + 1}`, alvo_id: `lead-${i + 1}`, outro_lead_id: null,
        contexto: { primeiro_nome: n, linhas: ["4 pedidos"] },
      })),
    },
  };
}

beforeEach(() => {
  ATRASOS.avisoJoao = 0;
  localStorage.clear();
  chamadas = [];
  respostas = { "GET /api/me/pendencias": [fila(2)] };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? "GET";
    chamadas.push({ url, metodo, corpo: init?.body ? JSON.parse(String(init.body)) : null });
    const fila = respostas[`${metodo} ${url}`] ?? [];
    const r = fila.length > 1 ? fila.shift()! : fila[0] ?? { corpo: { ok: true } };
    return new Response(JSON.stringify(r.corpo), { status: r.status ?? 200 });
  }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  nav.pathname = "/dashboard";
  nav.push.mockReset();
});

describe("AvisoJoao", () => {
  it("com pergunta aberta, cobre a tela inteira numa camada abaixo do pop-up de lead novo", async () => {
    render(<AvisoJoao />);
    const tela = await screen.findByRole("dialog", { name: /joão, leia/i });
    expect(tela.className).toMatch(/\bfixed\b/);
    expect(tela.className).toMatch(/\binset-0\b/);
    expect(tela.className).toMatch(/\bz-40\b/); // pop-up de repasse e aviso de mensagem: z-50
    expect(screen.getByTestId("nome-cliente").textContent).toBe("José");
  });

  it("sem pergunta, não existe", async () => {
    respostas["GET /api/me/pendencias"] = [fila(0)];
    const { container } = render(<AvisoJoao />);
    await waitFor(() => expect(chamadas.length).toBeGreaterThan(0));
    expect(container.innerHTML).toBe("");
  });

  it("um toque grava, passa para a próxima e oferece desfazer", async () => {
    respostas["GET /api/me/pendencias"] = [fila(2), fila(1, ["Ana"])];
    render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: "Atacado" }));
    await waitFor(() => expect(chamadas.some((c) => c.metodo === "POST" && c.url === "/api/me/pendencias/p1")).toBe(true));
    expect(chamadas.find((c) => c.url === "/api/me/pendencias/p1")?.corpo).toEqual({ resposta: "atacado" });
    await waitFor(() => expect(screen.getByTestId("nome-cliente").textContent).toBe("Ana"));
    const aviso = screen.getByRole("status");
    expect(aviso.textContent).toMatch(/José → Atacado/);
    fireEvent.click(screen.getByRole("button", { name: /desfazer/i }));
    await waitFor(() => expect(chamadas.some((c) => c.url === "/api/me/pendencias/p1/desfazer")).toBe(true));
  });

  it("'Preciso atender um cliente' libera o CRM e guarda a licença (vale nas outras abas)", async () => {
    render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: /preciso atender um cliente/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(Date.parse(localStorage.getItem(CHAVE_LICENCA) ?? "")).toBeGreaterThan(Date.now());
    expect(document.title).toMatch(/João, leia/);
  });

  it("'Abrir a conversa' libera o CRM e vai para a conversa daquele cliente", async () => {
    render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: /abrir a conversa/i }));
    expect(nav.push).toHaveBeenCalledWith("/conversas?lead_id=lead-1");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("'Atender agora' do pop-up (vai para /conversas?lead_id=) também libera o CRM", async () => {
    const { rerender } = render(<AvisoJoao />);
    await screen.findByRole("dialog");
    window.history.pushState({}, "", "/conversas?lead_id=lead-9");
    nav.pathname = "/conversas";
    rerender(<AvisoJoao />);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    window.history.pushState({}, "", "/");
  });

  it("já em /conversas, o aviso de mensagem nova de outro cliente (só o lead_id muda) também libera", async () => {
    window.history.pushState({}, "", "/conversas");
    nav.pathname = "/conversas";
    const { rerender } = render(<AvisoJoao />);
    await screen.findByRole("dialog");
    window.history.pushState({}, "", "/conversas?lead_id=lead-7");
    rerender(<AvisoJoao />);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    window.history.pushState({}, "", "/");
  });

  // H70 (pedido do João): depois de "Abrir a conversa", voltar reabre as perguntas na mesma.
  async function abrirEChegarNaConversa() {
    const r = render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: /abrir a conversa/i }));
    expect(nav.push).toHaveBeenCalledWith("/conversas?lead_id=lead-1");
    window.history.pushState({}, "", "/conversas?lead_id=lead-1");
    nav.pathname = "/conversas";
    r.rerender(<AvisoJoao />);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    return r;
  }

  it("H70: depois de 'Abrir a conversa', o voltar do navegador reabre a mesma pergunta", async () => {
    const { rerender } = await abrirEChegarNaConversa();
    window.history.pushState({}, "", "/dashboard");
    nav.pathname = "/dashboard";
    rerender(<AvisoJoao />);
    await screen.findByRole("dialog", { name: /joão, leia/i });
    expect(screen.getByTestId("nome-cliente").textContent).toBe("José");
    window.history.pushState({}, "", "/");
  });

  it("H70: voltar para /conversas sem cliente aberto também reabre as perguntas", async () => {
    const { rerender } = await abrirEChegarNaConversa();
    window.history.pushState({}, "", "/conversas");
    rerender(<AvisoJoao />);
    await screen.findByRole("dialog", { name: /joão, leia/i });
    window.history.pushState({}, "", "/");
  });

  it("H70: na conversa aberta pelo aviso, o botão 'Voltar às perguntas' reabre a mesma pergunta", async () => {
    await abrirEChegarNaConversa();
    fireEvent.click(screen.getByRole("button", { name: /voltar às perguntas/i }));
    await screen.findByRole("dialog", { name: /joão, leia/i });
    expect(screen.getByTestId("nome-cliente").textContent).toBe("José");
    expect(localStorage.getItem(CHAVE_LICENCA)).toBeNull();
    window.history.pushState({}, "", "/");
  });

  it("H70: 'Preciso atender um cliente' continua livre ao trocar de página (sem botão de voltar)", async () => {
    const { rerender } = render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: /preciso atender um cliente/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    nav.pathname = "/leads";
    rerender(<AvisoJoao />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: /voltar às perguntas/i })).toBeNull();
  });

  it("H70: lead novo atendido pelo pop-up continua livre ao sair da conversa", async () => {
    const { rerender } = render(<AvisoJoao />);
    await screen.findByRole("dialog");
    window.history.pushState({}, "", "/conversas?lead_id=lead-9");
    nav.pathname = "/conversas";
    rerender(<AvisoJoao />);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    window.history.pushState({}, "", "/dashboard");
    nav.pathname = "/dashboard";
    rerender(<AvisoJoao />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.queryByRole("dialog")).toBeNull();
    window.history.pushState({}, "", "/");
  });

  it("licença vencida: a tela volta", async () => {
    localStorage.setItem(CHAVE_LICENCA, new Date(Date.now() - 1000).toISOString());
    render(<AvisoJoao />);
    expect(await screen.findByRole("dialog")).toBeTruthy();
  });

  it("erro ao gravar: a pergunta fica e o erro aparece", async () => {
    respostas["POST /api/me/pendencias/p1"] = [{ status: 502, corpo: { error: "Não deu para gravar agora. Tente de novo." } }];
    render(<AvisoJoao />);
    fireEvent.click(await screen.findByRole("button", { name: "Atacado" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByTestId("nome-cliente").textContent).toBe("José");
  });

  it("falha ao ler a fila não trava o CRM", async () => {
    respostas["GET /api/me/pendencias"] = [{ status: 500, corpo: { error: "x" } }];
    const { container } = render(<AvisoJoao />);
    await act(async () => { await Promise.resolve(); });
    expect(container.innerHTML).toBe("");
  });
});

afterAll(() => {
  ATRASOS.avisoJoao = ATRASO_ORIGINAL;
});

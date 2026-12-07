/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const push = vi.hoisted(() => vi.fn());
const estado = vi.hoisted(() => ({ atual: null as unknown }));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
vi.mock("@/hooks/use-repasses-pendentes", () => ({ useRepassesPendentes: () => estado.atual }));

import { RepassePopup } from "./repasse-popup";

function repasse(id: string, extra: Record<string, unknown> = {}) {
  return {
    id, lead_id: `lead-${id}`, primeiro_nome: "Marcos", segmento: "atacado",
    motivo_codigo: "pediu_vendedor", motivo: null, qualificado_regra: null, pediu_humano: null,
    resumo: "Negócio: Cafeteria · Volume: 500.", occurred_at: new Date(Date.now() - 20_000).toISOString(),
    vendedor_id: "joao", vendedor: "João Brás", meu: true, ...extra,
  };
}

function hook(parcial: Record<string, unknown> = {}) {
  estado.atual = {
    popups: [], esperando: [], fora: 0, mostrarResumo: false, recebeRepasse: true, agoraMs: Date.now(),
    permissao: "granted", adiar: vi.fn(), reconhecerResumo: vi.fn(), pedirPermissao: vi.fn(),
    ...parcial,
  };
  return estado.atual as Record<string, ReturnType<typeof vi.fn>>;
}

beforeEach(() => hook());
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("RepassePopup", () => {
  it("sem nada pendente não desenha nada", () => {
    const { container } = render(<RepassePopup />);
    expect(container.textContent).toBe("");
  });

  it("mostra primeiro nome, segmento, motivo e o resumo do que o lead respondeu", () => {
    hook({ popups: [repasse("a")] });
    render(<RepassePopup />);
    expect(screen.getByText("Lead novo para você")).toBeTruthy();
    expect(screen.getByText("Marcos")).toBeTruthy();
    expect(screen.getByText(/Atacado/)).toBeTruthy();
    expect(screen.getByText(/pediu vendedor/)).toBeTruthy();
    expect(screen.getByText("Negócio: Cafeteria · Volume: 500.")).toBeTruthy();
  });

  it("sem resumo diz para abordar direto", () => {
    hook({ popups: [repasse("a", { resumo: null })] });
    render(<RepassePopup />);
    expect(screen.getByText("Sem qualificação, abordar direto.")).toBeTruthy();
  });

  it("'Atender agora' abre a conversa do lead e tira o pop-up", () => {
    const h = hook({ popups: [repasse("a")] });
    render(<RepassePopup />);
    fireEvent.click(screen.getByRole("button", { name: "Atender agora" }));
    expect(push).toHaveBeenCalledWith("/conversas?lead_id=lead-a");
    expect(h.adiar).toHaveBeenCalledWith("a");
  });

  it("'Depois' só adia, não navega", () => {
    const h = hook({ popups: [repasse("a")] });
    render(<RepassePopup />);
    fireEvent.click(screen.getByRole("button", { name: "Depois" }));
    expect(h.adiar).toHaveBeenCalledWith("a");
    expect(push).not.toHaveBeenCalled();
  });

  it("não é janela modal e não puxa o foco de onde o vendedor está digitando", () => {
    const campo = document.createElement("textarea");
    document.body.appendChild(campo);
    campo.focus();
    hook({ popups: [repasse("a")] });
    render(<RepassePopup />);
    expect(document.activeElement).toBe(campo);
    expect(screen.queryByRole("dialog")).toBeNull();
    campo.remove();
  });

  it("admin: o título diz de quem é o lead", () => {
    hook({ popups: [repasse("a", { meu: false })], recebeRepasse: false });
    render(<RepassePopup />);
    expect(screen.getByText("Lead novo para João Brás")).toBeTruthy();
  });

  it("contador 'N esperando atendimento' abre a lista; clicar num item abre a conversa", () => {
    hook({ esperando: [repasse("x", { primeiro_nome: "Ana" }), repasse("y", { primeiro_nome: "Bruno" })] });
    render(<RepassePopup />);
    const contador = screen.getByRole("button", { name: "2 esperando atendimento" });
    expect(screen.queryByText("Ana")).toBeNull();
    fireEvent.click(contador);
    expect(screen.getByText("Ana")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Atender Bruno/ }));
    expect(push).toHaveBeenCalledWith("/conversas?lead_id=lead-y");
  });

  it("um só esperando: singular", () => {
    hook({ esperando: [repasse("x")] });
    render(<RepassePopup />);
    expect(screen.getByRole("button", { name: "1 esperando atendimento" })).toBeTruthy();
  });

  it("resumo de fora do horário: 'Ver lista' reconhece e abre a lista", () => {
    const h = hook({ esperando: [repasse("x", { primeiro_nome: "Ana" })], fora: 1, mostrarResumo: true });
    render(<RepassePopup />);
    expect(screen.getByText("1 lead chegou fora do horário")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ver lista" }));
    expect(h.reconhecerResumo).toHaveBeenCalled();
    expect(screen.getByText("Ana")).toBeTruthy();
  });

  it("resumo no plural", () => {
    hook({ esperando: [repasse("x"), repasse("y")], fora: 2, mostrarResumo: true });
    render(<RepassePopup />);
    expect(screen.getByText("2 leads chegaram fora do horário")).toBeTruthy();
  });

  it("faixa de permissão: aparece para quem recebe repasse e ainda não decidiu; pede só no clique", () => {
    const h = hook({ permissao: "default" });
    render(<RepassePopup />);
    expect(h.pedirPermissao).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Ativar avisos de lead novo" }));
    expect(h.pedirPermissao).toHaveBeenCalledTimes(1);
  });

  it("faixa de permissão não aparece para admin nem com a permissão já decidida", () => {
    hook({ permissao: "default", recebeRepasse: false });
    render(<RepassePopup />);
    expect(screen.queryByRole("button", { name: "Ativar avisos de lead novo" })).toBeNull();
    cleanup();
    hook({ permissao: "denied" });
    render(<RepassePopup />);
    expect(screen.queryByRole("button", { name: "Ativar avisos de lead novo" })).toBeNull();
  });

  // H1(a), 07/12/2026: o contador era `fixed` no alto, ao centro, e cobria o nome do lead e os
  // botões do cabeçalho da conversa. Ele passa a morar numa faixa do layout (o "lugar" que o
  // shell entrega) e não pode voltar a flutuar por cima da tela.
  describe("contador no lugar reservado (não flutua)", () => {
    function flutua(el: HTMLElement | null, ate: HTMLElement): boolean {
      for (let no = el; no && no !== ate.parentElement; no = no.parentElement) {
        if (/\b(fixed|sticky)\b/.test(no.className)) return true;
      }
      return false;
    }

    it("com lugar: o contador é desenhado dentro dele, sem `fixed`", () => {
      const lugar = document.createElement("div");
      document.body.appendChild(lugar);
      hook({ esperando: [repasse("x")] });
      render(<RepassePopup contadorEm={lugar} />);
      const contador = screen.getByRole("button", { name: "1 esperando atendimento" });
      expect(lugar.contains(contador)).toBe(true);
      expect(flutua(contador, lugar)).toBe(false);
      lugar.remove();
    });

    it("lugar ainda não montado (null): não desenha o contador em outro canto", () => {
      hook({ esperando: [repasse("x")] });
      render(<RepassePopup contadorEm={null} />);
      expect(screen.queryByRole("button", { name: "1 esperando atendimento" })).toBeNull();
    });

    it("sem ninguém esperando o lugar fica vazio (altura zero, a tela não muda)", () => {
      const lugar = document.createElement("div");
      document.body.appendChild(lugar);
      hook({ popups: [repasse("a")] });
      render(<RepassePopup contadorEm={lugar} />);
      expect(lugar.childElementCount).toBe(0);
      lugar.remove();
    });

    it("a lista aberta fica presa ao contador (abre por clique, logo abaixo dele)", () => {
      const lugar = document.createElement("div");
      document.body.appendChild(lugar);
      hook({ esperando: [repasse("x", { primeiro_nome: "Ana" })] });
      render(<RepassePopup contadorEm={lugar} />);
      fireEvent.click(screen.getByRole("button", { name: "1 esperando atendimento" }));
      const item = screen.getByRole("button", { name: /Atender Ana/ });
      expect(lugar.contains(item)).toBe(true);
      expect(flutua(item, lugar)).toBe(false);
      lugar.remove();
    });

    it("sem a propriedade (uso solto): o contador aparece no próprio lugar do componente, sem `fixed`", () => {
      hook({ esperando: [repasse("x")] });
      const { container } = render(<RepassePopup />);
      const contador = screen.getByRole("button", { name: "1 esperando atendimento" });
      expect(flutua(contador, container)).toBe(false);
    });
  });
});

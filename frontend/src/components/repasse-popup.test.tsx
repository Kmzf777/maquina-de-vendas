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
import { lerRepassesEsperando, limparRepassesEsperando } from "@/lib/repasses-store";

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
  limparRepassesEsperando();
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
    expect(screen.getByText(/pediu para falar com o vendedor/)).toBeTruthy();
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

  // H1(a), palavra do Rafael em 06/12/2026: "isso não deve ficar fixado [...] deve ficar em
  // alguma seção ou bloco de alguma página". O contador e a lista saíram daqui: moram no
  // bloco da coluna de conversas (`repasses-esperando-bloco`). Aqui ficam só os cartões do
  // momento do repasse.
  it("não desenha contador nem lista de espera em lugar nenhum", () => {
    hook({ esperando: [repasse("x", { primeiro_nome: "Ana" }), repasse("y")] });
    const { container } = render(<RepassePopup />);
    expect(container.textContent).toBe("");
    expect(screen.queryByText(/esperando atendimento/)).toBeNull();
  });

  // H32 (Rafael, 07/12/2026, "15 B"): tirar o cartão "N leads chegaram fora do horário".
  // Fica só o bloco (conversas e Dashboard). Mesmo que algo ainda mande os campos antigos,
  // o cartão não é desenhado.
  it("não desenha o cartão de fora do horário", () => {
    hook({ esperando: [repasse("x"), repasse("y")], fora: 2, mostrarResumo: true });
    const { container } = render(<RepassePopup />);
    expect(container.textContent).toBe("");
    expect(screen.queryByText(/fora do horário/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Ver lista" })).toBeNull();
  });

  it("a única coisa que flutua é o pop-up de lead novo (e a faixa de permissão)", () => {
    hook({ popups: [repasse("a")], esperando: [repasse("x")] });
    const { container } = render(<RepassePopup />);
    const fixos = container.querySelectorAll(".fixed");
    expect(fixos).toHaveLength(1);
    expect(fixos[0].textContent).toContain("Lead novo para você");
    expect(fixos[0].textContent).not.toContain("esperando atendimento");
  });
});

/**
 * @vitest-environment jsdom
 *
 * H1(a), palavra do Rafael em 06/12/2026: o contador "N esperando atendimento" não pode
 * ficar fixado na tela; "deve ficar em alguma seção ou bloco de alguma página" e precisa
 * dizer do que se trata. Este é o bloco: mora na coluna da lista de conversas.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

import { RepassesEsperandoBloco } from "./repasses-esperando-bloco";
import {
  abrirListaDeEsperando,
  lerRepassesEsperando,
  limparRepassesEsperando,
  publicarRepassesEsperando,
} from "@/lib/repasses-store";
import type { RepassePendente } from "@/lib/repasse-popup";

const AGORA = Date.parse("2026-12-07T11:00:00-03:00");

function repasse(id: string, extra: Partial<RepassePendente> = {}): RepassePendente {
  return {
    id, lead_id: `lead-${id}`, primeiro_nome: "Marcos", segmento: "atacado",
    motivo_codigo: "pediu_vendedor", motivo: null, qualificado_regra: null, pediu_humano: null,
    resumo: null, occurred_at: "2026-12-07T03:00:00-03:00", vendedor_id: "joao", vendedor: "João Brás",
    meu: true, ...extra,
  };
}

/** Algum ancestral (até a raiz do teste) tira o elemento do fluxo da página? */
function flutua(el: HTMLElement, raiz: HTMLElement): boolean {
  for (let no: HTMLElement | null = el; no && no !== raiz.parentElement; no = no.parentElement) {
    if (no.className.split(/\s+/).some((c) => c === "fixed" || c === "absolute" || c === "sticky")) return true;
  }
  return false;
}

afterEach(() => {
  cleanup();
  limparRepassesEsperando();
  vi.clearAllMocks();
});

describe("RepassesEsperandoBloco", () => {
  it("sem ninguém esperando não desenha nada", () => {
    const { container } = render(<RepassesEsperandoBloco />);
    expect(container.textContent).toBe("");
  });

  it("mostra quantos esperam e explica, numa linha, do que se trata", () => {
    publicarRepassesEsperando([repasse("a"), repasse("b")], AGORA);
    render(<RepassesEsperandoBloco />);
    expect(screen.getByRole("button", { name: /2 esperando atendimento/ })).toBeTruthy();
    expect(screen.getByText("Leads repassados ao vendedor que ainda não foram atendidos.")).toBeTruthy();
  });

  it("um só: singular", () => {
    publicarRepassesEsperando([repasse("a")], AGORA);
    render(<RepassesEsperandoBloco />);
    expect(screen.getByRole("button", { name: /1 esperando atendimento/ })).toBeTruthy();
  });

  it("começa recolhido; o clique abre a lista DENTRO do bloco, sem nada flutuando", () => {
    publicarRepassesEsperando([repasse("a", { primeiro_nome: "Ana" })], AGORA);
    const { container } = render(<RepassesEsperandoBloco />);
    expect(screen.queryByText("Ana")).toBeNull();
    const cabecalho = screen.getByRole("button", { name: /1 esperando atendimento/ });
    expect(cabecalho.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(cabecalho);
    expect(lerRepassesEsperando().aberta).toBe(true);
    const linha = screen.getByRole("button", { name: /Atender Ana/ });
    expect(flutua(linha, container)).toBe(false);
    expect(flutua(cabecalho, container)).toBe(false);
  });

  it("cada linha diz o ramo, o motivo em português claro e há quanto tempo espera", () => {
    publicarRepassesEsperando(
      [repasse("a", { primeiro_nome: "Ana", segmento: "private_label", motivo_codigo: "pediu_vendedor" })],
      AGORA,
    );
    abrirListaDeEsperando(true);
    render(<RepassesEsperandoBloco />);
    const linha = screen.getByRole("button", { name: /Atender Ana/ });
    expect(linha.textContent).toContain("Ana");
    expect(linha.textContent).toContain("Private label");
    expect(linha.textContent).toContain("pediu para falar com o vendedor");
    expect(linha.textContent).toContain("há 8 h");
  });

  it("clicar na linha abre a conversa do lead", () => {
    publicarRepassesEsperando([repasse("a", { primeiro_nome: "Ana" })], AGORA);
    abrirListaDeEsperando(true);
    render(<RepassesEsperandoBloco />);
    fireEvent.click(screen.getByRole("button", { name: /Atender Ana/ }));
    expect(push).toHaveBeenCalledWith("/conversas?lead_id=lead-a");
  });

  it("a lista aberta tem altura limitada e rola por dentro (não empurra as conversas para fora da tela)", () => {
    publicarRepassesEsperando([repasse("a")], AGORA);
    abrirListaDeEsperando(true);
    render(<RepassesEsperandoBloco />);
    const lista = screen.getByRole("list");
    expect(lista.className).toMatch(/max-h-/);
    expect(lista.className).toMatch(/overflow-y-auto/);
  });

  it("acompanha a lista quando ela muda (lead respondido some)", () => {
    publicarRepassesEsperando([repasse("a"), repasse("b")], AGORA);
    render(<RepassesEsperandoBloco />);
    expect(screen.getByRole("button", { name: /2 esperando atendimento/ })).toBeTruthy();
    act(() => publicarRepassesEsperando([repasse("b")], AGORA + 20_000));
    expect(screen.getByRole("button", { name: /1 esperando atendimento/ })).toBeTruthy();
  });

  // H10: o mesmo bloco também vai no Dashboard, sem a margem lateral da coluna de conversas.
  it("variante 'painel' não leva a margem da coluna; a padrão ('coluna') leva", () => {
    publicarRepassesEsperando([repasse("a")], AGORA);
    const { container, unmount } = render(<RepassesEsperandoBloco />);
    expect((container.querySelector("section") as HTMLElement).className.split(" ")).toContain("mx-3");
    unmount();
    const painel = render(<RepassesEsperandoBloco variante="painel" />);
    expect((painel.container.querySelector("section") as HTMLElement).className.split(" ")).not.toContain("mx-3");
  });

  // Previsto para a fila do dia (S11): um atalho no pé do bloco. Ninguém passa ainda.
  it("atalho: não aparece por padrão; aparece quando alguém passa", () => {
    publicarRepassesEsperando([repasse("a")], AGORA);
    const { unmount } = render(<RepassesEsperandoBloco />);
    expect(screen.queryByRole("link")).toBeNull();
    unmount();
    render(<RepassesEsperandoBloco atalho={{ rotulo: "Abrir a fila do dia", href: "/fila" }} />);
    const link = screen.getByRole("link", { name: "Abrir a fila do dia" });
    expect(link.getAttribute("href")).toBe("/fila");
  });
});

/**
 * @vitest-environment jsdom
 *
 * H10 (Rafael, 07/12/2026, "1 B e A"): o bloco "esperando atendimento" fica no Dashboard e
 * também na lista de conversas. `AvisosDoTopo` é a prateleira do Dashboard onde ele mora
 * (e onde outros avisos, como o de administrador, entram depois).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
const adminBloco = vi.hoisted(() => ({ mostrar: false }));
vi.mock("@/components/aviso-joao/pendencias-admin-bloco", () => ({
  PendenciasAdminBloco: () => (adminBloco.mostrar ? <section data-testid="pendencias-admin">João, leia</section> : null),
}));

import { AvisosDoTopo } from "./avisos-do-topo";
import { limparRepassesEsperando, publicarRepassesEsperando } from "@/lib/repasses-store";
import type { RepassePendente } from "@/lib/repasse-popup";

const AGORA = Date.parse("2026-12-07T11:00:00-03:00");
const repasse = (id: string, nome: string) =>
  ({
    id, lead_id: `lead-${id}`, primeiro_nome: nome, segmento: "atacado", motivo_codigo: "pediu_vendedor",
    qualificado_regra: null, occurred_at: "2026-12-07T09:00:00-03:00", meu: true,
  }) as RepassePendente;

afterEach(() => {
  cleanup();
  adminBloco.mostrar = false;
  limparRepassesEsperando();
  vi.clearAllMocks();
});

describe("AvisosDoTopo (Dashboard)", () => {
  it("sem aviso nenhum não ocupa espaço: nada de texto nem de margem sobrando", () => {
    const { container } = render(<AvisosDoTopo />);
    expect(container.textContent).toBe("");
    const prateleira = container.firstElementChild as HTMLElement | null;
    // Vazia, a prateleira some (classe `empty:hidden`) em vez de deixar um vão no topo.
    expect(prateleira === null || prateleira.className.includes("empty:hidden")).toBe(true);
    expect(prateleira?.childElementCount ?? 0).toBe(0);
  });

  it("mostra o mesmo bloco de /conversas, com a mesma linha de explicação", () => {
    publicarRepassesEsperando([repasse("a", "Ana"), repasse("b", "Bruno")], AGORA);
    render(<AvisosDoTopo />);
    expect(screen.getByRole("button", { name: /2 esperando atendimento/ })).toBeTruthy();
    expect(screen.getByText("Leads repassados ao vendedor que ainda não foram atendidos.")).toBeTruthy();
  });

  it("abre a lista dentro do bloco e o clique no lead leva à conversa", () => {
    publicarRepassesEsperando([repasse("a", "Ana")], AGORA);
    render(<AvisosDoTopo />);
    fireEvent.click(screen.getByRole("button", { name: /1 esperando atendimento/ }));
    fireEvent.click(screen.getByRole("button", { name: /Atender Ana/ }));
    expect(push).toHaveBeenCalledWith("/conversas?lead_id=lead-a");
  });

  it("nada flutua: nenhum elemento fixed/sticky/absolute", () => {
    publicarRepassesEsperando([repasse("a", "Ana")], AGORA);
    const { container } = render(<AvisosDoTopo />);
    fireEvent.click(screen.getByRole("button", { name: /1 esperando atendimento/ }));
    const flutuantes = [...container.querySelectorAll<HTMLElement>("*")].filter((el) =>
      String(el.getAttribute("class") ?? "").split(/\s+/).some((c) => c === "fixed" || c === "sticky" || c === "absolute"),
    );
    expect(flutuantes).toEqual([]);
  });

  it("no Dashboard o bloco não usa a margem lateral da coluna de conversas", () => {
    publicarRepassesEsperando([repasse("a", "Ana")], AGORA);
    render(<AvisosDoTopo />);
    const bloco = screen.getByRole("button", { name: /1 esperando atendimento/ }).closest("section") as HTMLElement;
    expect(bloco.className.split(/\s+/)).not.toContain("mx-3");
  });

  // H2 ("o contador abre a fila"): no Dashboard o bloco também leva à fila do dia.
  it("o bloco tem o atalho 'Abrir a fila do dia' para /vendas", () => {
    publicarRepassesEsperando([repasse("a", "Ana")], AGORA);
    render(<AvisosDoTopo />);
    expect(screen.getByRole("link", { name: "Abrir a fila do dia" }).getAttribute("href")).toBe("/vendas");
  });

  // S12 (H31, resposta 14 A): o bloco de administrador do aviso "João, leia" é mais um filho.
  it("monta o bloco de administrador do aviso 'João, leia' ao lado", () => {
    adminBloco.mostrar = true;
    render(<AvisosDoTopo />);
    expect(screen.getByTestId("pendencias-admin")).toBeTruthy();
  });
});

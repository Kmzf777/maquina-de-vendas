/**
 * @vitest-environment jsdom
 *
 * H124 (Rafael, 18/12/2026, "5) A"): o João marcou "Vi" nos 28 avisos e não lembra do pop-up; os
 * outros pop-ups tocam um "barulhinho" e este não. Agora: o mesmo som do pop-up de repasse
 * quando abre com aviso novo, e uma linha fixa dizendo o que fazer.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";

const som = vi.hoisted(() => ({ tocar: vi.fn() }));
const papel = vi.hoisted(() => ({ atual: { role: "vendedor" as "admin" | "vendedor", userId: "joao" as string | null, loading: false } }));
vi.mock("@/lib/repasse-aviso", async (original) => ({
  ...(await original<typeof import("@/lib/repasse-aviso")>()),
  tocarSomDeLeadNovo: som.tocar,
}));
vi.mock("@/hooks/use-current-role", () => ({ useCurrentRole: () => papel.atual }));

import { AvisoEmAtencao, AvisoEmAtencaoJanela } from "@/components/aviso-em-atencao/aviso-em-atencao";
import type { ItemAviso } from "@/lib/aviso-em-atencao";

const item = (id: string): ItemAviso => ({
  id, lead_id: `L-${id}`, deal_id: `D-${id}`, origem: "alerta", precisa_card: false, nome: `Cliente ${id}`,
  empresa: null, valor_12m: 1000, dias_sem_pedido: 60, criado_em: "2026-12-17T09:00:00Z",
});

let resposta: ItemAviso[] = [];

beforeEach(() => {
  localStorage.clear();
  resposta = [];
  papel.atual = { role: "vendedor", userId: "joao", loading: false };
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ itens: resposta }), { status: 200 })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("linha do que fazer", () => {
  it("o pop-up diz, fixo, o que o João faz com cada cliente", () => {
    render(<AvisoEmAtencaoJanela itens={[item("a1")]} onVi={vi.fn()} onEscolher={vi.fn()} />);
    expect(
      screen.getByText(
        "Procure saber o que houve. Se tiver interesse, arraste o card de volta para a conversa; se não, marque Perdido.",
      ),
    ).toBeTruthy();
  });
});

describe("som do pop-up Em atenção", () => {
  it("abre com aviso novo: toca o som dos outros pop-ups, uma vez", async () => {
    resposta = [item("a1"), item("a2")];
    render(<AvisoEmAtencao />);
    await screen.findByRole("dialog");
    await waitFor(() => expect(som.tocar).toHaveBeenCalledTimes(1));
  });

  it("o mesmo aviso, numa nova leitura ou depois de recarregar, não toca de novo", async () => {
    resposta = [item("a1")];
    const { unmount } = render(<AvisoEmAtencao />);
    await screen.findByRole("dialog");
    await waitFor(() => expect(som.tocar).toHaveBeenCalledTimes(1));
    unmount();
    render(<AvisoEmAtencao />);
    await screen.findByRole("dialog");
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(som.tocar).toHaveBeenCalledTimes(1);
  });

  it("aviso novo junto de um antigo: toca de novo", async () => {
    resposta = [item("a1")];
    const { unmount } = render(<AvisoEmAtencao />);
    await waitFor(() => expect(som.tocar).toHaveBeenCalledTimes(1));
    unmount();
    resposta = [item("a1"), item("a2")];
    render(<AvisoEmAtencao />);
    await waitFor(() => expect(som.tocar).toHaveBeenCalledTimes(2));
  });

  it("administrador vê o pop-up calado", async () => {
    papel.atual = { role: "admin", userId: "rafa", loading: false };
    resposta = [item("a1")];
    render(<AvisoEmAtencao />);
    await screen.findByRole("dialog");
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(som.tocar).not.toHaveBeenCalled();
  });

  it("sem aviso: nem pop-up nem som", async () => {
    render(<AvisoEmAtencao />);
    await act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(som.tocar).not.toHaveBeenCalled();
  });
});

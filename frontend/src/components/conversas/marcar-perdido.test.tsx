/**
 * @vitest-environment jsdom
 *
 * H69 (08/12/2026): "Marcar como perdido" no painel do lead. Mesma janela de motivo do
 * arrastar para Perdido (LostReasonModal) e o mesmo PATCH /api/deals/:id com etapa + motivo.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const stages = vi.hoisted(() => ({ atual: {} as Record<string, unknown[]> }));
vi.mock("@/hooks/use-stages-by-pipeline", () => ({
  useStagesByPipeline: () => ({ stagesByPipeline: stages.atual, loading: false }),
}));

import { MarcarPerdido } from "./marcar-perdido";
import type { LeadDeal } from "@/lib/deal-rows";

const etapas = (p: string) => [
  { id: `novo-${p}`, label: "Novo", dot_color: "#dedbd6", order_index: 0, is_protected: false, key: "novo" },
  { id: `perdido-${p}`, label: "Perdido", dot_color: "#dedbd6", order_index: 9, is_protected: true, key: "fechado_perdido" },
];
const deal = (id: string, p: string, nome: string, updated = "2026-12-07T12:00:00Z"): LeadDeal => ({
  id, title: "t", value: 0, category: null, stage_id: `novo-${p}`, pipeline_id: p, updated_at: updated, lost_reason: null,
  pipeline_stages: { id: `novo-${p}`, label: "Novo", dot_color: "#dedbd6", key: "novo", is_protected: false },
  pipelines: { id: p, name: nome },
} as LeadDeal);

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  stages.atual = { pa: etapas("pa"), pb: etapas("pb") };
  fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
  global.fetch = fetchMock as unknown as typeof fetch;
});
afterEach(cleanup);

function escolherMotivo() {
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "sem_resposta" } });
}

describe("MarcarPerdido", () => {
  it("lead sem card aberto: botão não aparece", () => {
    render(<MarcarPerdido deals={[]} onMudou={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Marcar como perdido" })).toBeNull();
  });

  it("um card: abre a janela de motivo e diz qual funil; nada é gravado antes de confirmar", () => {
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.getByText(/João - Atacado/)).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("cancelar a janela não move nada", () => {
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    fireEvent.click(screen.getByRole("button", { name: /Cancelar/ }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("confirmar grava etapa de perda + motivo no PATCH do card e avisa o painel", async () => {
    const onMudou = vi.fn(async () => {});
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={onMudou} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    escolherMotivo();
    fireEvent.click(screen.getByRole("button", { name: /Confirmar/ }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/deals/d1");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toMatchObject({ stage_id: "perdido-pa", lost_reason_code: "sem_resposta" });
    await waitFor(() => expect(onMudou).toHaveBeenCalled());
    expect(await screen.findByText(/movido para Perdido/)).toBeTruthy();
  });

  it("desfazer devolve o card à etapa de antes e limpa o motivo", async () => {
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={vi.fn(async () => {})} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    escolherMotivo();
    fireEvent.click(screen.getByRole("button", { name: /Confirmar/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Desfazer" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("/api/deals/d1");
    expect(JSON.parse(init.body)).toEqual({
      stage_id: "novo-pa", closed_at: null, lost_reason: null, lost_reason_code: null, lost_competitor: null,
    });
  });

  it("dois cards abertos: pergunta qual funil antes; o mais recente vem marcado", () => {
    render(
      <MarcarPerdido
        deals={[deal("d1", "pa", "João - Atacado", "2026-12-01T00:00:00Z"), deal("d2", "pb", "João - Degustação", "2026-12-06T00:00:00Z")]}
        onMudou={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    expect(screen.queryByRole("dialog", { name: "Motivo da perda" })).toBeNull();
    const deg = screen.getByRole("radio", { name: /João - Degustação/ }) as HTMLInputElement;
    expect(deg.checked).toBe(true);
    fireEvent.click(screen.getByRole("radio", { name: /João - Atacado/ }));
    fireEvent.click(screen.getByRole("button", { name: "Continuar" }));
    expect(screen.getByRole("dialog", { name: "Motivo da perda" })).toBeTruthy();
    expect(screen.getByText(/João - Atacado/)).toBeTruthy();
  });

  it("erro da API aparece e o card não é dado como perdido", async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, status: 403, json: async () => ({ error: "Sem permissão neste funil." }) });
    const onMudou = vi.fn();
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={onMudou} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    escolherMotivo();
    fireEvent.click(screen.getByRole("button", { name: /Confirmar/ }));
    expect(await screen.findByText("Sem permissão neste funil.")).toBeTruthy();
    expect(onMudou).not.toHaveBeenCalled();
    expect(screen.queryByText(/movido para Perdido/)).toBeNull();
  });

  it("funil sem etapa de perda: avisa e não abre a janela", () => {
    stages.atual = { pa: [etapas("pa")[0]] };
    render(<MarcarPerdido deals={[deal("d1", "pa", "João - Atacado")]} onMudou={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Marcar como perdido" }));
    expect(screen.queryByRole("dialog", { name: "Motivo da perda" })).toBeNull();
    expect(screen.getByText(/não tem a etapa Perdido/)).toBeTruthy();
  });
});

describe("painel do lead (contact-detail)", () => {
  it("o botão fica logo abaixo do cabeçalho com 'Já é cliente?', com os cards do painel", async () => {
    const { readFileSync } = await import("node:fs");
    const { resolve } = await import("node:path");
    const fonte = readFileSync(resolve(process.cwd(), "src/components/conversas/contact-detail.tsx"), "utf-8");
    expect(fonte).toContain('from "@/components/conversas/marcar-perdido"');
    const cabecalho = fonte.indexOf("<LeadCabecalho");
    const botao = fonte.indexOf("<MarcarPerdido");
    const abas = fonte.indexOf("{TABS.map(");
    expect(cabecalho).toBeGreaterThan(-1);
    expect(botao).toBeGreaterThan(cabecalho);
    expect(botao).toBeLessThan(abas);
    expect(fonte).toMatch(/<MarcarPerdido[^>]*deals=\{deals\}[^>]*onMudou=\{fetchDeals\}/);
  });
});

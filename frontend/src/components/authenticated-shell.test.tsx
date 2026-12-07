/**
 * @vitest-environment jsdom
 *
 * O pop-up de SLA ("Lead sem resposta há X") foi desligado a pedido da operação
 * (cartão ca54ae27). O shell não pode voltar a montá-lo sem uma decisão explícita.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { render, cleanup, screen } from "@testing-library/react";

vi.mock("next/navigation", () => ({
  usePathname: () => "/conversas",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/components/sidebar", () => ({ Sidebar: () => null }));
vi.mock("@/components/notification-toast", () => ({ NotificationToast: () => null }));
vi.mock("@/hooks/use-presence", () => ({
  PresenceProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/hooks/use-realtime-keepalive", () => ({ useRealtimeKeepAlive: () => {} }));
vi.mock("@/components/sla-reminder-popup", () => ({
  SlaReminderPopup: () => <div data-testid="sla-popup">Lead sem resposta há</div>,
}));

vi.mock("@/components/repasse-popup", () => ({
  RepassePopup: ({ contadorEm }: { contadorEm?: HTMLElement | null }) => (
    <div data-testid="repasse-popup" data-tem-lugar={contadorEm ? "sim" : "nao"} />
  ),
}));

import { AuthenticatedShell } from "./authenticated-shell";

afterEach(() => cleanup());

describe("AuthenticatedShell", () => {
  it("não monta o pop-up de SLA", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    expect(screen.getByText("conteúdo")).toBeTruthy();
    expect(screen.queryByTestId("sla-popup")).toBeNull();
  });

  // E24/E27 (05/12/2026): o pop-up de repasse fica montado em toda tela logada.
  it("monta o pop-up de repasse", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    expect(screen.getByTestId("repasse-popup")).toBeTruthy();
  });

  // H1(a), 07/12/2026: o contador "N esperando atendimento" era fixo por cima da tela e cobria
  // o cabeçalho da conversa. Agora o shell reserva uma faixa PRÓPRIA no fluxo, acima do
  // conteúdo: o que ocupa lugar não cobre nada.
  it("reserva o lugar do contador de repasses acima do conteúdo, sem sobrepor", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    const main = screen.getByRole("main");
    const lugar = main.querySelector('[data-lugar="repasse-contador"]') as HTMLElement;
    expect(lugar).toBeTruthy();
    expect(lugar.parentElement).toBe(main);
    expect(lugar.className).not.toMatch(/\b(fixed|absolute|sticky)\b/);

    // O conteúdo da página vem DEPOIS do lugar, num contêiner irmão que ocupa o resto.
    const conteudo = screen.getByText("conteúdo");
    const caixa = lugar.nextElementSibling as HTMLElement;
    expect(caixa.contains(conteudo)).toBe(true);
    expect(caixa.className).toMatch(/\bflex-1\b/);
    expect(caixa.className).toMatch(/\bmin-h-0\b/);
    // Em /conversas a página não rola por fora: quem corta é a caixa do conteúdo.
    expect(caixa.className).toMatch(/\boverflow-hidden\b/);
  });

  it("entrega o lugar do contador ao pop-up de repasse", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    expect(screen.getByTestId("repasse-popup").getAttribute("data-tem-lugar")).toBe("sim");
  });
});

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
  RepassePopup: () => <div data-testid="repasse-popup" />,
}));

vi.mock("@/components/aviso-joao/aviso-joao", () => ({
  AvisoJoao: () => <div data-testid="aviso-joao" />,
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

  // S12 (H5, H31): o aviso de tela inteira "João, leia" fica montado em toda tela logada,
  // fora do <main> (cobre a tela por cima, numa camada abaixo do pop-up de repasse).
  it("monta o aviso 'João, leia' fora do main", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    const aviso = screen.getByTestId("aviso-joao");
    expect(screen.getByRole("main").contains(aviso)).toBe(false);
  });

  // H1(a), palavra do Rafael em 06/12/2026: nada de contador fixado na tela. O shell não
  // reserva faixa nem lugar para ele: a página continua filha direta do <main>, como sempre.
  it("não reserva faixa de contador: o conteúdo é filho direto do main", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    const main = screen.getByRole("main");
    expect(screen.getByText("conteúdo").parentElement).toBe(main);
    expect(main.querySelector("[data-lugar]")).toBeNull();
    expect(main.className).toContain("overflow-hidden"); // /conversas não rola por fora
  });
});

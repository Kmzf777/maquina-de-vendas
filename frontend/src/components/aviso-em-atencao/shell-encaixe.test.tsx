/**
 * @vitest-environment jsdom
 *
 * H79 (resposta 13 A): o pop-up "Em atenção" fica montado em toda tela logada, depois do aviso
 * "João, leia" (que é de tela inteira e passa por cima).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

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
vi.mock("@/components/repasse-popup", () => ({ RepassePopup: () => null }));
vi.mock("@/components/aviso-joao/aviso-joao", () => ({ AvisoJoao: () => <div data-testid="aviso-joao" /> }));
vi.mock("@/components/aviso-em-atencao/aviso-em-atencao", () => ({
  AvisoEmAtencao: () => <div data-testid="aviso-em-atencao" />,
}));

import { AuthenticatedShell } from "@/components/authenticated-shell";

afterEach(() => cleanup());

describe("AuthenticatedShell + pop-up Em atenção", () => {
  it("monta o pop-up depois do 'João, leia'", () => {
    render(<AuthenticatedShell><p>conteúdo</p></AuthenticatedShell>);
    const joao = screen.getByTestId("aviso-joao");
    const atencao = screen.getByTestId("aviso-em-atencao");
    expect(joao.compareDocumentPosition(atencao) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

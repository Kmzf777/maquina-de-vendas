/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

/** "9 B": o vendedor passa a ver "Configurações" no menu, para chegar às respostas rápidas. */

const papel = vi.hoisted(() => ({ atual: "vendedor" }));
vi.mock("next/navigation", () => ({ usePathname: () => "/conversas", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    auth: {
      getSession: () =>
        Promise.resolve({ data: { session: { user: { email: "x@cafecanastra.com", app_metadata: { role: papel.atual } } } } }),
      signOut: () => Promise.resolve(),
    },
  }),
}));

import { Sidebar } from "./sidebar";

afterEach(cleanup);

describe("Sidebar: Configurações", () => {
  it("vendedor vê o link de Configurações", async () => {
    papel.atual = "vendedor";
    render(<Sidebar onAlternar={() => {}} />);
    await waitFor(() => expect(screen.getByRole("link", { name: /Configurações/ }).getAttribute("href")).toBe("/config"));
  });

  it("vendedor continua sem os itens de admin (Instâncias, Tokens AI)", async () => {
    papel.atual = "vendedor";
    render(<Sidebar onAlternar={() => {}} />);
    await waitFor(() => screen.getByRole("link", { name: /Configurações/ }));
    expect(screen.queryByRole("link", { name: /Instâncias/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /Tokens AI/ })).toBeNull();
  });

  it("admin continua vendo Configurações", async () => {
    papel.atual = "admin";
    render(<Sidebar onAlternar={() => {}} />);
    await waitFor(() => expect(screen.getByRole("link", { name: /Configurações/ })).toBeTruthy());
  });
});

/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const sessao = vi.hoisted(() => ({ role: "vendedor" }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/conversas",
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    auth: {
      getSession: () =>
        Promise.resolve({ data: { session: { user: { email: "x@cafecanastra.com", app_metadata: { role: sessao.role } } } } }),
      signOut: () => Promise.resolve(),
    },
  }),
}));

import { Sidebar } from "./sidebar";

afterEach(cleanup);

describe("Sidebar: Representantes", () => {
  it("admin vê a aba Representantes", async () => {
    sessao.role = "admin";
    render(<Sidebar />);
    const link = await screen.findByRole("link", { name: "Representantes" });
    expect(link.getAttribute("href")).toBe("/representantes");
  });

  it("vendedor não vê", async () => {
    sessao.role = "vendedor";
    render(<Sidebar />);
    await screen.findByRole("link", { name: "WhatsApp" });
    expect(screen.queryByRole("link", { name: "Representantes" })).toBeNull();
  });
});

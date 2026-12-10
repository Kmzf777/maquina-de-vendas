import { describe, expect, it } from "vitest";
import { ROLE_PAGES, isAdminOnlyApiRoute, isAdminOnlyPage } from "./roles";

describe("Representantes é só de administrador", () => {
  it("a página é de admin e não de vendedor", () => {
    expect(ROLE_PAGES.admin).toContain("/representantes");
    expect(ROLE_PAGES.vendedor).not.toContain("/representantes");
    expect(isAdminOnlyPage("/representantes")).toBe(true);
  });

  it("a API fica sob /api/admin", () => {
    expect(isAdminOnlyApiRoute("/api/admin/representantes")).toBe(true);
  });
});

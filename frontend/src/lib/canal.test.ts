import { describe, expect, it } from "vitest";
import { rotuloCanal } from "./canal";

describe("rotuloCanal — 'evolution' não aparece cru na tela (A5, 04/12/2026)", () => {
  it("o valor padrão da coluna vira WhatsApp", () => {
    expect(rotuloCanal("evolution")).toBe("WhatsApp");
    expect(rotuloCanal("Evolution")).toBe("WhatsApp");
    expect(rotuloCanal("whatsapp")).toBe("WhatsApp");
  });
  it("os outros valores que existem no banco têm rótulo", () => {
    expect(rotuloCanal("manual")).toBe("Manual");
    expect(rotuloCanal("bling")).toBe("Bling");
    expect(rotuloCanal("campaign")).toBe("Campanha");
  });
  it("vazio vira travessão e valor desconhecido aparece como veio", () => {
    expect(rotuloCanal(null)).toBe("—");
    expect(rotuloCanal(undefined)).toBe("—");
    expect(rotuloCanal("  ")).toBe("—");
    expect(rotuloCanal("indicacao")).toBe("indicacao");
  });
});

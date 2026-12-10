import { describe, expect, it } from "vitest";
import { STAGES, STAGE_LABEL } from "./conversoes";

describe("conversoes — etapa lead_bom (S5)", () => {
  it("a etapa nova tem rótulo e entra no filtro, depois das antigas", () => {
    expect(STAGE_LABEL.lead_bom).toBe("Lead bom");
    expect([...STAGES]).toEqual(["lead", "qualified", "opportunity", "purchase", "lead_bom"]);
  });
});

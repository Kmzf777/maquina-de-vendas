import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/** As três telas que mostravam `leads.channel` cru ("evolution") passam pelo rótulo. */
const TELAS = [
  "src/components/conversas/tabs/crm-metricas-tab.tsx",
  "src/components/lead-detail-sidebar.tsx",
  "src/app/(authenticated)/leads/page.tsx",
];

describe("canal do lead nas telas (S5)", () => {
  it.each(TELAS)("%s usa rotuloCanal e não mostra o valor cru", (arquivo) => {
    const fonte = readFileSync(resolve(process.cwd(), arquivo), "utf-8");
    expect(fonte).toContain('from "@/lib/canal"');
    expect(fonte).toMatch(/rotuloCanal\((lead|mobileSelectedLead)\.channel\)/);
    expect(fonte).not.toMatch(/\{(lead|mobileSelectedLead)\.channel( \|\| "—")?\}/);
    expect(fonte).not.toMatch(/value: lead\.channel\b/);
  });
});

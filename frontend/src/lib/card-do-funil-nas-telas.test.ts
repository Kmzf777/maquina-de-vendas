import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * S13 (H11): a lateral do card (detalhe) não mostra o título técnico nem a nota de repasse
 * crua. Encaixe pequeno num arquivo sem teste de render: confere a fonte, como
 * `canal-nas-telas.test.ts`.
 */
const fonte = readFileSync(resolve(process.cwd(), "src/components/deals/deal-detail-sidebar.tsx"), "utf-8");

describe("lateral do card (S13)", () => {
  it("o cabeçalho usa o nome do lead e o motivo traduzido", () => {
    expect(fonte).toContain('from "@/lib/card-do-funil"');
    expect(fonte).toMatch(/\{nomeDoCard\(deal\)\}/);
    expect(fonte).toMatch(/motivoDoCard\(deal\.title, nomeDoCard\(deal\)\)/);
    expect(fonte).not.toMatch(/<h3[^>]*>\{deal\.title\}<\/h3>/);
  });

  it("as observações passam pela leitura sem jargão; a edição continua com o texto gravado", () => {
    expect(fonte).toMatch(/\{observacoesLegiveis\(lead\.notes\)\}/);
    expect(fonte).not.toMatch(/whitespace-pre-wrap">\{lead\.notes\}/);
    expect(fonte).toMatch(/useState\(deal\.leads\?\.notes \|\| ""\)/);
  });
});

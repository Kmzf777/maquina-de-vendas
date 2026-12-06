/**
 * Rótulo de `leads.channel` para a tela (S5, 05/12/2026).
 *
 * `evolution` é o valor PADRÃO da coluna, não uma origem (decisão A5 de 04/12/2026): 5.246 leads
 * o têm só porque nasceram sem canal informado, e todo o atendimento é por WhatsApp. Não aparece
 * cru em tela nenhuma. A origem de verdade do lead está no bloco "Origem" (lead-origin-block).
 */
const ROTULOS: Record<string, string> = {
  evolution: "WhatsApp",
  whatsapp: "WhatsApp",
  campaign: "Campanha",
  manual: "Manual",
  bling: "Bling",
};

export function rotuloCanal(canal: string | null | undefined): string {
  const v = (canal ?? "").trim();
  if (!v) return "—";
  return ROTULOS[v.toLowerCase()] ?? v;
}

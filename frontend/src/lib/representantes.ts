// Cadastros do formulário "Seja nosso representante" do site (tabela public.representantes,
// gravada pelo webhook do backend: backend/app/representantes).

export type Representante = {
  id: string;
  nome: string;
  whatsapp: string;
  email: string | null;
  atende_cafeterias: boolean;
  atende_emporios: boolean;
  atende_supermercados: boolean;
  atende_outros: boolean;
  outros_pontos: string | null;
  marcas_que_vende: string | null;
  vende_por_mes: string | null;
  origem: string;
  criado_em: string;
};

function digitos(whatsapp: string): string {
  return whatsapp.replace(/\D/g, "");
}

/**
 * Link do WhatsApp Web direto no número, para abrir em nova aba. De propósito NÃO passa pela
 * integração de WhatsApp do CRM: o admin conversa pelo WhatsApp dele.
 */
export function linkWhatsAppWeb(whatsapp: string): string {
  let d = digitos(whatsapp);
  if (!((d.length === 12 || d.length === 13) && d.startsWith("55"))) d = `55${d}`;
  return `https://web.whatsapp.com/send?phone=${d}`;
}

/** (34) 99999-9999 ou (34) 3333-4444; o que não reconhece volta como veio. */
export function formatarWhatsApp(whatsapp: string): string {
  const d = digitos(whatsapp);
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return whatsapp;
}

export function pontosDeVenda(r: Representante): string {
  const pontos: string[] = [];
  if (r.atende_cafeterias) pontos.push("Cafeterias");
  if (r.atende_emporios) pontos.push("Empórios");
  if (r.atende_supermercados) pontos.push("Supermercados");
  if (r.atende_outros) pontos.push(r.outros_pontos ? `Outros: ${r.outros_pontos}` : "Outros");
  return pontos.length ? pontos.join(", ") : "Nenhum";
}

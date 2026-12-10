/**
 * Texto de cada item da fila do dia: o motivo em palavras, lido em 5 segundos.
 * Puro, para ser testado sem tela.
 */
import { haQuanto, rotuloMotivo } from "@/lib/repasse-popup";
import type { ItemFila } from "@/lib/fila-do-dia";

const HORA = 3_600_000;

const reais = (valor: number) => `R$ ${Math.round(valor).toLocaleString("pt-BR")}`;

/** "em 40 min", "em 2 h": quanto falta para um instante futuro. */
function emQuanto(ms: number): string {
  if (ms < HORA) return `em ${Math.max(1, Math.round(ms / 60_000))} min`;
  return `em ${Math.round(ms / HORA)} h`;
}

export function linhaDoMotivo(item: ItemFila, agora: Date): string {
  const idade = haQuanto(agora.getTime() - new Date(item.desde).getTime());
  switch (item.grupo) {
    case "cliente_esperando": {
      const fala = item.ultima_do_cliente ? `“${item.ultima_do_cliente}”` : "escreveu";
      const janela = item.janela_fecha_em
        ? `janela fecha ${emQuanto(new Date(item.janela_fecha_em).getTime() - agora.getTime())}`
        : "janela fechada";
      return `${fala} · ${idade} · ${janela}`;
    }
    case "retorno": {
      const antes = item.acao_anterior;
      if (antes?.tipo === "nao_atendeu") {
        return `não atendeu a ligação · ${haQuanto(agora.getTime() - new Date(antes.em).getTime())} · dia de ligar de novo`;
      }
      const quando = antes ? `adiado ${haQuanto(agora.getTime() - new Date(antes.em).getTime())}` : "adiado";
      return `você marcou para hoje · ${quando}`;
    }
    case "preso":
      return `ficou preso nos botões, nunca foi chamado · trazido ${idade}`;
    case "proposta": {
      const numero = item.orcamento_numero ? ` nº ${item.orcamento_numero}` : "";
      const valor = item.valor ? ` de ${reais(item.valor)}` : "";
      return `orçamento${numero}${valor} · ${idade}`;
    }
    default:
      return `${rotuloMotivo(item.repasse_motivo, false)} · ${idade}`;
  }
}

/** Só os dígitos, com o 55 na frente quando vier sem o país. */
function digitos(telefone: string | null | undefined): string | null {
  const d = (telefone ?? "").replace(/\D/g, "");
  if (d.length < 10) return null;
  return d.length <= 11 ? `55${d}` : d;
}

export function telefoneParaDiscar(telefone: string | null | undefined): string | null {
  const d = digitos(telefone);
  return d ? `tel:+${d}` : null;
}

export function telefoneLegivel(telefone: string | null | undefined): string {
  const d = digitos(telefone);
  if (!d) return telefone?.trim() || "sem telefone";
  if (!d.startsWith("55") || d.length < 12 || d.length > 13) return `+${d}`;
  const ddd = d.slice(2, 4);
  const numero = d.slice(4);
  return `(${ddd}) ${numero.slice(0, numero.length - 4)}-${numero.slice(-4)}`;
}

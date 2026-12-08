/** Texto de cada cliente do alerta de ciclo, lido em 5 segundos. Puro. */
import type { ItemCiclo } from "@/lib/alerta-ciclo";

const reais = (valor: number) => `R$ ${Math.round(valor).toLocaleString("pt-BR")}`;

/** 'AAAA-MM-DD' → 'DD/MM/AAAA'. */
export function dataBr(dia: string): string {
  return `${dia.slice(8, 10)}/${dia.slice(5, 7)}/${dia.slice(0, 4)}`;
}

export function linhaDoCiclo(item: ItemCiclo): string {
  const ciclo = `ciclo de ${item.ciclo_dias} dias${item.ciclo_proprio ? "" : " (do segmento)"}`;
  const sem = `${item.dias_sem_pedido} dias sem pedido (${item.dias_de_atraso} além)`;
  const valor = `${reais(item.valor_12m)} em 12 meses`;
  return `${ciclo} · ${sem} · ${valor} · último pedido ${dataBr(item.ultimo_pedido)}`;
}

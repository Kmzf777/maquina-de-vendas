/**
 * Leitura de uma lista inteira do Supabase, página por página (S14, 07/12/2026).
 *
 * O PostgREST corta toda resposta em 1.000 linhas, sem erro e sem aviso. Qualquer consulta que
 * possa passar disso e cujo resultado é tratado como "a lista toda" (público de disparo,
 * exportação, mapa de tags, soma de painel) tem de ler por aqui. Generaliza o que
 * `lib/deals-do-funil.ts` fez para o quadro de funis (H1c).
 *
 * Contrato:
 *  - `montar` devolve a consulta SEM `.range()`, e COM `.order()` terminando numa chave única
 *    (`id`, quase sempre). Sem ordem estável o Postgres pode repetir ou pular linha entre páginas.
 *    Prefira ordenar por coluna que não muda (`id`) e reordenar em memória para a tela: ordenar
 *    por `updated_at`/`last_msg_at` faz a linha trocar de página enquanto a leitura acontece.
 *  - Erro em qualquer página lança `LeituraIncompletaError`. Nunca devolve lista pela metade.
 *  - Com `chave`, a linha que voltar em duas páginas (a lista mudou no meio) entra uma vez só.
 */

/** Tamanho da página: igual ao teto do servidor. Menos que isso só aumenta o número de pedidos. */
export const PAGINA = 1000;

/** Freio contra laço sem fim (200 mil linhas); passar disso é erro, não corte calado. */
const MAX_PAGINAS = 200;

/** A leitura não chegou ao fim. Quem chama decide o que mostrar; lista parcial não existe. */
export class LeituraIncompletaError extends Error {
  constructor(rotulo: string, motivo: string) {
    super(`${rotulo}: leitura incompleta (${motivo})`);
    this.name = "LeituraIncompletaError";
  }
}

interface ConsultaPaginavel {
  range(
    de: number,
    ate: number,
  ): PromiseLike<{ data: unknown; error: { message: string } | null }>;
}

export interface OpcoesDeLeitura<T> {
  /** Nome da lista, para o erro e o log ("leads do público", "cards do funil"…). */
  rotulo: string;
  /** Chave única da linha; com ela, linha repetida entre páginas entra uma vez só. */
  chave?: (linha: T) => string;
  pagina?: number;
  maxPaginas?: number;
}

export async function lerEmPaginas<T>(
  montar: () => ConsultaPaginavel,
  opcoes: OpcoesDeLeitura<T>,
): Promise<T[]> {
  const { rotulo, chave } = opcoes;
  const tamanho = opcoes.pagina ?? PAGINA;
  const maxPaginas = opcoes.maxPaginas ?? MAX_PAGINAS;
  const todas: T[] = [];
  const vistas = new Set<string>();

  for (let pagina = 0; pagina < maxPaginas; pagina++) {
    const de = pagina * tamanho;
    const { data, error } = await montar().range(de, de + tamanho - 1);
    if (error) throw new LeituraIncompletaError(rotulo, `página ${pagina + 1}: ${error.message}`);
    if (!Array.isArray(data)) throw new LeituraIncompletaError(rotulo, `página ${pagina + 1} sem dados`);

    for (const linha of data as T[]) {
      if (chave) {
        const k = chave(linha);
        if (vistas.has(k)) continue;
        vistas.add(k);
      }
      todas.push(linha);
    }
    if (data.length < tamanho) return todas;
  }

  throw new LeituraIncompletaError(rotulo, `mais de ${maxPaginas} páginas`);
}

/**
 * Tamanho seguro de um `in (...)` de UUIDs: 200 ids dão ~7,5 mil caracteres de URL. Acima de
 * algumas centenas o PostgREST recusa a URL.
 */
export const LOTE_DO_IN = 200;

/** Fatia uma lista em lotes, na ordem, sem perder nem repetir item. */
export function emLotes<T>(itens: readonly T[], tamanho: number = LOTE_DO_IN): T[][] {
  const lotes: T[][] = [];
  for (let i = 0; i < itens.length; i += tamanho) lotes.push(itens.slice(i, i + tamanho));
  return lotes;
}

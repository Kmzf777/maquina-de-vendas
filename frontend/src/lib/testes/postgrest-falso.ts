/**
 * Dublê do cliente do Supabase para testes do teto de 1.000 linhas (S14, 07/12/2026).
 *
 * Imita o que o PostgREST faz e que os dublês "devolve a lista inteira" escondem:
 *  - corta TODA resposta em 1.000 linhas, sem erro e sem aviso;
 *  - sem `.order()`, a ordem entre dois pedidos não é garantida (aqui: o pedido falha, para o
 *    teste pegar leitura em páginas sem ordem estável);
 *  - um `in (...)` com centenas de ids estoura o tamanho da URL (aqui: erro acima de 300 itens).
 *
 * Só o que as rotas usam: select, eq, neq, gt, gte, lte, in, not(col, "in", "(a,b)"), is, order,
 * range, limit. O texto do `select` é ignorado: a linha já vem com os embutidos (`leads`, etc.).
 */

export const TETO_DO_SERVIDOR = 1000;
export const MAX_ITENS_NO_IN = 300;

type Linha = Record<string, unknown>;
type Resposta = { data: Linha[] | null; error: { message: string } | null; count?: number | null };

export interface Pedido {
  tabela: string;
  de: number | null;
  ate: number | null;
  ordem: Array<{ coluna: string; ascending: boolean }>;
  filtros: Array<[string, string, unknown]>;
  devolvidas: number;
}

export interface OpcoesDoFalso {
  /** Chamado antes de responder; devolver uma resposta substitui a do banco (ex.: simular erro). */
  interceptar?: (pedido: Pedido) => Resposta | undefined;
}

function comparar(a: unknown, b: unknown): number {
  if (a === b) return 0;
  return (a as string | number) < (b as string | number) ? -1 : 1;
}

export function postgrestFalso(tabelas: Record<string, Linha[]>, opcoes: OpcoesDoFalso = {}) {
  const pedidos: Pedido[] = [];

  function from(tabela: string) {
    const pedido: Pedido = { tabela, de: null, ate: null, ordem: [], filtros: [], devolvidas: 0 };
    const predicados: Array<(l: Linha) => boolean> = [];
    const ordem: Array<{ coluna: string; ascending: boolean; nullsFirst: boolean }> = [];
    let limite: number | null = null;
    let erro: string | null = null;

    const filtro = (nome: string, coluna: string, valor: unknown, p: (l: Linha) => boolean) => {
      pedido.filtros.push([nome, coluna, valor]);
      predicados.push(p);
      return consulta;
    };
    const conferirIn = (itens: unknown[]) => {
      if (itens.length > MAX_ITENS_NO_IN) erro = `URI too long (${itens.length} itens no in)`;
    };

    const consulta = {
      select: () => consulta,
      eq: (c: string, v: unknown) => filtro("eq", c, v, (l) => l[c] === v),
      neq: (c: string, v: unknown) => filtro("neq", c, v, (l) => l[c] !== v),
      gt: (c: string, v: unknown) => filtro("gt", c, v, (l) => l[c] != null && comparar(l[c], v) > 0),
      gte: (c: string, v: unknown) => filtro("gte", c, v, (l) => l[c] != null && comparar(l[c], v) >= 0),
      lte: (c: string, v: unknown) => filtro("lte", c, v, (l) => l[c] != null && comparar(l[c], v) <= 0),
      is: (c: string, v: unknown) => filtro("is", c, v, (l) => (l[c] ?? null) === v),
      in(c: string, itens: unknown[]) {
        conferirIn(itens);
        const conjunto = new Set(itens);
        return filtro("in", c, itens, (l) => conjunto.has(l[c]));
      },
      not(c: string, operador: string, valor: string) {
        if (operador !== "in") throw new Error(`postgrestFalso: not.${operador} não suportado`);
        const itens = valor.replace(/^\(|\)$/g, "").split(",").filter(Boolean);
        conferirIn(itens);
        const conjunto = new Set<unknown>(itens);
        return filtro("not.in", c, itens, (l) => !conjunto.has(l[c]));
      },
      order(coluna: string, o?: { ascending?: boolean; nullsFirst?: boolean }) {
        const ascending = o?.ascending ?? true;
        // Padrão do Postgres: nulos por último no asc, primeiro no desc.
        ordem.push({ coluna, ascending, nullsFirst: o?.nullsFirst ?? !ascending });
        pedido.ordem.push({ coluna, ascending });
        return consulta;
      },
      range(de: number, ate: number) {
        pedido.de = de;
        pedido.ate = ate;
        return consulta;
      },
      limit(n: number) {
        limite = n;
        return consulta;
      },
      then<R1 = Resposta, R2 = never>(
        resolver?: ((r: Resposta) => R1 | PromiseLike<R1>) | null,
        rejeitar?: ((motivo: unknown) => R2 | PromiseLike<R2>) | null,
      ): Promise<R1 | R2> {
        pedidos.push(pedido);
        return Promise.resolve(responder()).then(resolver, rejeitar);
      },
    };

    function responder(): Resposta {
      const forcada = opcoes.interceptar?.(pedido);
      if (forcada) return forcada;
      if (erro) return { data: null, error: { message: erro } };
      if (pedido.de !== null && pedido.de > 0 && ordem.length === 0) {
        return { data: null, error: { message: "postgrestFalso: página sem .order() não é estável" } };
      }
      let linhas = (tabelas[tabela] ?? []).filter((l) => predicados.every((p) => p(l)));
      if (ordem.length > 0) {
        linhas = [...linhas].sort((a, b) => {
          for (const { coluna, ascending, nullsFirst } of ordem) {
            const va = a[coluna] ?? null;
            const vb = b[coluna] ?? null;
            if (va === vb) continue;
            if (va === null) return nullsFirst ? -1 : 1;
            if (vb === null) return nullsFirst ? 1 : -1;
            return ascending ? comparar(va, vb) : -comparar(va, vb);
          }
          return 0;
        });
      }
      const de = pedido.de ?? 0;
      let quantas = pedido.ate !== null ? pedido.ate - de + 1 : TETO_DO_SERVIDOR;
      if (limite !== null) quantas = Math.min(quantas, limite);
      const data = linhas.slice(de, de + Math.min(quantas, TETO_DO_SERVIDOR));
      pedido.devolvidas = data.length;
      return { data, error: null };
    }

    return consulta;
  }

  return { cliente: { from }, pedidos };
}

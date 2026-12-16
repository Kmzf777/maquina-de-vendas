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
 * `select(cols, { count: "exact", head: true })` devolve só a contagem (sem teto, como no servidor).
 * `or(...)` é registrado e NÃO filtra. Escrita: `insert`, `upsert` (com `ignoreDuplicates`) e
 * `update`, o bastante para a gravação dos destinatários. `rpc(nome, args)` chama a função dada
 * em `opcoes.rpcs` e também corta o retorno em 1.000 linhas.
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
  /** "select" (padrão), "insert", "upsert", "update" ou "rpc". */
  operacao: string;
  /** Linhas enviadas num insert/upsert. */
  enviadas: number;
}

export interface OpcoesDoFalso {
  /** Chamado antes de responder; devolver uma resposta substitui a do banco (ex.: simular erro). */
  interceptar?: (pedido: Pedido) => Resposta | undefined;
  /** Funções do banco: nome → implementação (recebe os argumentos, devolve as linhas). */
  rpcs?: Record<string, (args: Record<string, unknown>) => Linha[]>;
}

function comparar(a: unknown, b: unknown): number {
  if (a === b) return 0;
  return (a as string | number) < (b as string | number) ? -1 : 1;
}

export function postgrestFalso(tabelas: Record<string, Linha[]>, opcoes: OpcoesDoFalso = {}) {
  const pedidos: Pedido[] = [];

  function from(tabela: string) {
    const pedido: Pedido = {
      tabela, de: null, ate: null, ordem: [], filtros: [], devolvidas: 0, operacao: "select", enviadas: 0,
    };
    let soContagem = false;
    let escrita: { linhas: Linha[]; conflito: string[] | null } | null = null;
    let atualizacao: Linha | null = null;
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
      select(_colunas?: string, o?: { count?: string; head?: boolean }) {
        if (o?.head) soContagem = true;
        return consulta;
      },
      or(expressao: string) {
        pedido.filtros.push(["or", "", expressao]);
        return consulta;
      },
      insert(linhas: Linha | Linha[]) {
        pedido.operacao = "insert";
        escrita = { linhas: Array.isArray(linhas) ? linhas : [linhas], conflito: null };
        pedido.enviadas = escrita.linhas.length;
        return consulta;
      },
      upsert(linhas: Linha | Linha[], o?: { onConflict?: string; ignoreDuplicates?: boolean }) {
        if (!o?.ignoreDuplicates || !o.onConflict) throw new Error("postgrestFalso: upsert só com ignoreDuplicates");
        pedido.operacao = "upsert";
        escrita = {
          linhas: Array.isArray(linhas) ? linhas : [linhas],
          conflito: o.onConflict.split(",").map((c) => c.trim()),
        };
        pedido.enviadas = escrita.linhas.length;
        return consulta;
      },
      update(valores: Linha) {
        pedido.operacao = "update";
        atualizacao = valores;
        return consulta;
      },
      eq: (c: string, v: unknown) => filtro("eq", c, v, (l) => l[c] === v),
      neq: (c: string, v: unknown) => filtro("neq", c, v, (l) => l[c] !== v),
      gt: (c: string, v: unknown) => filtro("gt", c, v, (l) => l[c] != null && comparar(l[c], v) > 0),
      gte: (c: string, v: unknown) => filtro("gte", c, v, (l) => l[c] != null && comparar(l[c], v) >= 0),
      lte: (c: string, v: unknown) => filtro("lte", c, v, (l) => l[c] != null && comparar(l[c], v) <= 0),
      is: (c: string, v: unknown) => filtro("is", c, v, (l) => (l[c] ?? null) === v),
      // `like` do PostgREST: `%` = qualquer sequência, `_` = um caractere.
      like: (c: string, padrao: string) => {
        const re = new RegExp(
          "^" + padrao.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/%/g, ".*").replace(/_/g, ".") + "$",
        );
        return filtro("like", c, padrao, (l) => typeof l[c] === "string" && re.test(l[c] as string));
      },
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
      if (escrita) {
        const tabelaViva = (tabelas[tabela] ??= []);
        const novas: Linha[] = [];
        for (const linha of escrita.linhas) {
          const { conflito } = escrita;
          const repetida = conflito
            ? tabelaViva.some((l) => conflito.every((c) => l[c] === linha[c]))
            : false;
          if (repetida) continue;
          const nova = { id: `${tabela}-novo-${tabelaViva.length}`, ...linha };
          tabelaViva.push(nova);
          novas.push(nova);
        }
        pedido.devolvidas = novas.length;
        return { data: novas, error: null };
      }
      if (atualizacao) {
        const alvo = (tabelas[tabela] ?? []).filter((l) => predicados.every((p) => p(l)));
        for (const l of alvo) Object.assign(l, atualizacao);
        return { data: alvo, error: null };
      }
      if (soContagem) {
        const n = (tabelas[tabela] ?? []).filter((l) => predicados.every((p) => p(l))).length;
        return { data: null, error: null, count: n };
      }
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

  function rpc(nome: string, args: Record<string, unknown> = {}) {
    const pedido: Pedido = {
      tabela: `rpc:${nome}`, de: null, ate: null, ordem: [], filtros: [["args", "", args]],
      devolvidas: 0, operacao: "rpc", enviadas: 0,
    };
    return {
      then<R1 = Resposta, R2 = never>(
        resolver?: ((r: Resposta) => R1 | PromiseLike<R1>) | null,
        rejeitar?: ((motivo: unknown) => R2 | PromiseLike<R2>) | null,
      ): Promise<R1 | R2> {
        pedidos.push(pedido);
        const forcada = opcoes.interceptar?.(pedido);
        const funcao = opcoes.rpcs?.[nome];
        let resposta: Resposta;
        if (forcada) resposta = forcada;
        else if (!funcao) resposta = { data: null, error: { message: `function ${nome} does not exist` } };
        else {
          const data = funcao(args).slice(0, TETO_DO_SERVIDOR);
          pedido.devolvidas = data.length;
          resposta = { data, error: null };
        }
        return Promise.resolve(resposta).then(resolver, rejeitar);
      },
    };
  }

  return { cliente: { from, rpc }, pedidos };
}

import type { ResumoPerda } from "@/lib/pesquisas";
import { AvisoPoucas, Barras, cartao, Lista, Numero, pct, titulo, Vazio } from "@/components/pesquisas/partes";

/**
 * Pesquisa de perda (S17). O mesmo bloco em /pesquisas (com as listas de quem chamar) e na aba
 * do /trafego (H67, "10 B": só os números, porque a tela é do administrador).
 */
export function PerdaResumo({ perda, comListas = false }: { perda: ResumoPerda; comListas?: boolean }) {
  return (
    <>
      <section aria-label="Pesquisa de perda" className={cartao}>
        <h2 className={titulo}>Pesquisa de perda</h2>
        {perda.enviadas === 0 ? (
          <Vazio />
        ) : (
          <>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              <Numero rotulo="enviadas" valor={perda.enviadas} />
              <Numero rotulo="respondidas" valor={perda.respondidas} />
              <Numero rotulo="taxa de resposta" valor={pct(perda.taxa_resposta)} />
              <Numero rotulo="pediram para sair" valor={perda.sairam} />
              <Numero rotulo="sem resposta (7 dias)" valor={perda.sem_resposta} />
            </div>
            {perda.saida_alta && (
              <p className="mt-3 text-[13px] px-2 py-1.5 rounded-[4px] bg-[#fdecec] text-[#c41c1c]">
                Saída acima de 2% dos enviados ({pct(perda.taxa_saida)}): sinal de parar a pesquisa.
              </p>
            )}
            {perda.motivos.length > 0 && (
              <div className="mt-4">
                <h3 className="text-[13px] text-[#111111] mb-2">Motivos</h3>
                <Barras itens={perda.motivos.map((m) => ({ chave: m.code, rotulo: m.label, n: m.n }))} />
              </div>
            )}
            {perda.concorrentes.length > 0 && (
              <p className="mt-3 text-[13px] text-[#313130]">
                Marcas citadas: {perda.concorrentes.map((c) => `${c.nome} (${c.n})`).join(", ")}
              </p>
            )}
            {perda.poucas && <AvisoPoucas />}
          </>
        )}
      </section>
      {comListas && (
        <section aria-label="Quem chamar" className={`${cartao} grid gap-4 md:grid-cols-2`}>
          <Lista nome="Querem comprar" itens={perda.querem_comprar} vazio="Ninguém por enquanto." />
          <Lista nome="Recontato automático (joao_recontato)" itens={perda.chamar_em} vazio="Nenhuma data pedida." />
        </section>
      )}
    </>
  );
}

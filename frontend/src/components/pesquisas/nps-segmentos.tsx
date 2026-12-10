import type { NpsPorSegmento, ResumoNps, SegmentoNps } from "@/lib/pesquisas";
import { AvisoPoucas, cartao, Lista, Numero, titulo, Vazio } from "@/components/pesquisas/partes";

/**
 * Os dois NPS pós-venda (S17, H59/H60): atacado e private label, cada um no seu bloco.
 * Feito para a aba NPS do /trafego (H57), que entra depois de a aba "Por coorte" (S15) subir.
 */

const ROTULO: Record<SegmentoNps, string> = { atacado: "atacado", private_label: "private label" };
const QUANDO: Record<SegmentoNps, string> = {
  atacado: "Sai pela Valéria 14 dias depois da primeira compra.",
  private_label: "Sai pela Valéria 45 dias depois da primeira compra (embalagem, produção e entrega).",
};

function Bloco({ segmento, r }: { segmento: SegmentoNps; r: ResumoNps }) {
  const nome = `NPS ${ROTULO[segmento]}`;
  return (
    <section aria-label={nome} className={cartao}>
      <h2 className={titulo}>{nome}</h2>
      <p className="text-[12px] text-[#7b7b78] -mt-2 mb-3">{QUANDO[segmento]}</p>
      {r.enviadas === 0 ? (
        <Vazio />
      ) : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <Numero rotulo="NPS (−100 a 100)" valor={r.nps ?? "—"} />
            <Numero rotulo="nota média" valor={r.media === null ? "—" : r.media.toFixed(1).replace(".", ",")} />
            <Numero rotulo="respostas" valor={`${r.respondidas} de ${r.enviadas}`} />
            <Numero rotulo="promotores (9–10)" valor={r.promotores} />
            <Numero rotulo="detratores (0–6)" valor={r.detratores} />
          </div>
          <div className="mt-4">
            <Lista nome={`Notas de 0 a 6 (${ROTULO[segmento]})`} itens={r.notas_baixas} vazio="Nenhuma nota baixa." />
          </div>
          {r.poucas && <AvisoPoucas />}
        </>
      )}
    </section>
  );
}

export function NpsPorSegmento({ nps }: { nps: NpsPorSegmento }) {
  return (
    <div className="flex flex-col gap-4">
      <Bloco segmento="atacado" r={nps.atacado} />
      <Bloco segmento="private_label" r={nps.private_label} />
    </div>
  );
}

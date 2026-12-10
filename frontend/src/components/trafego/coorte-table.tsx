"use client";

// /trafego por coorte (S15, decisões A5 e H43). Tabela própria: a tabela por campanha de hoje
// (campaign-report-table) não muda. Cada campanha abre, com um toque, nas linhas do segmento.
import { Fragment, useState } from "react";
import { TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { CHANNEL_STYLES } from "@/components/trafego/campaign-report-table";
import {
  avisoGasto, faixaDaCoorte, segmentosDaLinha,
  type CoorteCabecalho, type CoorteLinha, type CoorteNumeros, type CoorteTotal,
} from "@/lib/traffic-coorte";

const fmtBRL = (v: number) => `R$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const fmtInt = (v: number) => v.toLocaleString("pt-BR");
const fmtRoas = (v: number | null | undefined) =>
  (v == null ? "—" : `${v.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 2 })}x`);
const clientesE = (n: number, valor: number) => (n > 0 ? `${fmtInt(n)} · ${fmtBRL(valor)}` : "—");

const TH = "sticky top-0 z-20 bg-white border-b border-[#dedbd6] text-[11px] font-medium uppercase tracking-[0.6px] text-[#7b7b78]";
const NUM = "text-right text-[14px] text-[#111111] tabular-nums whitespace-nowrap";
const NUM_SUAVE = "text-right text-[14px] text-[#7b7b78] tabular-nums whitespace-nowrap";

function ChannelBadge({ channel }: { channel: string }) {
  const style = CHANNEL_STYLES[channel] ?? CHANNEL_STYLES["Sem rastreio"];
  return (
    <span className={`inline-flex items-center text-[11px] font-medium px-2 py-0.5 rounded-[4px] border whitespace-nowrap ${style}`}>
      {channel}
    </span>
  );
}

/** Leads → retorno. `investimento` ausente (segmento): gasto e retorno saem "—", porque o gasto
 *  é da campanha inteira, não do segmento. */
function Numeros({ n, investimento, roas, roasSemMaior, peso = "" }: {
  n: CoorteNumeros; investimento?: number; roas?: number | null; roasSemMaior?: number | null; peso?: string;
}) {
  return (
    <>
      <TableCell className={`${NUM} ${peso}`}>{fmtInt(n.leads)}</TableCell>
      <TableCell className={`${NUM_SUAVE} ${peso}`}>{fmtInt(n.repasse)}</TableCell>
      <TableCell className={`${NUM_SUAVE} ${peso}`}>{fmtInt(n.orcamento)}</TableCell>
      <TableCell className={`${NUM} ${peso}`}><span data-testid="kit">{clientesE(n.compradores_kit, n.receita_kit)}</span></TableCell>
      <TableCell className={`${NUM} ${peso}`}>
        <span data-testid="pedido">{clientesE(n.compradores_pedido, n.receita_pedido)}</span>
        {n.compradores_sem_tipo > 0 && (
          <span data-testid="sem-tipo" className="block text-[12px] text-[#a35c00]"
            title="Venda lançada à mão sem kit/pedido marcado. Conta na receita.">
            {`+${fmtInt(n.compradores_sem_tipo)} sem tipo · ${fmtBRL(n.receita_sem_tipo)}`}
          </span>
        )}
      </TableCell>
      <TableCell className={`${NUM_SUAVE} ${peso}`}><span data-testid="recompra">{n.receita_recompra > 0 ? fmtBRL(n.receita_recompra) : "—"}</span></TableCell>
      <TableCell className={`${NUM} ${peso}`}><span data-testid="receita">{fmtBRL(n.receita)}</span></TableCell>
      <TableCell className={`${NUM} ${peso}`}><span data-testid="investimento">{investimento ? fmtBRL(investimento) : "—"}</span></TableCell>
      <TableCell className={`${NUM} ${peso}`}><span data-testid="roas">{fmtRoas(roas)}</span></TableCell>
      <TableCell className={`${NUM_SUAVE} ${peso}`}><span data-testid="roas-sem-maior">{fmtRoas(roasSemMaior)}</span></TableCell>
    </>
  );
}

export function CoorteTable({ rows, total, subtotals = {}, coorte }: {
  rows: CoorteLinha[];
  total?: CoorteTotal;
  subtotals?: Record<string, CoorteTotal>;
  coorte: CoorteCabecalho;
}) {
  const [abertas, setAbertas] = useState<Record<string, boolean>>({});
  const aviso = avisoGasto(coorte);
  const alternar = (k: string) => setAbertas((a) => ({ ...a, [k]: !a[k] }));

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="px-4 py-3 border-b border-[#dedbd6] flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="faixa-coorte" className="text-[13px] text-[#111111]">{faixaDaCoorte(coorte)}</span>
          {coorte.cedo_para_julgar && (
            <span data-testid="selo-cedo"
              title="Pedido de marca própria leva até 60 dias. Antes disso a coorte ainda vai crescer."
              className="inline-flex text-[11px] font-medium px-2 py-0.5 rounded-[4px] border border-[#ffb020]/40 bg-[#ffb020]/10 text-[#a35c00]">
              Cedo para julgar por venda
            </span>
          )}
        </div>
        <span className="text-[12px] leading-[1.45] text-[#7b7b78]">
          Fora da conta: venda cancelada, venda lançada à mão que repete um pedido do Bling e cliente antigo.
          Retorno = receita da coorte ÷ gasto da campanha no período.
        </span>
        {aviso && <span data-testid="aviso-gasto" className="text-[12px] text-[#a35c00]">{aviso}</span>}
      </div>
      {rows.length === 0 ? (
        <p className="text-[14px] text-[#7b7b78] py-8 text-center">Nenhuma campanha no período.</p>
      ) : (
        <div className="flex-1 min-h-0 overflow-auto">
          <table className="w-full caption-bottom text-sm">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className={TH}>Canal</TableHead>
                <TableHead className={TH}>Campanha</TableHead>
                <TableHead className={`${TH} text-right`}>Leads</TableHead>
                <TableHead className={`${TH} text-right`}>Repasse</TableHead>
                <TableHead className={`${TH} text-right`}>Orçamento</TableHead>
                <TableHead className={`${TH} text-right`} title="Clientes que compraram kit · receita do kit">Kit</TableHead>
                <TableHead className={`${TH} text-right`} title="Clientes com pedido · receita do pedido">Pedido</TableHead>
                <TableHead className={`${TH} text-right`} title="Receita das compras depois da primeira, dentro da janela">Recompra</TableHead>
                <TableHead className={`${TH} text-right`}>Receita</TableHead>
                <TableHead className={`${TH} text-right`}>Investimento</TableHead>
                <TableHead className={`${TH} text-right`}>Retorno</TableHead>
                <TableHead className={`${TH} text-right`} title="Retorno tirando a maior venda da campanha">Sem o maior pedido</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r, i) => {
                const chave = `${r.channel}|${r.campaign}`;
                const segs = segmentosDaLinha(r);
                const aberta = !!abertas[chave];
                const fimDoCanal = i === rows.length - 1 || rows[i + 1].channel !== r.channel;
                const sub = subtotals[r.channel];
                return (
                  <Fragment key={`${chave}-${i}`}>
                    <TableRow className="border-[#dedbd6] hover:bg-[#faf9f6]">
                      <TableCell><ChannelBadge channel={r.channel} /></TableCell>
                      <TableCell className="text-[14px] max-w-[280px]">
                        <div className="flex items-start gap-1.5">
                          {segs.length > 0 ? (
                            <button type="button" aria-expanded={aberta}
                              aria-label={`Abrir segmentos de ${r.campaign}`}
                              onClick={() => alternar(chave)}
                              className="mt-[1px] w-5 h-5 flex-shrink-0 inline-flex items-center justify-center rounded-[4px] border border-[#dedbd6] text-[#7b7b78] hover:text-[#111111]">
                              <svg className={`w-3 h-3 transition-transform ${aberta ? "rotate-90" : ""}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2}><path strokeLinecap="round" strokeLinejoin="round" d="m9 5 7 7-7 7" /></svg>
                            </button>
                          ) : <span className="w-5 flex-shrink-0" />}
                          <div className="min-w-0">
                            <div title={r.campaign} className={`truncate ${r.campaign.startsWith("(não atribuído)") ? "text-[#7b7b78] italic" : "text-[#111111] font-medium"}`}>
                              {r.campaign}
                            </div>
                            {r.clientes_antigos > 0 && (
                              <div className="text-[12px] text-[#7b7b78]">{`+${fmtInt(r.clientes_antigos)} já eram clientes (fora da conta)`}</div>
                            )}
                          </div>
                        </div>
                      </TableCell>
                      <Numeros n={r} investimento={r.investimento} roas={r.roas} roasSemMaior={r.roas_sem_maior_pedido} />
                    </TableRow>
                    {aberta && segs.map((s) => (
                      <TableRow key={`${chave}-${s.value}`} className="bg-[#faf9f6]/60 border-[#dedbd6] hover:bg-[#faf9f6]">
                        <TableCell />
                        <TableCell className="text-[13px] text-[#7b7b78] pl-10">{s.label}</TableCell>
                        <Numeros n={s.numeros} />
                      </TableRow>
                    ))}
                    {fimDoCanal && sub && (
                      <TableRow className="bg-[#faf9f6] border-[#dedbd6] hover:bg-[#faf9f6]">
                        <TableCell colSpan={2} className="text-[12px] font-medium text-[#7b7b78]">Subtotal · {r.channel}</TableCell>
                        <Numeros n={sub} investimento={sub.investimento} roas={sub.roas} roasSemMaior={sub.roas_sem_maior_pedido} peso="font-medium" />
                      </TableRow>
                    )}
                  </Fragment>
                );
              })}
            </TableBody>
            {total && (
              <TableFooter className="bg-[#faf9f6] border-t border-[#dedbd6]">
                <TableRow className="hover:bg-transparent">
                  <TableCell className="text-[13px] font-medium uppercase tracking-[0.6px] text-[#7b7b78]" colSpan={2}>Total</TableCell>
                  <Numeros n={total} investimento={total.investimento} roas={total.roas} roasSemMaior={total.roas_sem_maior_pedido} peso="font-medium" />
                </TableRow>
              </TableFooter>
            )}
          </table>
        </div>
      )}
    </div>
  );
}

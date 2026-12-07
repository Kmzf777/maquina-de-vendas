import { describe, expect, it } from "vitest";
import {
  avaliarCliente, cicloDoCliente, diasEntreDatas, grupoDoCliente, hojeEmSaoPaulo, montarAlertas,
  CICLO_MINIMO_DIAS, CICLO_PADRAO, type LinhaCiclo,
} from "@/lib/alerta-ciclo";

/**
 * Alerta de ciclo (decisões 34, 35, N21, N44, A4 e H50). O que este arquivo prova:
 *  - quem entra: recorrente (3+ pedidos), private label e Praça da Moça; atacado com 1 ou 2
 *    pedidos é da régua automática e NUNCA gera alerta (não pode duplicar);
 *  - o ciclo: mediana dos intervalos entre dias de pedido do cliente; com 1 dia só, o do segmento (H55);
 *  - cliente dentro do ciclo não gera alerta; além do ciclo gera UM só;
 *  - o alerta some sozinho com pedido novo, com contato do João, com "adiar" e com "perdido";
 *  - o João vê todos os abertos de uma vez, os de maior valor primeiro (H54).
 */

const HOJE = "2026-12-07";

/** `n` dias antes de HOJE, como 'AAAA-MM-DD'. */
function antes(n: number): string {
  const t = Date.UTC(2026, 11, 7) - n * 86_400_000;
  return new Date(t).toISOString().slice(0, 10);
}

function linha(p: Partial<LinhaCiclo> = {}): LinhaCiclo {
  return {
    lead_id: "lead-1", nome: "Carlos", empresa: "Empório", telefone: "5534988887777",
    segmento: "atacado", eh_pdm: false, opt_out: false,
    n_pedidos: 4, dias_pedido: [antes(130), antes(90), antes(50), antes(10)],
    valor_12m: 5000, card_id: "deal-1", card_funil: "atacado",
    ultimo_contato_em: null, adiar_ate: null, perdido_em: null,
    ...p,
  };
}

describe("hojeEmSaoPaulo / diasEntreDatas", () => {
  it("usa o dia de Brasília, não o UTC", () => {
    // 07/12 02h UTC = 06/12 23h em Brasília.
    expect(hojeEmSaoPaulo(new Date("2026-12-07T02:00:00Z"))).toBe("2026-12-06");
    expect(hojeEmSaoPaulo(new Date("2026-12-07T15:00:00Z"))).toBe("2026-12-07");
  });
  it("conta dias corridos entre datas", () => {
    expect(diasEntreDatas("2026-11-30", "2026-12-07")).toBe(7);
    expect(diasEntreDatas("2026-12-07", "2026-12-07")).toBe(0);
  });
});

describe("grupoDoCliente: quem é do alerta e quem é da régua", () => {
  it("3 ou mais pedidos = recorrente, mesmo de atacado", () => {
    expect(grupoDoCliente(linha({ n_pedidos: 3 }))).toBe("recorrente");
  });
  it("atacado com 1 ou 2 pedidos é da régua automática (45/75/105): fora do alerta", () => {
    expect(grupoDoCliente(linha({ n_pedidos: 2, dias_pedido: [antes(80), antes(50)] }))).toBeNull();
    expect(grupoDoCliente(linha({ n_pedidos: 1, dias_pedido: [antes(50)] }))).toBeNull();
  });
  it("private label com 1 pedido é do alerta (pelo segmento ou pelo funil de Reposição PL)", () => {
    expect(grupoDoCliente(linha({ n_pedidos: 1, segmento: "private_label" }))).toBe("private_label");
    expect(grupoDoCliente(linha({ n_pedidos: 1, segmento: null, card_funil: "private_label" }))).toBe("private_label");
  });
  it("Praça da Moça é do alerta com qualquer número de pedidos, mesmo gravada como atacado", () => {
    expect(grupoDoCliente(linha({ n_pedidos: 1, eh_pdm: true, segmento: "atacado" }))).toBe("praca_da_moca");
    expect(grupoDoCliente(linha({ n_pedidos: 6, eh_pdm: true }))).toBe("praca_da_moca");
  });
  it("sem pedido (só kit) não entra", () => {
    expect(grupoDoCliente(linha({ n_pedidos: 0, dias_pedido: [] }))).toBeNull();
  });
});

describe("cicloDoCliente", () => {
  it("mediana dos intervalos entre os dias de pedido (ciclo próprio)", () => {
    // intervalos 40, 40, 40
    expect(cicloDoCliente(linha())).toEqual({ dias: 40, proprio: true });
    // intervalos 10, 30, 90 → mediana 30
    const dias = ["2026-01-01", "2026-01-11", "2026-02-10", "2026-05-11"];
    expect(cicloDoCliente(linha({ dias_pedido: dias }))).toEqual({ dias: 30, proprio: true });
  });
  it("número par de intervalos: média dos dois do meio, arredondada", () => {
    // intervalos 20 e 41 → 30,5 → 31
    expect(cicloDoCliente(linha({ dias_pedido: ["2026-01-01", "2026-01-21", "2026-03-03"] })).dias).toBe(31);
  });
  it("a ordem das datas que chegam não importa", () => {
    const d = [antes(10), antes(130), antes(50), antes(90)];
    expect(cicloDoCliente(linha({ dias_pedido: d })).dias).toBe(40);
  });
  it("H55: 2 dias de pedido já dão ciclo do próprio cliente (o único intervalo)", () => {
    expect(cicloDoCliente(linha({ eh_pdm: true, segmento: "atacado", n_pedidos: 2, dias_pedido: [antes(80), antes(5)] })))
      .toEqual({ dias: 75, proprio: true });
    expect(cicloDoCliente(linha({ segmento: "private_label", n_pedidos: 2, dias_pedido: [antes(50), antes(20)] })))
      .toEqual({ dias: 30, proprio: true });
    // 3 vendas em 2 dias: recorrente pela régua, ciclo pelo intervalo entre os 2 dias
    expect(cicloDoCliente(linha({ n_pedidos: 3, dias_pedido: [antes(60), antes(5)] })))
      .toEqual({ dias: 55, proprio: true });
  });
  it("H55: só 1 dia de pedido usa o ciclo do segmento (private label 36, atacado 42)", () => {
    expect(cicloDoCliente(linha({ segmento: "private_label", n_pedidos: 1, dias_pedido: [antes(5)] })))
      .toEqual({ dias: CICLO_PADRAO.private_label, proprio: false });
    expect(cicloDoCliente(linha({ eh_pdm: true, n_pedidos: 1, dias_pedido: [antes(5)] })))
      .toEqual({ dias: CICLO_PADRAO.private_label, proprio: false });
    // 3 vendas no mesmo dia: sem intervalo nenhum
    expect(cicloDoCliente(linha({ n_pedidos: 3, dias_pedido: [antes(5)] })))
      .toEqual({ dias: CICLO_PADRAO.atacado, proprio: false });
  });
  it("ciclo nunca abaixo do mínimo (pedidos colados não viram alerta toda semana)", () => {
    const d = ["2026-11-01", "2026-11-04", "2026-11-08", "2026-11-12"];
    expect(cicloDoCliente(linha({ dias_pedido: d })).dias).toBe(CICLO_MINIMO_DIAS);
  });
});

describe("avaliarCliente", () => {
  // ciclo 40 → folga max(7, 8) = 8 → avisa a partir de 49 dias; janela até min(120, 180) = 120.
  it("dentro do ciclo (mais a folga) não gera alerta", () => {
    const item = avaliarCliente(linha({ dias_pedido: [antes(150), antes(110), antes(70), antes(48)] }), HOJE);
    expect(item?.estado).toBe("no_ciclo");
  });
  it("passou do ciclo e da folga: alerta aberto, com os dias de atraso", () => {
    const item = avaliarCliente(linha({ dias_pedido: [antes(169), antes(129), antes(89), antes(49)] }), HOJE);
    expect(item?.estado).toBe("aberto");
    expect(item?.ciclo_dias).toBe(40);
    expect(item?.dias_sem_pedido).toBe(49);
    expect(item?.dias_de_atraso).toBe(9);
    expect(item?.avisa_em).toBe(HOJE); // 1º dia além de ciclo + folga: último pedido + 49
  });
  it("atacado com 1 ou 2 pedidos devolve null (é da régua)", () => {
    expect(avaliarCliente(linha({ n_pedidos: 2, dias_pedido: [antes(200), antes(100)] }), HOJE)).toBeNull();
  });
  it("além de 3 ciclos (ou 180 dias) é cliente parado: sai do alerta", () => {
    const item = avaliarCliente(linha({ dias_pedido: [antes(241), antes(201), antes(161), antes(121)] }), HOJE);
    expect(item?.estado).toBe("parado");
    const longo = avaliarCliente(linha({ dias_pedido: ["2025-01-01", "2025-04-01", "2025-07-01", "2025-09-29"] }), HOJE);
    // ciclo ~90, 3 ciclos = 270, mas o teto é 180 dias
    expect(longo?.estado).toBe("parado");
  });
  it("pedido novo apaga o alerta sozinho (o relógio volta a contar do último pedido)", () => {
    const atrasado = linha({ dias_pedido: [antes(169), antes(129), antes(89), antes(60)] });
    expect(avaliarCliente(atrasado, HOJE)?.estado).toBe("aberto");
    const comprou = { ...atrasado, n_pedidos: 5, dias_pedido: [...atrasado.dias_pedido, antes(1)] };
    expect(avaliarCliente(comprou, HOJE)?.estado).toBe("no_ciclo");
  });
  it("contato do João depois do vencimento apaga o alerta por um ciclo (entre 14 e 30 dias)", () => {
    const base = { dias_pedido: [antes(169), antes(129), antes(89), antes(60)] };
    // vence em último + 40 = antes(20); contato há 5 dias → contatado
    const item = avaliarCliente(linha({ ...base, ultimo_contato_em: `${antes(5)}T13:00:00Z` }), HOJE);
    expect(item?.estado).toBe("contatado");
    expect(item?.volta_em).toBe(antes(5 - 30)); // ciclo 40 → silêncio de 30 dias
  });
  it("contato antigo (antes do vencimento) não apaga o alerta", () => {
    const item = avaliarCliente(linha({
      dias_pedido: [antes(169), antes(129), antes(89), antes(60)],
      ultimo_contato_em: `${antes(45)}T13:00:00Z`,
    }), HOJE);
    expect(item?.estado).toBe("aberto");
  });
  it("passado o silêncio do contato, sem pedido, o alerta volta", () => {
    const item = avaliarCliente(linha({
      dias_pedido: [antes(169), antes(129), antes(89), antes(80)],
      ultimo_contato_em: `${antes(35)}T13:00:00Z`,
    }), HOJE);
    expect(item?.estado).toBe("aberto");
  });
  it("adiado até uma data futura fica fora; no dia, volta", () => {
    const base = { dias_pedido: [antes(169), antes(129), antes(89), antes(60)] };
    expect(avaliarCliente(linha({ ...base, adiar_ate: antes(-3) }), HOJE)?.estado).toBe("adiado");
    expect(avaliarCliente(linha({ ...base, adiar_ate: HOJE }), HOJE)?.estado).toBe("aberto");
  });
  it("marcado como perdido depois do último pedido fica fora até comprar de novo", () => {
    const base = { dias_pedido: [antes(169), antes(129), antes(89), antes(60)] };
    expect(avaliarCliente(linha({ ...base, perdido_em: `${antes(2)}T13:00:00Z` }), HOJE)?.estado).toBe("perdido");
    // perdido ANTES do último pedido não vale mais
    expect(avaliarCliente(linha({ ...base, perdido_em: `${antes(70)}T13:00:00Z` }), HOJE)?.estado).toBe("aberto");
  });
  it("private label com 1 pedido usa 36 dias: avisa aos 44", () => {
    const pl = linha({ segmento: "private_label", n_pedidos: 1, dias_pedido: [antes(44)] });
    expect(avaliarCliente(pl, HOJE)?.estado).toBe("aberto");
    expect(avaliarCliente({ ...pl, dias_pedido: [antes(43)] }, HOJE)?.estado).toBe("no_ciclo");
  });
  it("pediu para parar no WhatsApp: continua no alerta, mas só por telefone", () => {
    const item = avaliarCliente(linha({ opt_out: true, dias_pedido: [antes(169), antes(129), antes(89), antes(60)] }), HOJE);
    expect(item?.estado).toBe("aberto");
    expect(item?.so_telefone).toBe(true);
  });
});

describe("montarAlertas", () => {
  const atrasado = (id: string, valor: number, ultimo = 60) => linha({
    lead_id: id, valor_12m: valor, dias_pedido: [antes(ultimo + 120), antes(ultimo + 80), antes(ultimo + 40), antes(ultimo)],
  });

  it("um alerta só por cliente, mesmo com a linha repetida", () => {
    const r = montarAlertas([atrasado("a", 100), atrasado("a", 100)], new Date(`${HOJE}T15:00:00Z`));
    expect(r.abertos.map((i) => i.lead_id)).toEqual(["a"]);
  });
  it("ordem: maior valor em 12 meses primeiro; empate, mais atrasado primeiro", () => {
    const r = montarAlertas(
      [atrasado("pouco", 100), atrasado("muito", 9000), atrasado("medio-novo", 500, 50), atrasado("medio-velho", 500, 70)],
      new Date(`${HOJE}T15:00:00Z`),
    );
    expect(r.abertos.map((i) => i.lead_id)).toEqual(["muito", "medio-velho", "medio-novo", "pouco"]);
  });
  it("H54: todos os abertos de uma vez, sem teto, maior valor primeiro", () => {
    const linhas = Array.from({ length: 48 }, (_, i) => atrasado(`l${i}`, 1000 + i));
    const r = montarAlertas(linhas, new Date(`${HOJE}T15:00:00Z`));
    expect(r.abertos).toHaveLength(48);
    expect(r.abertos[0].lead_id).toBe("l47");
    expect(r.contagem.aberto).toBe(48);
  });
  it("conta cada estado e ignora quem é da régua", () => {
    const r = montarAlertas([
      atrasado("aberto", 10),
      linha({ lead_id: "regua", n_pedidos: 1, dias_pedido: [antes(80)] }),
      linha({ lead_id: "no-ciclo", dias_pedido: [antes(130), antes(90), antes(50), antes(10)] }),
    ], new Date(`${HOJE}T15:00:00Z`));
    expect(r.contagem).toMatchObject({ aberto: 1, no_ciclo: 1 });
    expect(r.total).toBe(2);
  });
});

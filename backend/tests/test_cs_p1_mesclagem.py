"""P1.1 — mesclagem dos leads `bling-*` duplicados: pareamento, gemeas e SQL.

Casos reais da call de 01/10: Jovens/Iago (celular no campo `telefone` do Bling), Serginho
(celular antigo sem o 9), ambiguo (celular e documento apontando para leads diferentes).
"""
import importlib.util
from pathlib import Path

import re

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "bling" / "mesclar_leads_duplicados.py"
_spec = importlib.util.spec_from_file_location("mesclar_leads_duplicados", SCRIPT)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)

DUP = "8b915450-bf36-4bd6-be1b-fde35858f9ed"
HIAGO = "eb8ffb98-fbb2-4847-997c-89b7a0c04ac7"
OUTRO = "11111111-1111-1111-1111-111111111111"


def _cand(id_=DUP, **contato):
    base = {"account": "secundaria", "id": 18410375514, "nome": "Jovens Com Uma Missao",
            "doc_digits": None, "telefone_e164": None, "celular_e164": None}
    return {"id": id_, "phone": "bling-18410375514", "name": "Jovens",
            "contatos": [{**base, **contato}]}


def test_chaves_iguais_as_do_modulo_de_contatos():
    from app.bling.contacts import _chaves_de_celular
    casos = [
        {"telefone_e164": "5543999565650", "celular_e164": None},
        {"telefone_e164": "556697222209", "celular_e164": None},
        {"telefone_e164": "554332221111", "celular_e164": None},
        {"telefone_e164": None, "celular_e164": "554332221111"},
        {"telefone_e164": "5511987654321", "celular_e164": "5511912345678"},
        {"telefone_e164": None, "celular_e164": None},
    ]
    for c in casos:
        assert m.chaves_de_celular(c) == _chaves_de_celular(c), c


def test_jovens_iago_celular_no_campo_telefone_pareia():
    r = m.parear([_cand(telefone_e164="5543999565650", doc_digits="06132231000135")],
                 [{"id": HIAGO, "phone": "5543999565650", "name": "Hiago Angelucci", "cnpj": None}])
    assert [(p["duplicado"], p["sobrevivente"]) for p in r["pares"]] == [(DUP, HIAGO)]
    assert "celular:5543999565650" in r["pares"][0]["motivo"]
    assert r["ambiguos"] == [] and r["orfaos"] == []


def test_serginho_celular_antigo_sem_o_9_pareia():
    r = m.parear([_cand(telefone_e164="556697222209")],
                 [{"id": HIAGO, "phone": "5566997222209", "name": "Serginho Sinop", "cnpj": None}])
    assert len(r["pares"]) == 1


def test_lead_legado_sem_o_9_tambem_pareia():
    r = m.parear([_cand(celular_e164="5566997222209")],
                 [{"id": HIAGO, "phone": "556697222209", "name": "Serginho", "cnpj": None}])
    assert len(r["pares"]) == 1


def test_documento_pareia_mesmo_com_mascara_no_lead():
    r = m.parear([_cand(doc_digits="06132231000135")],
                 [{"id": HIAGO, "phone": "5543999565650", "name": "X",
                   "cnpj": "06.132.231/0001-35"}])
    assert r["pares"][0]["motivo"] == "documento:06132231000135"


def test_celular_e_documento_em_leads_diferentes_e_ambiguo():
    r = m.parear([_cand(telefone_e164="5543999565650", doc_digits="06132231000135")],
                 [{"id": HIAGO, "phone": "5543999565650", "name": "Hiago", "cnpj": None},
                  {"id": OUTRO, "phone": "5511900000000", "name": "Jocum",
                   "cnpj": "06132231000135"}])
    assert r["pares"] == []
    assert r["ambiguos"][0]["duplicado"] == DUP
    assert sorted(r["ambiguos"][0]["opcoes"]) == sorted([HIAGO, OUTRO])


def test_sem_achado_e_orfao_e_fixo_nao_conta():
    r = m.parear([_cand(telefone_e164="554332221111")],
                 [{"id": HIAGO, "phone": "554332221111", "name": "Fixo", "cnpj": None}])
    assert r["pares"] == [] and [o["duplicado"] for o in r["orfaos"]] == [DUP]


def test_outro_candidato_nunca_e_sobrevivente():
    outro_dup = _cand(id_=OUTRO, telefone_e164="5543999565650")
    outro_dup["phone"] = "5543999565650"
    r = m.parear([_cand(telefone_e164="5543999565650"), outro_dup],
                 [{"id": OUTRO, "phone": "5543999565650", "name": "Bling 2", "cnpj": None}])
    assert r["pares"] == []
    assert len(r["orfaos"]) == 2


def test_documento_lixo_nao_pareia():
    r = m.parear([_cand(doc_digits="00000000000")],
                 [{"id": HIAGO, "phone": "x", "name": "Lixo", "cnpj": "000.000.000-00"}])
    assert r["pares"] == []


def _venda(id_, lead, valor, origin, sold_at, status="registrada"):
    return {"id": id_, "lead_id": lead, "value": valor, "origin": origin,
            "status": status, "sold_at": sold_at}


PAR = [{"duplicado": DUP, "sobrevivente": HIAGO}]


def test_gemeas_iago_60_bling_e_60_manual():
    g = m.vendas_gemeas(PAR, [
        _venda("VB", DUP, 60, "bling", "2026-09-25T12:00:00+00:00"),
        _venda("VM", HIAGO, "60.00", "manual", "2026-09-24T15:00:00+00:00"),
    ])
    assert len(g) == 1
    assert (g[0]["venda_bling"], g[0]["venda_outra"]) == ("VB", "VM")
    assert g[0]["diferenca_horas"] == 21.0


@pytest.mark.parametrize("outra", [
    _venda("VM", HIAGO, 61, "manual", "2026-09-24T15:00:00+00:00"),
    _venda("VM", HIAGO, 60, "manual", "2026-09-23T11:00:00+00:00"),
    _venda("VM", HIAGO, 60, "manual", "2026-09-24T15:00:00+00:00", status="cancelada"),
    _venda("VM", HIAGO, 60, "bling", "2026-09-24T15:00:00+00:00"),
])
def test_nao_e_gemea(outra):
    assert m.vendas_gemeas(PAR, [_venda("VB", DUP, 60, "bling", "2026-09-25T12:00:00+00:00"),
                                 outra]) == []


def test_gemea_detectada_nos_dois_sentidos():
    g = m.vendas_gemeas(PAR, [
        _venda("VC", DUP, 90, "crm", "2026-09-23T12:00:00+00:00"),
        _venda("VB", HIAGO, 90, "bling", "2026-09-23T12:00:00+00:00"),
    ])
    assert [(x["venda_bling"], x["venda_outra"]) for x in g] == [("VB", "VC")]


def test_tabela_com_lead_id_nao_coberta_aborta():
    with pytest.raises(m.TabelaNaoCoberta) as exc:
        m.verificar_cobertura(m.TABELAS_COBERTAS | {"tabela_nova"})
    assert "tabela_nova" in str(exc.value)
    m.verificar_cobertura(set(m.TABELAS_COBERTAS))


def test_cobertura_bate_com_as_23_tabelas_de_producao():
    # 22ª: ad_conversions (20261008_ad_conversions.sql) — fila de conversões para Meta/Google.
    # 23ª: audience_sync_members (20261031_4e04_audience_sync.sql) — quem já foi enviado aos
    # públicos de anúncio. Achado em 06/12/2026, ao ensaiar a fusão num banco de rascunho: a
    # tabela existe em produção desde 31/10 e a ferramenta abortava por não conhecê-la. A
    # simulação com o usuário de leitura não acusava, porque ele não enxerga essa tabela.
    producao = {
        "ad_conversions", "audience_sync_members", "broadcast_leads", "campaign_enrollments", "campaign_execution_log", "conversations",
        "acerto_ja_chamado_20261206", "acerto_card_repetido_20261207", "conversion_events", "deals", "follow_up_jobs", "follow_up_jobs_incidente_20261003",
        "lead_bling_contacts", "lead_daily_sends", "lead_events", "lead_notes",
        "lead_qualification_scores", "lead_seller_feelings", "lead_tags", "lp_email_jobs",
        "messages", "messages_archive", "pendencias_vendedor", "pesquisa_respostas", "quotes", "sales", "token_usage",
    }
    assert m.TABELAS_COBERTAS | m.TABELAS_IGNORADAS == producao
    assert not m.TABELAS_COBERTAS & m.TABELAS_IGNORADAS


def test_snapshot_do_incidente_e_ignorado_e_nao_entra_no_sql():
    """follow_up_jobs_incidente_20261003: 1.019.539 linhas sem indice em lead_id, varrida
    por par. E foto do incidente de 03/10 (sem FK para leads), nao dado vivo."""
    snapshot = "follow_up_jobs_incidente_20261003"
    assert snapshot in m.TABELAS_IGNORADAS
    m.verificar_cobertura(m.TABELAS_COBERTAS | {snapshot})
    with pytest.raises(m.TabelaNaoCoberta):
        m.verificar_cobertura(m.TABELAS_COBERTAS | {snapshot, "outra_nova"})
    sql = m.sql_mesclar_par(DUP, HIAGO, {"sales", snapshot}, "m")
    assert snapshot not in sql
    assert snapshot not in m.q_backup({DUP}, {"sales", snapshot})


def test_sql_do_par_move_tudo_e_apaga_o_duplicado():
    sql = m.sql_mesclar_par(DUP, HIAGO, {"sales", "messages", "lead_bling_contacts"}, "celular:1")
    assert sql.startswith("begin;") and sql.rstrip().endswith("commit;")
    assert (f"update public.sales x set lead_id = '{HIAGO}' where x.lead_id = '{DUP}'"
            in sql)
    assert "delete from public.lead_bling_contacts d using public.lead_bling_contacts s" in sql
    assert "'mesclagem'" in sql and f"'mesclagem:{DUP}'" in sql
    assert f"delete from public.leads where id = '{DUP}';" in sql
    # tabela que nao existe no banco nao entra no SQL
    assert "public.deals" not in sql
    # o sobrevivente recebe cnpj/razao/fantasia/email so se vazios
    assert "coalesce(btrim(s.cnpj), '') = ''" in sql


def test_sql_recusa_id_que_nao_e_uuid():
    with pytest.raises(ValueError):
        m.sql_mesclar_par("x'; drop table leads; --", HIAGO, {"sales"}, "m")


def test_motivo_com_aspas_e_escapado():
    sql = m.sql_mesclar_par(DUP, HIAGO, set(), "nome d'agua")
    assert "nome d''agua" in sql


# ── revisao de 06/10: o lead real do Rafael recebia 14 contatos "Teste Rafael" ──────────

RAFAEL = "5ee7a58f-8c8e-4bcc-8963-9022eeaf67c7"


def _dups_com_o_mesmo_celular(n, celular="5534988861441"):
    return [_cand(id_=f"00000000-0000-0000-0000-{i:012d}", celular_e164=celular)
            for i in range(1, n + 1)]


def test_sobrevivente_com_mais_de_2_duplicados_vai_inteiro_para_ambiguos():
    r = m.parear(_dups_com_o_mesmo_celular(3),
                 [{"id": RAFAEL, "phone": "5534988861441", "name": "Rafael", "cnpj": None}])
    assert r["pares"] == []
    assert len(r["ambiguos"]) == 3
    for amb in r["ambiguos"]:
        assert amb["opcoes"] == [RAFAEL]
        assert "3 duplicados" in amb["motivo"] and "limite 2" in amb["motivo"]


def test_sobrevivente_com_2_duplicados_continua_pareando():
    r = m.parear(_dups_com_o_mesmo_celular(2),
                 [{"id": RAFAEL, "phone": "5534988861441", "name": "Rafael", "cnpj": None}])
    assert [p["sobrevivente"] for p in r["pares"]] == [RAFAEL, RAFAEL]
    assert r["ambiguos"] == []


def test_limite_por_sobrevivente_nao_afeta_os_outros_pares():
    r = m.parear(_dups_com_o_mesmo_celular(3) + [_cand(telefone_e164="5543999565650")],
                 [{"id": RAFAEL, "phone": "5534988861441", "name": "Rafael", "cnpj": None},
                  {"id": HIAGO, "phone": "5543999565650", "name": "Hiago", "cnpj": None}])
    assert [(p["duplicado"], p["sobrevivente"]) for p in r["pares"]] == [(DUP, HIAGO)]
    assert len(r["ambiguos"]) == 3


class BancoFalso:
    """Responde as consultas de `executar` e guarda o SQL de escrita (um por par)."""

    def __init__(self, candidatos, leads):
        self.candidatos, self.leads, self.escritas = candidatos, leads, []

    def linhas(self, sql):
        if sql is m.Q_TABELAS:
            return [{"table_name": "sales"}, {"table_name": "lead_bling_contacts"}]
        if sql is m.Q_COLUNAS_P0:
            return [{"column_name": c} for c in ("occurred_at", "source", "dedupe_key")]
        if sql is m.Q_CANDIDATOS:
            return self.candidatos
        if sql.startswith("select id, phone, name, cnpj from public.leads"):
            return self.leads
        return []

    def executar(self, sql):
        self.escritas.append(sql)


DUP2 = "22222222-2222-2222-2222-222222222222"
SOB2 = "33333333-3333-3333-3333-333333333333"


def _banco_dois_pares():
    dup2 = _cand(id_=DUP2, telefone_e164="5511987654321")
    return BancoFalso(
        [_cand(telefone_e164="5543999565650"), dup2],
        [{"id": HIAGO, "phone": "5543999565650", "name": "Hiago", "cnpj": None},
         {"id": SOB2, "phone": "5511987654321", "name": "Outro", "cnpj": None}])


def _pares_csv(caminho, linhas):
    import csv
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["duplicado", "duplicado_nome", "duplicado_phone",
                                          "sobrevivente", "sobrevivente_nome",
                                          "sobrevivente_phone", "motivo"])
        w.writeheader()
        for dup, sob in linhas:
            w.writerow({"duplicado": dup, "sobrevivente": sob, "motivo": "revisado"})
    return caminho


def _aplicados(db):
    return [sql.split(f"delete from public.leads where id = '")[1][:36] for sql in db.escritas]


def test_aplicar_sem_csv_revisado_aborta(tmp_path):
    db = _banco_dois_pares()
    with pytest.raises(SystemExit) as exc:
        m.executar(db, tmp_path, aplicar=True)
    assert "--pares" in str(exc.value)
    assert db.escritas == []


def test_aplicar_so_os_pares_do_csv_revisado(tmp_path):
    db = _banco_dois_pares()
    csv_ = _pares_csv(tmp_path / "revisado.csv", [(DUP2, SOB2)])
    r = m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_)
    assert _aplicados(db) == [DUP2]
    assert r["contagens"]["aplicados_ok"] == 1 and r["contagens"]["aplicados_recusados"] == 0


def test_par_do_csv_que_nao_bate_mais_e_recusado(tmp_path):
    db = _banco_dois_pares()
    # DUP2 hoje pareia com SOB2, nao com HIAGO; OUTRO nem e candidato
    csv_ = _pares_csv(tmp_path / "revisado.csv",
                      [(DUP, HIAGO), (DUP2, HIAGO), (OUTRO, SOB2)])
    r = m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_)
    assert _aplicados(db) == [DUP]
    recusados = [a for a in r["aplicados"] if a["resultado"] == "recusado"]
    assert sorted(a["duplicado"] for a in recusados) == sorted([DUP2, OUTRO])
    assert all("nao bate" in a["erro"] for a in recusados)
    assert r["contagens"]["aplicados_recusados"] == 2
    assert (tmp_path / "saida" / "aplicados.csv").read_text(encoding="utf-8").count("recusado") == 2


def test_par_do_csv_que_virou_ambiguo_e_recusado(tmp_path):
    db = BancoFalso(_dups_com_o_mesmo_celular(3),
                    [{"id": RAFAEL, "phone": "5534988861441", "name": "Rafael", "cnpj": None}])
    csv_ = _pares_csv(tmp_path / "revisado.csv",
                      [("00000000-0000-0000-0000-000000000001", RAFAEL)])
    r = m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_)
    assert db.escritas == []
    assert r["contagens"]["aplicados_recusados"] == 1


def test_csv_revisado_com_id_invalido_aborta_antes_de_escrever(tmp_path):
    db = _banco_dois_pares()
    csv_ = _pares_csv(tmp_path / "revisado.csv", [(DUP2, SOB2), ("x'; drop", HIAGO)])
    with pytest.raises(ValueError):
        m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_)
    assert db.escritas == []


def test_main_aplicar_exige_pares(capsys):
    with pytest.raises(SystemExit):
        m.main(["--psql", "psql", "--aplicar"])
    assert "--pares" in capsys.readouterr().err


def test_excluir_tira_o_par_pelo_duplicado_ou_pelo_sobrevivente(tmp_path):
    db = _banco_dois_pares()
    r = m.executar(db, tmp_path, excluir=[HIAGO])
    assert [p["duplicado"] for p in r["pares"]] == [DUP2]
    assert [e["duplicado"] for e in r["excluidos"]] == [DUP]
    assert r["contagens"]["excluidos"] == 1
    assert "excluido" in (tmp_path / "excluidos.csv").read_text(encoding="utf-8")

    r = m.executar(_banco_dois_pares(), tmp_path / "2", excluir=[DUP2])
    assert [p["duplicado"] for p in r["pares"]] == [DUP]


def test_excluido_no_csv_revisado_e_recusado(tmp_path):
    db = _banco_dois_pares()
    csv_ = _pares_csv(tmp_path / "revisado.csv", [(DUP, HIAGO), (DUP2, SOB2)])
    r = m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_, excluir=[SOB2])
    assert _aplicados(db) == [DUP]
    assert r["contagens"]["aplicados_recusados"] == 1


def test_excluir_recusa_id_invalido():
    with pytest.raises(ValueError):
        m.executar(_banco_dois_pares(), "/nao/usado", excluir=["nao-e-uuid"])


def test_main_excluir_aceita_lista_separada_por_virgula(monkeypatch):
    visto = {}

    def falso(db, saida, **kw):
        visto.update(kw)
        return {"contagens": {}}

    monkeypatch.setattr(m, "executar", falso)
    m.main(["--psql", "psql", "--saida", "/tmp/x", "--excluir", f"{HIAGO}, {SOB2}"])
    assert visto["excluir"] == [HIAGO, SOB2]


def test_sql_trava_os_dois_leads_logo_apos_o_begin():
    """Sem a trava, uma venda inserida no duplicado entre o UPDATE de sales e o DELETE do
    lead era apagada em cascata. O FOR UPDATE espera o insert concorrente (FK pega FOR KEY
    SHARE na linha do lead) ou o bloqueia ate o commit."""
    linhas = m.sql_mesclar_par(DUP, HIAGO, {"sales"}, "m").splitlines()
    assert linhas[0] == "begin;"
    assert linhas[1] == (f"select 1 from public.leads where id in ('{DUP}', '{HIAGO}')"
                         " for update;")


@pytest.mark.parametrize("limite,esperado", [(0, []), (1, [DUP]), (None, [DUP, DUP2])])
def test_limite_zero_nao_aplica_nada(tmp_path, limite, esperado):
    db = _banco_dois_pares()
    csv_ = _pares_csv(tmp_path / "revisado.csv", [(DUP, HIAGO), (DUP2, SOB2)])
    m.executar(db, tmp_path / "saida", aplicar=True, pares_csv=csv_, limite=limite)
    assert _aplicados(db) == esperado


CHAVES = {"sales": ["id"], "lead_tags": ["lead_id", "tag_id"],
          "lead_qualification_scores": ["lead_id"]}


def test_sql_registra_as_chaves_movidas_por_tabela_no_evento():
    sql = m.sql_mesclar_par(DUP, HIAGO, {"sales", "lead_tags", "lead_qualification_scores",
                                         "messages"}, "m", chaves=CHAVES)
    assert "create temp table _mesclagem_movidos" in sql and "on commit drop" in sql
    assert (f"with movidas as (update public.sales x set lead_id = '{HIAGO}'"
            f" where x.lead_id = '{DUP}' returning to_jsonb(x.id) as chave)") in sql
    assert "returning jsonb_build_object('tag_id', x.tag_id) as chave" in sql
    # PK so de lead_id ou tabela sem PK: a linha inteira (sem o lead_id) identifica
    assert sql.count("returning to_jsonb(x) - 'lead_id' as chave") == 2
    assert "'movidos', (select coalesce(jsonb_object_agg(tabela, chaves)" in sql
    # o resumo sai no stdout antes do commit, para o backup.json
    assert sql.rstrip().endswith("commit;")
    assert "select 'movidos=' ||" in sql


def test_movidos_do_stdout_do_psql():
    saida = '1\n1\nmovidos={"sales": ["b1"], "lead_tags": [{"tag_id": "t"}]}\n'
    assert m.movidos_do_stdout(saida) == {"sales": ["b1"], "lead_tags": [{"tag_id": "t"}]}
    assert m.movidos_do_stdout(None) is None
    assert m.movidos_do_stdout("1\n") is None


def test_backup_traz_as_chaves_de_todas_as_tabelas_cobertas():
    sql = m.q_backup({DUP}, {"sales", "lead_tags"}, chaves=CHAVES)
    assert "'ids_por_tabela'" not in sql  # e uma coluna, nao chave de objeto
    assert "as ids_por_tabela" in sql
    assert "'sales', (select coalesce(jsonb_agg(to_jsonb(x.id)" in sql
    assert "'lead_tags', (select coalesce(jsonb_agg(jsonb_build_object('tag_id', x.tag_id)" in sql


def test_membro_de_publico_de_anuncio_acompanha_o_lead_que_fica():
    """audience_sync_members: PK (audience_key, ident_hash); `lead_id` é só o ponteiro de quem
    originou a linha, sem unicidade. Na fusão ele passa a apontar para o lead que fica (não
    pode ficar apontando para um lead apagado)."""
    assert "audience_sync_members" in m.SO_MOVER
    chaves = {"audience_sync_members": ["audience_key", "ident_hash"]}
    sql = m.sql_mesclar_par(DUP, HIAGO, {"audience_sync_members"}, "m", chaves)
    assert re.search(r"update public\.audience_sync_members x set lead_id = '%s'\s+where x\.lead_id = '%s'" % (HIAGO, DUP), sql)
    assert "'audience_key', x.audience_key, 'ident_hash', x.ident_hash" in sql


def test_copia_de_seguranca_do_acerto_ja_chamado_nao_barra_a_fusao():
    """acerto_ja_chamado_20261206: foto dos 689 cards de "Já chamado" antes do acerto de
    06/12/2026 (E46), chaveada pelo id do card, sem FK para leads. Não é dado vivo: a fusão
    não a reescreve (a foto fica com o lead_id da época) e não pode abortar por causa dela.
    Achado em 06/12/2026: a tabela nasceu às 20h25 e a faixa 2 abortou às 20h40."""
    assert "acerto_ja_chamado_20261206" in m.TABELAS_IGNORADAS
    assert "acerto_ja_chamado_20261206" not in m.TABELAS_COBERTAS
    m.verificar_cobertura(set(m.TABELAS_COBERTAS) | {"acerto_ja_chamado_20261206"})
    # qualquer outra tabela desconhecida continua abortando
    try:
        m.verificar_cobertura(set(m.TABELAS_COBERTAS) | {"acerto_qualquer_20270101"})
    except m.TabelaNaoCoberta:
        pass
    else:
        raise AssertionError("tabela desconhecida tinha de abortar")


def test_h86_respostas_do_joao_acompanham_o_lead_que_fica():
    """H86 (Rafael, 09/12/2026, "3 A"): `pendencias_vendedor` tem FK para leads com ON DELETE
    CASCADE. Sem mover antes, apagar o duplicado apagaria as respostas do João (15 nos 42 pares
    da faixa 3: 12 de venda, 3 de segmento). `outro_lead_id` e `alvo_id` não têm FK e ficam como
    estão (registram qual cadastro foi juntado)."""
    assert "pendencias_vendedor" in m.SO_MOVER
    sql = m.sql_mesclar_par(DUP, HIAGO, {"pendencias_vendedor"}, "m", {"pendencias_vendedor": ["id"]})
    assert re.search(r"update public\.pendencias_vendedor x set lead_id = '%s'\s+where x\.lead_id = '%s'" % (HIAGO, DUP), sql)
    assert sql.index("pendencias_vendedor") < sql.index("delete from public.leads")


def test_h86_copia_do_acerto_de_card_repetido_nao_barra_a_fusao():
    assert "acerto_card_repetido_20261207" in m.TABELAS_IGNORADAS
    m.verificar_cobertura(set(m.TABELAS_COBERTAS) | {"acerto_card_repetido_20261207"})


def test_h86_respostas_de_pesquisa_acompanham_o_lead_que_fica():
    """pesquisa_respostas (S17, 08/12/2026): FK para leads com ON DELETE CASCADE e sem unicidade
    com lead_id. Achada no ensaio de 09/12 (a ferramenta abortou, como deve). Move."""
    # 10/12/2026: o índice único pesquisa_respostas_aberta_uniq (lead_id, tipo) where status =
    # 'enviada' colidiria se os dois lados tivessem a mesma pesquisa aberta: vai para COLISAO
    # (a do duplicado vai ao backup; o sobrevivente vence) e o resto é movido.
    assert "pesquisa_respostas" not in m.SO_MOVER
    assert m.COLISAO["pesquisa_respostas"] == ("s.tipo = d.tipo and s.status = 'enviada'"
                                               " and d.status = 'enviada'")
    sql = m.sql_mesclar_par(DUP, HIAGO, {"pesquisa_respostas"}, "m", {"pesquisa_respostas": ["id"]})
    assert "delete from public.pesquisa_respostas" in sql
    assert re.search(r"update public\.pesquisa_respostas x set lead_id = '%s'" % HIAGO, sql)


"""Agente de feed: mensagens e botões do WhatsApp (puro)."""
from app.feed.tipos import Post
from app.feed.whatsapp import botao_id, ler_botao, msg_previa, nome_do_post

P = Post(id="endereco-a1", titulo="Este café tem endereço", tipo="origem", linha="consumo", estado="revisao",
         legenda="Vira o pacote e procura o endereço.", laminas=["endereco-a1/v1/01.png", "endereco-a1/v1/02.png"],
         prancha="endereco-a1/v1/prancha.png", capa="endereco-a1/v1/01.png", laudo={"reprovadas": [], "verificar": 0})


def test_botao_vai_e_volta():
    assert botao_id("publicar", "endereco-a1") == "feed:publicar:endereco-a1"
    assert ler_botao("feed:publicar:endereco-a1") == ("publicar", "endereco-a1")
    assert ler_botao("feed:agendar:x:y") == ("agendar", "x:y")


def test_botao_que_nao_e_do_feed_ou_tem_operacao_desconhecida_e_ignorado():
    assert ler_botao("blog:publicar:x") is None
    assert ler_botao("feed:apagar:x") is None
    assert ler_botao("feed:publicar:") is None
    assert ler_botao(None) is None


def test_previa_diz_de_qual_post_fala_e_traz_os_tres_botoes():
    corpo, botoes = msg_previa(P)
    assert "Este café tem endereço" in corpo
    assert "2 lâminas" in corpo
    assert "Vira o pacote" in corpo
    assert botoes == [("feed:publicar:endereco-a1", "Publicar"), ("feed:agendar:endereco-a1", "Agendar"),
                      ("feed:descartar:endereco-a1", "Descartar")]
    assert all(len(t) <= 20 for _, t in botoes)


def test_previa_avisa_quando_o_laudo_tem_problema_e_cabe_no_limite_da_meta():
    ruim = Post(**{**P.__dict__, "laudo": {"reprovadas": ["03"], "verificar": 2}, "legenda": "x" * 3000})
    corpo, _ = msg_previa(ruim)
    assert "[VERIFICAR]" in corpo and "03" in corpo
    assert len(corpo) <= 1000  # sobra espaço para o prefixo "🖼️ Feed: " dentro dos 1024


def test_nome_do_post():
    assert nome_do_post(P) == "o post “Este café tem endereço”"

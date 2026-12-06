# Conteúdo lido pelo fluxo de botões da ValerIA

## `politica_b2b.md`

É o texto que a IA usa para responder texto livre dentro dos botões
(`valeria_texto_livre.py`, decisões 12, N3 e G3 do Rafael).

- Fonte: `Canastra-Content-Creator/produtos/POLITICA-B2B.md`, versão 3 (05/12/2026). Este
  arquivo é um RESUMO dela, só com o que a Valéria pode dizer: sem tabela de distribuidores,
  sem resposta sobre outro canal de venda, sem preço de kit, sem horário de atendimento (o
  horário vem de `sla_seller_config`, no envio).
- Quando a política mudar, mude este arquivo junto. O teste
  `tests/test_crm_s4_texto_livre_2026_12_05.py` confere os fatos e o que não pode aparecer.
- A IA só responde com `VALERIA_TEXTO_LIVRE_IA_ENABLED=on`. Sem o arquivo, ou se a resposta
  do modelo contradisser a política (`contradiz_politica`), o lead recebe a reoferta de sempre.
- O arquivo entra inteiro no prompt de cada resposta: tamanho é custo. Limite do teste: 7 mil
  caracteres.

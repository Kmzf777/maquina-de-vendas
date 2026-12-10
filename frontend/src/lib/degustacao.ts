/**
 * Funil "João - Degustação" (S3a, 05/12/2026): quem comprou o kit e ainda não fez pedido.
 * O id é fixo e é o mesmo de `backend/app/leads/reposicao.py` (`PIPELINE_DEGUSTACAO`) e da
 * migração `20261205_s3a_degustacao.sql`. Funil se reconhece pelo id, nunca pelo nome.
 */
export const PIPELINE_DEGUSTACAO = "28512569-84d4-4319-ac3d-d4eef6843027";

/** Etiqueta do card da Degustação que ainda não tem segmento (decisões K8 e E17). */
export const ROTULO_SEGMENTO_A_DEFINIR = "A definir";

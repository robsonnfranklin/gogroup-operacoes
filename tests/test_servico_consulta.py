"""Testes do serviço com referências fictícias e sem leitura dos CSVs reais."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import servico_consulta


def avaliacao_ficticia(referencia, **alteracoes):
    valores = {
        "referencia_pedido": referencia,
        "situacao_temporal": "nao_entregue_prazo_vencido",
        "dias_uteis_atraso": 2,
        "fila_operacional": "fila_tratamento",
        "idade_pendencia_dias": 4,
        "tratamento_indicado": None,
        "transportadora": {"sla_contratado_dias_uteis": "3"},
        "historico_cliente": {
            "pedidos_historicos": 2,
            "receita_acumulada": None,
            "contatos_atendimento": 1,
        },
        "justificativas": (
            "Elegibilidade não determinada: falta mapeamento documentado.",
            "Receita acumulada ausente/inválida.",
            "Ajuste por exceção mal resolvida indeterminado.",
        ),
        "estado_elegibilidade": "nao_determinada_mapeamento_negocio_ausente",
        "estado_ajuste_recompra": "ajuste_indeterminado",
    }
    valores.update(alteracoes)
    return SimpleNamespace(**valores)


class TestServicoConsulta(unittest.TestCase):
    def setUp(self):
        self.cabecalhos = ["order_id", "data_pedido", "status", "tipo_excecao"]
        self.pedidos = [
            {
                "order_id": "TESTE-001", "data_pedido": "2026-08-10",
                "status": "aberta", "tipo_excecao": "tipo_teste_a",
            },
            {
                "order_id": "TESTE-002", "data_pedido": "2026-08-11",
                "status": "em_analise", "tipo_excecao": "tipo_teste_b",
            },
        ]
        self.avaliacoes = [
            avaliacao_ficticia("TESTE-001"),
            avaliacao_ficticia(
                "TESTE-002", situacao_temporal="dentro_do_prazo",
                dias_uteis_atraso=0, historico_cliente={"receita_acumulada": 10},
                estado_ajuste_recompra="reducao_nao_aplicada", justificativas=(),
            ),
        ]

    def resultado_ficticio(self, pedidos=None, avaliacoes=None, **alteracoes):
        linhas = self.pedidos if pedidos is None else pedidos
        avaliacoes = self.avaliacoes if avaliacoes is None else avaliacoes
        resultado = {
            "avaliacoes": tuple(avaliacoes),
            "falha_validacao": False,
            "assinatura_populacao_pedidos": (
                servico_consulta.motor.assinar_populacao_pedidos(linhas)
            ),
        }
        resultado.update(alteracoes)
        return SimpleNamespace(**resultado)

    def consultar_ficticio(self, referencia, pedidos=None, avaliacoes=None, **alteracoes):
        linhas = self.pedidos if pedidos is None else pedidos
        resultado = self.resultado_ficticio(linhas, avaliacoes, **alteracoes)
        with patch.object(
            servico_consulta.motor, "ler_csv",
            return_value=(self.cabecalhos, linhas),
        ), patch.object(
            servico_consulta.motor, "avaliar_pedidos", return_value=resultado,
        ):
            return servico_consulta.consultar_pedido(referencia)

    def test_associa_por_referencia_com_linhas_e_avaliacoes_reordenadas(self):
        linhas = list(reversed(self.pedidos))
        avaliacoes = list(reversed(self.avaliacoes))
        resposta = self.consultar_ficticio("TESTE-002", linhas, avaliacoes)
        self.assertEqual(resposta.estado, "encontrado")
        self.assertEqual(resposta.status_pedido, "em_analise")
        self.assertEqual(resposta.tipo_excecao, "tipo_teste_b")
        self.assertEqual(resposta.avaliacao_motor["situacao_temporal"], "dentro_do_prazo")

    def test_rejeita_referencia_vazia(self):
        self.assertEqual(self.consultar_ficticio(" ").estado, "referencia_invalida")

    def test_rejeita_referencia_duplicada_na_fonte(self):
        linhas = [self.pedidos[0], dict(self.pedidos[0])]
        resposta = self.consultar_ficticio("TESTE-001", linhas, [self.avaliacoes[0]])
        self.assertEqual(resposta.estado, "referencia_duplicada")
        self.assertIsNone(resposta.avaliacao_motor)

    def test_rejeita_referencia_duplicada_nas_avaliacoes(self):
        avaliacoes = [self.avaliacoes[0], avaliacao_ficticia("TESTE-001")]
        resposta = self.consultar_ficticio("TESTE-001", avaliacoes=avaliacoes)
        self.assertEqual(resposta.estado, "referencia_duplicada")

    def test_rejeita_referencia_inexistente(self):
        self.assertEqual(self.consultar_ficticio("NAO-EXISTE").estado, "nao_encontrado")

    def test_rejeita_avaliacao_sem_correspondencia(self):
        resposta = self.consultar_ficticio(
            "TESTE-001", avaliacoes=[avaliacao_ficticia("OUTRA-REF"), self.avaliacoes[1]]
        )
        self.assertEqual(resposta.estado, "avaliacao_sem_correspondencia")

    def test_rejeita_avaliacoes_sem_referencias(self):
        sem_referencia = avaliacao_ficticia("TESTE-001")
        del sem_referencia.referencia_pedido
        resposta = self.consultar_ficticio(
            "TESTE-001", avaliacoes=[sem_referencia, self.avaliacoes[1]]
        )
        self.assertEqual(resposta.estado, "avaliacao_sem_referencia")

    def test_rejeita_resultado_antigo_ou_inconsistente(self):
        resposta = self.consultar_ficticio(
            "TESTE-001", assinatura_populacao_pedidos="assinatura-antiga"
        )
        self.assertEqual(resposta.estado, "avaliacao_antiga_ou_inconsistente")

    def test_referencia_fora_da_populacao(self):
        linhas = [dict(self.pedidos[0], data_pedido="2026-07-31")]
        resposta = self.consultar_ficticio("TESTE-001", linhas, [])
        self.assertEqual(resposta.estado, "fora_da_populacao")

    def test_resposta_e_repr_omitem_referencia_interna(self):
        resposta = self.consultar_ficticio("TESTE-001")
        self.assertEqual(resposta.estado, "encontrado")
        self.assertNotIn("referencia_pedido", resposta.avaliacao_motor)
        self.assertNotIn("TESTE-001", repr(resposta))
        self.assertNotIn("TESTE-001", repr(resposta.avaliacao_motor))

    def test_consulta_inclui_detalhes_de_reproducao_e_nao_infere_campanha(self):
        pedido = dict(
            self.pedidos[0],
            transportadora="Transportadora Sintética",
            maquina="IMPRESSORA-SINTETICA-2",
            brinde_no_pedido="sim",
            campanha_promocional="",
        )
        linhas = [pedido, self.pedidos[1]]
        avaliacoes = [
            avaliacao_ficticia(
                "TESTE-001", tratamento_indicado="produzir o item novamente"
            ),
            self.avaliacoes[1],
        ]
        resposta = self.consultar_ficticio("TESTE-001", linhas, avaliacoes)
        self.assertEqual(resposta.estado, "encontrado")
        self.assertEqual(
            resposta.informacoes_operacionais["transportadora_nome"],
            "Transportadora Sintética",
        )
        self.assertEqual(
            resposta.informacoes_operacionais["maquina"], "IMPRESSORA-SINTETICA-2"
        )
        self.assertEqual(resposta.informacoes_operacionais["brinde_no_pedido"], "sim")
        self.assertFalse(
            resposta.informacoes_operacionais["campanha_promocional_disponivel"]
        )

    def test_consulta_omite_maquina_e_brinde_sem_tratamento_de_reproducao(self):
        pedido = dict(
            self.pedidos[0], maquina="IMPRESSORA-SINTETICA-2",
            brinde_no_pedido="sim", campanha_promocional="campanha_sintetica",
        )
        resposta = self.consultar_ficticio(
            "TESTE-001", [pedido, self.pedidos[1]], self.avaliacoes
        )
        self.assertEqual(resposta.estado, "encontrado")
        self.assertNotIn("maquina", resposta.informacoes_operacionais)
        self.assertNotIn("brinde_no_pedido", resposta.informacoes_operacionais)
        self.assertNotIn(
            "campanha_promocional_disponivel", resposta.informacoes_operacionais
        )

    def test_motor_indisponivel(self):
        resultado = self.resultado_ficticio(falha_validacao=True)
        with patch.object(
            servico_consulta.motor, "avaliar_pedidos", return_value=resultado,
        ):
            resposta = servico_consulta.consultar_pedido("TESTE-001")
        self.assertEqual(resposta.estado, "motor_indisponivel")


if __name__ == "__main__":
    unittest.main()

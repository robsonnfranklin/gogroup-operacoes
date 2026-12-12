"""Testes da interface do agente com provedor fictício e consulta sintética."""

import sys
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agente_operacoes import AgenteOperacoes


class ProvedorFicticio:
    def __init__(self, resposta=None):
        self.pedido = None
        self.pedidos = []
        self.resposta = resposta or json.dumps({
            "diagnostico": "A exceção está aberta e o prazo informado venceu.",
            "campos_relevantes": [
                "status_pedido", "tipo_excecao",
                "operacao.situacao_temporal", "operacao.tratamento_indicado",
            ],
        }, ensure_ascii=False)

    def gerar_resposta(self, pedido):
        self.pedido = pedido
        self.pedidos.append(pedido)
        return self.resposta


class ProvedorQueRespondeAPergunta:
    def __init__(self):
        self.pedidos = []

    def gerar_resposta(self, pedido):
        self.pedidos.append(pedido)
        return json.dumps({
            "diagnostico": f"Resposta específica à solicitação: {pedido.solicitacao}",
            "campos_relevantes": ["status_pedido"],
        }, ensure_ascii=False)


class ProvedorComErroFicticio:
    def __init__(self, categoria):
        self.categoria = categoria

    def gerar_resposta(self, _pedido):
        erro = RuntimeError("SEGREDO-PROMPT-FICTICIO")
        erro.categoria = self.categoria
        raise erro


def consulta_sintetica(estado="encontrado"):
    return SimpleNamespace(
        estado=estado,
        status_pedido="aberta",
        tipo_excecao="tipo_sintetico",
        informacoes_operacionais={
            "situacao_temporal": "nao_entregue_prazo_vencido",
            "dias_uteis_atraso": 2,
            "fila_operacional": "fila_tratamento",
            "idade_pendencia_dias": 3,
            "tratamento_indicado": "produzir o item novamente",
            "maquina": "IMPRESSORA-SINTETICA-2",
            "brinde_no_pedido": "sim",
            "campanha_promocional_disponivel": False,
            "transportadora": {
                "sla_contratado_dias_uteis": "5",
                "custo_medio_frete_referencia": "999.99",
            },
        },
        historico_cliente={
            "pedidos_historicos": 4,
            "contatos_atendimento": 2,
            "receita_acumulada": "8888.88",
        },
        justificativas=(
            "Classificação temporal calculada pela regra determinística.",
            "Probabilidade oficial ausente.",
            "Custo financeiro de referência não disponível.",
            "Receita acumulada não define prioridade automática.",
        ),
        regras_nao_mapeadas=(
            "Elegibilidade não determinada.",
            "Prioridade financeira não documentada.",
        ),
        informacoes_indisponiveis=(
            "Informação auxiliar ausente.",
            "Custo de reenvio ausente.",
        ),
        # Dados sensíveis e resultados determinísticos completos não devem
        # ser copiados para o contexto do provedor.
        avaliacao_motor={
            "referencia_pedido": "REF-SINTETICA",
            "valor_pedido": "123.45",
            "probabilidade_cancelamento": "0.9",
            "custo_reenvio_referencia": "888.88",
            "prioridade": "alta",
        },
    )


class TestAgenteOperacoes(unittest.TestCase):
    def test_encaminha_contexto_minimo_sem_regras_financeiras(self):
        provedor = ProvedorFicticio()
        resultado = AgenteOperacoes(provedor).responder(
            consulta_sintetica(), "Explique a situação operacional."
        )
        self.assertEqual(resultado.estado, "aguardando_aprovacao_humana")
        self.assertTrue(resultado.aprovacao_humana_necessaria)
        self.assertEqual(provedor.pedido.solicitacao, "Explique a situação operacional.")
        contexto = provedor.pedido.contexto
        self.assertEqual(contexto["status_pedido"], "aberta")
        self.assertEqual(contexto["operacao"]["dias_uteis_atraso"], 2)
        self.assertEqual(contexto["operacao"]["maquina"], "IMPRESSORA-SINTETICA-2")
        self.assertEqual(contexto["operacao"]["brinde_no_pedido"], "sim")
        self.assertFalse(contexto["operacao"]["campanha_promocional_disponivel"])
        self.assertEqual(contexto["transportadora"]["sla_contratado_dias_uteis"], "5")
        self.assertEqual(contexto["historico_cliente"]["pedidos_historicos"], 4)
        texto = repr(contexto)
        for campo_sensivel in (
            "REF-SINTETICA", "valor_pedido", "probabilidade_cancelamento",
            "custo_reenvio_referencia", "custo_medio_frete_referencia",
            "custo financeiro", "probabilidade", "receita acumulada",
            "prioridade", "valor_pedido", "876543.21", "999.99",
        ):
            self.assertNotIn(campo_sensivel, texto)

    def test_contexto_e_imutavel(self):
        provedor = ProvedorFicticio()
        AgenteOperacoes(provedor).responder(consulta_sintetica(), "Explique.")
        with self.assertRaises(TypeError):
            provedor.pedido.contexto["status_pedido"] = "fechado"
        with self.assertRaises(TypeError):
            provedor.pedido.contexto["transportadora"]["sla_contratado_dias_uteis"] = "0"

    def test_nao_chama_provedor_quando_consulta_nao_foi_encontrada(self):
        provedor = ProvedorFicticio()
        resultado = AgenteOperacoes(provedor).responder(
            consulta_sintetica("nao_encontrado"), "Explique."
        )
        self.assertEqual(resultado.estado, "consulta_indisponivel")
        self.assertIsNone(provedor.pedido)

    def test_preserva_somente_categorias_seguras_de_erro_do_provedor(self):
        categorias = (
            "autenticacao", "permissao", "limite_requisicoes",
            "modelo_indisponivel", "timeout", "falha_conexao",
            "resposta_vazia", "resposta_recusada", "resposta_incompleta",
        )
        for categoria in categorias:
            with self.subTest(categoria=categoria):
                resultado = AgenteOperacoes(
                    ProvedorComErroFicticio(categoria)
                ).responder(consulta_sintetica(), "Investigue.")
                self.assertEqual(resultado.estado, "provedor_indisponivel")
                self.assertEqual(resultado.categoria_erro, categoria)
                self.assertNotIn("SEGREDO-PROMPT-FICTICIO", repr(resultado))

        desconhecida = AgenteOperacoes(
            ProvedorComErroFicticio("mensagem-interna-desconhecida")
        ).responder(consulta_sintetica(), "Investigue.")
        self.assertEqual(desconhecida.categoria_erro, "indisponivel")

    def test_recomendacao_permanece_pendente_de_aprovacao_humana(self):
        resultado = AgenteOperacoes(
            ProvedorFicticio(json.dumps({
                "diagnostico": "A exceção requer conferência das informações disponíveis.",
                "campos_relevantes": ["status_pedido", "tipo_excecao"],
            }))
        ).responder(consulta_sintetica(), "Peça uma recomendação.")
        self.assertEqual(resultado.diagnostico, "A exceção requer conferência das informações disponíveis.")
        self.assertEqual(resultado.recomendacao, "produzir o item novamente")
        self.assertEqual(
            resultado.informacoes_relevantes[0], ("status_pedido", "aberta")
        )
        self.assertTrue(resultado.fundamentacao)
        self.assertTrue(resultado.aprovacao_humana_necessaria)
        self.assertNotIn("prioridade", resultado.__dataclass_fields__)

    def test_nao_cria_recomendacao_quando_motor_nao_indica_tratamento(self):
        consulta = consulta_sintetica()
        consulta.informacoes_operacionais["tratamento_indicado"] = None
        resposta = json.dumps({
            "diagnostico": "A exceção requer conferência das informações disponíveis.",
            "campos_relevantes": ["status_pedido"],
        }, ensure_ascii=False)
        resultado = AgenteOperacoes(ProvedorFicticio(resposta)).responder(
            consulta, "Investigue o caso sintético."
        )
        self.assertEqual(resultado.estado, "aguardando_aprovacao_humana")
        self.assertIsNone(resultado.recomendacao)
        self.assertTrue(any("análise humana" in item for item in resultado.fundamentacao))

    def test_rejeita_caminho_de_dado_ausente_ou_nao_permitido(self):
        provedor = ProvedorFicticio(json.dumps({
            "diagnostico": "Há dados para revisar.",
            "campos_relevantes": ["historico_cliente.receita_acumulada"],
        }))
        resultado = AgenteOperacoes(provedor).responder(
            consulta_sintetica(), "Investigue."
        )
        self.assertEqual(resultado.estado, "resposta_invalida")

    def test_rejeita_diagnostico_que_tenta_incluir_priorizacao(self):
        provedor = ProvedorFicticio(json.dumps({
            "diagnostico": "A prioridade deveria ser alta.",
            "campos_relevantes": ["status_pedido"],
        }))
        resultado = AgenteOperacoes(provedor).responder(
            consulta_sintetica(), "Investigue."
        )
        self.assertEqual(resultado.estado, "resposta_invalida")

    def test_dados_de_reproducao_nao_sao_incluidos_para_outro_tratamento(self):
        consulta = consulta_sintetica()
        consulta.informacoes_operacionais["tratamento_indicado"] = "analisar manualmente"
        provedor = ProvedorFicticio()
        resposta = AgenteOperacoes(provedor).responder(consulta, "Explique a situação.")
        self.assertEqual(resposta.estado, "aguardando_aprovacao_humana")
        self.assertNotIn("maquina", provedor.pedido.contexto["operacao"])
        self.assertNotIn("brinde_no_pedido", provedor.pedido.contexto["operacao"])

    def test_resposta_vazia_ou_solicitacao_invalida_nao_e_aprovada(self):
        agente = AgenteOperacoes(ProvedorFicticio("  "))
        resposta_vazia = agente.responder(consulta_sintetica(), "Explique.")
        self.assertEqual(resposta_vazia.estado, "resposta_invalida")
        self.assertTrue(resposta_vazia.aprovacao_humana_necessaria)

        provedor = ProvedorFicticio()
        agente = AgenteOperacoes(provedor)
        for solicitacao in ("", "   \t", ".", "...", "?! —"):
            with self.subTest(solicitacao=solicitacao):
                resultado = agente.responder(consulta_sintetica(), solicitacao)
                self.assertEqual(resultado.estado, "solicitacao_invalida")
        self.assertEqual(provedor.pedidos, [])

    def test_perguntas_diferentes_sobre_o_mesmo_pedido_chegam_individualmente(self):
        provedor = ProvedorQueRespondeAPergunta()
        agente = AgenteOperacoes(provedor)
        consulta = consulta_sintetica()
        pergunta_status = "Qual é o status deste pedido?"
        pergunta_tratamento = "Qual tratamento o motor indicou?"

        resultado_status = agente.responder(consulta, pergunta_status)
        resultado_tratamento = agente.responder(consulta, pergunta_tratamento)

        self.assertEqual(len(provedor.pedidos), 2)
        self.assertEqual(provedor.pedidos[0].solicitacao, pergunta_status)
        self.assertEqual(provedor.pedidos[1].solicitacao, pergunta_tratamento)
        self.assertIn("pergunta atual do operador", provedor.pedidos[0].instrucao)
        self.assertIn("responda a essa pergunta", provedor.pedidos[1].instrucao)
        self.assertIn("não tiver relação com a exceção", provedor.pedidos[1].instrucao)
        self.assertIn("sem inventar informações", provedor.pedidos[1].instrucao)
        self.assertIn(pergunta_status, resultado_status.diagnostico)
        self.assertIn(pergunta_tratamento, resultado_tratamento.diagnostico)
        self.assertNotEqual(resultado_status.diagnostico, resultado_tratamento.diagnostico)


if __name__ == "__main__":
    unittest.main()

"""Testes das rotas web com serviço sintético; nenhuma fonte real é lida."""

import sys
import unittest
import json
import http.client
import io
import socket
import threading
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError, URLError

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import web_app
from provedores import groq_provider
from agente_operacoes import AgenteOperacoes


def resultado_sintetico(estado="encontrado", reproduzir=True):
    tratamento = "produzir o item novamente" if reproduzir else None
    return SimpleNamespace(
        estado=estado,
        status_pedido="aberta",
        tipo_excecao="falha_personalizacao",
        informacoes_operacionais={
            "situacao_temporal": "nao_entregue_prazo_vencido",
            "dias_uteis_atraso": 3,
            "fila_operacional": "fila_tratamento",
            "idade_pendencia_dias": 5,
            "tratamento_indicado": tratamento,
            "transportadora_nome": "Transportadora Sintética",
            "transportadora": {
                "sla_contratado_dias_uteis": "4",
                "custo_medio_frete_referencia": "99999.99",
            },
            "maquina": "IMPRESSORA-SINTETICA-1",
            "brinde_no_pedido": "sim",
            "campanha_promocional_disponivel": False,
        },
        historico_cliente={"receita_acumulada": "888888.88"},
        justificativas=("Elegibilidade não determinada.",),
        regras_nao_mapeadas=("Status sem regra operacional.",),
        informacoes_indisponiveis=("Data complementar ausente.",),
        avaliacao_motor={
            "referencia_pedido": "REF-SINTETICA",
            "valor_pedido": "77777.77",
            "probabilidade_cancelamento": "0.95",
            "custo_reenvio_referencia": "99999.99",
            "prioridade": "alta",
        },
    )


class ProvedorEstruturadoFicticio:
    def __init__(self):
        self.pedido = None

    def gerar_resposta(self, pedido):
        self.pedido = pedido
        return json.dumps({
            "diagnostico": "A exceção está aberta e requer conferência das informações disponíveis.",
            "campos_relevantes": [
                "status_pedido", "tipo_excecao", "operacao.situacao_temporal",
                "operacao.tratamento_indicado",
            ],
        }, ensure_ascii=False)


class ProvedorQueRespondeAPerguntaFicticia:
    def __init__(self):
        self.pedidos = []

    def gerar_resposta(self, pedido):
        self.pedidos.append(pedido)
        return json.dumps({
            "diagnostico": f"Resposta específica à pergunta: {pedido.solicitacao}",
            "campos_relevantes": ["status_pedido"],
        }, ensure_ascii=False)


class ProvedorComFalhaCategoriaFicticio:
    def __init__(self, categoria):
        self.categoria = categoria

    def gerar_resposta(self, _pedido):
        erro = RuntimeError("CHAVE-SINTETICA prompt bruto privado")
        erro.categoria = self.categoria
        raise erro


class TestWebApp(unittest.TestCase):
    def setUp(self):
        self.limitador_anterior = web_app._LIMITADOR_GROQ
        web_app._LIMITADOR_GROQ = web_app.LimitadorRequisicoes()

    def tearDown(self):
        web_app._LIMITADOR_GROQ = self.limitador_anterior

    def test_resposta_ui_contem_apenas_campos_operacionais_permitidos(self):
        dados = web_app.preparar_resposta_consulta(resultado_sintetico())
        self.assertEqual(dados["estado"], "encontrado")
        self.assertEqual(dados["status"], "aberta")
        self.assertEqual(dados["tipo_excecao"], "falha_personalizacao")
        self.assertEqual(dados["transportadora"]["nome"], "Transportadora Sintética")
        self.assertEqual(dados["maquina"], "IMPRESSORA-SINTETICA-1")
        self.assertEqual(dados["brinde_no_pedido"], "sim")
        self.assertFalse(dados["campanha_promocional_disponivel"])
        texto = repr(dados)
        for privado in (
            "REF-SINTETICA", "valor_pedido", "77777.77", "probabilidade_cancelamento",
            "custo_reenvio_referencia", "99999.99", "888888.88", "prioridade",
            "historico_cliente",
        ):
            self.assertNotIn(privado, texto)

    def test_detalhes_de_reproducao_nao_aparecem_sem_tratamento(self):
        dados = web_app.preparar_resposta_consulta(
            resultado_sintetico(reproduzir=False)
        )
        self.assertNotIn("maquina", dados)
        self.assertNotIn("brinde_no_pedido", dados)
        self.assertNotIn("campanha_promocional_disponivel", dados)

    def test_consulta_web_chama_servico_sem_devolver_referencia(self):
        with patch.object(
            web_app.servico_consulta, "consultar_pedido",
            return_value=resultado_sintetico(),
        ) as consulta:
            status, dados = web_app.processar_consulta({"referencia": "REF-SINTETICA"})
        self.assertEqual(status, 200)
        consulta.assert_called_once_with("REF-SINTETICA")
        self.assertNotIn("REF-SINTETICA", repr(dados))

    def test_demo_001_usa_exclusivamente_consulta_demo_e_alimenta_assistente(self):
        agente_anterior = web_app.AGENTE
        provedor = ProvedorEstruturadoFicticio()
        web_app.AGENTE = AgenteOperacoes(provedor)
        try:
            with patch.dict("os.environ", {}, clear=True), \
                    patch.object(web_app.servico_consulta, "consultar_pedido") as consulta_real, \
                    patch.object(web_app.motor_priorizacao, "ler_csv") as csv_real, \
                    patch.object(web_app.motor_priorizacao, "avaliar_pedidos") as motor_real:
                status_consulta, dados = web_app.processar_consulta({"referencia": "DEMO-001"})
                status_agente, analise = web_app.processar_analise({
                    "referencia": "DEMO-001",
                    "solicitacao": "Investigue esta exceção fictícia.",
                })
                consulta_real.assert_not_called()
                csv_real.assert_not_called()
                motor_real.assert_not_called()
        finally:
            web_app.AGENTE = agente_anterior
        self.assertEqual(status_consulta, 200)
        self.assertEqual(dados["estado"], "encontrado")
        self.assertEqual(dados["status"], "aberta")
        self.assertEqual(dados["tipo_excecao"], "falha_personalizacao")
        self.assertIn("temporal", dados)
        self.assertIn("transportadora", dados)
        self.assertEqual(dados["tratamento_indicado"], "produzir o item novamente")
        self.assertEqual(status_agente, 200)
        self.assertTrue(analise["aprovacao_humana_necessaria"])
        self.assertEqual(provedor.pedido.contexto["status_pedido"], "aberta")
        self.assertNotIn("DEMO-001", repr(provedor.pedido.contexto))

    def test_referencia_ficticia_inexistente_retorna_nao_encontrado(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(
            web_app.servico_consulta,
            "consultar_pedido",
            return_value=SimpleNamespace(estado="nao_encontrado"),
        ) as consulta_real:
            status, dados = web_app.processar_consulta({
                "referencia": "REF-FICTICIA-INEXISTENTE",
            })
        self.assertEqual(status, 422)
        self.assertEqual(dados["estado"], "nao_encontrado")
        consulta_real.assert_called_once_with("REF-FICTICIA-INEXISTENTE")
    def test_referencia_invalida_nao_chama_servico(self):
        with patch.object(web_app.servico_consulta, "consultar_pedido") as consulta:
            status, dados = web_app.processar_consulta({"referencia": " "})
        self.assertEqual(status, 400)
        self.assertEqual(dados["estado"], "referencia_invalida")
        consulta.assert_not_called()

    def test_analise_natural_informa_indisponibilidade_sem_simular_ia(self):
        payload = {
            "referencia": "REF-SINTETICA",
            "solicitacao": "Explique a situação deste caso fictício.",
        }
        with patch.object(
            web_app.servico_consulta, "consultar_pedido",
            return_value=resultado_sintetico(),
        ), patch.object(groq_provider, "urlopen") as http:
            status, dados = web_app.processar_analise(payload)
        self.assertEqual(status, 503)
        self.assertEqual(dados["estado"], "ia_indisponivel")
        self.assertNotIn("resposta", dados)
        self.assertNotIn("REF-SINTETICA", repr(dados))
        http.assert_not_called()

    def test_pergunta_vazia_ou_pontuacao_e_rejeitada_sem_chamar_groq(self):
        with patch.dict("os.environ", {
            "GOGROUP_DEMO": "1",
            "GROQ_ENABLED": "1",
            "GROQ_API_KEY": "CHAVE-FICTICIA",
            "GROQ_MODEL": "MODELO-FICTICIO",
        }, clear=True), patch.object(
            web_app, "AGENTE", None
        ), patch.object(
            web_app.servico_consulta, "consultar_pedido"
        ) as consulta_real, patch.object(groq_provider, "urlopen") as http:
            for solicitacao in ("", "   ", ".", "...", "?! —"):
                with self.subTest(solicitacao=solicitacao):
                    status, dados = web_app.processar_analise({
                        "referencia": "DEMO-001",
                        "solicitacao": solicitacao,
                    })
                    self.assertEqual(status, 400)
                    self.assertEqual(dados["estado"], "solicitacao_invalida")
                    self.assertEqual(
                        dados["mensagem"],
                        "Digite uma pergunta válida para iniciar a investigação.",
                    )
            consulta_real.assert_not_called()
            http.assert_not_called()

    def test_perguntas_distintas_no_demo_chegam_separadas_ao_provedor(self):
        provedor = ProvedorQueRespondeAPerguntaFicticia()
        agente_anterior = web_app.AGENTE
        web_app.AGENTE = AgenteOperacoes(provedor)
        pergunta_status = "Qual é o status deste pedido?"
        pergunta_tratamento = "Qual tratamento o motor indicou?"
        try:
            with patch.dict("os.environ", {
                "GOGROUP_DEMO": "1",
                "GROQ_ENABLED": "0",
            }, clear=True), patch.object(
                web_app.servico_consulta, "consultar_pedido"
            ) as consulta_real, patch.object(groq_provider, "urlopen") as http:
                status_1, resposta_1 = web_app.processar_analise({
                    "referencia": "DEMO-001",
                    "solicitacao": pergunta_status,
                })
                status_2, resposta_2 = web_app.processar_analise({
                    "referencia": "DEMO-001",
                    "solicitacao": pergunta_tratamento,
                })
                consulta_real.assert_not_called()
                http.assert_not_called()
        finally:
            web_app.AGENTE = agente_anterior
        self.assertEqual((status_1, status_2), (200, 200))
        self.assertEqual(len(provedor.pedidos), 2)
        self.assertEqual(provedor.pedidos[0].solicitacao, pergunta_status)
        self.assertEqual(provedor.pedidos[1].solicitacao, pergunta_tratamento)
        self.assertIn(pergunta_status, resposta_1["diagnostico"])
        self.assertIn(pergunta_tratamento, resposta_2["diagnostico"])
        self.assertNotEqual(resposta_1["diagnostico"], resposta_2["diagnostico"])

    def test_rota_mapeia_categorias_seguras_sem_expor_erros_brutos(self):
        categorias = (
            "autenticacao", "permissao", "limite_requisicoes",
            "modelo_indisponivel", "timeout", "falha_conexao",
            "resposta_vazia", "resposta_recusada", "resposta_incompleta",
        )
        for categoria in categorias:
            with self.subTest(categoria=categoria):
                agente_anterior = web_app.AGENTE
                web_app.AGENTE = AgenteOperacoes(
                    ProvedorComFalhaCategoriaFicticio(categoria)
                )
                try:
                    with patch.object(
                        web_app.servico_consulta, "consultar_pedido",
                        return_value=resultado_sintetico(),
                    ):
                        status, resposta = web_app.processar_analise({
                            "referencia": "DEMO-001",
                            "solicitacao": "Explique este caso fictício.",
                        })
                finally:
                    web_app.AGENTE = agente_anterior
                self.assertEqual(status, 503)
                self.assertEqual(resposta["estado"], "ia_indisponivel")
                self.assertEqual(resposta["categoria"], categoria)
                self.assertTrue(resposta["mensagem"])
                self.assertNotIn("CHAVE-SINTETICA", repr(resposta))
                self.assertNotIn("prompt bruto", repr(resposta))

    def test_rota_cria_agente_com_configuracao_atual_e_preserva_user_agent_modelo(self):
        resposta_agente = json.dumps({
            "diagnostico": "Caso fictício aberto requer revisão das informações disponíveis.",
            "campos_relevantes": ["status_pedido", "tipo_excecao"],
        }, ensure_ascii=False)
        resposta_groq = json.dumps({
            "choices": [{"message": {"content": resposta_agente}, "finish_reason": "stop"}],
        }).encode("utf-8")
        chamada = {}

        def http_simulado(request, timeout):
            chamada["request"] = request
            chamada["timeout"] = timeout
            return io.BytesIO(resposta_groq)

        env = {
            "GOGROUP_DEMO": "1",
            "GROQ_ENABLED": "1",
            "GROQ_API_KEY": "CHAVE-SINTETICA-PRIVADA",
            "GROQ_MODEL": "openai/gpt-oss-20b",
        }
        with patch.dict("os.environ", env, clear=True), \
                patch.object(web_app, "AGENTE", None), \
                patch.object(web_app.servico_consulta, "consultar_pedido") as consulta_real, \
                patch.object(groq_provider, "urlopen", side_effect=http_simulado):
            self.assertTrue(web_app.groq_habilitado_por_ambiente())
            self.assertEqual(web_app.estado_provedor_ia()["estado"], "habilitado")
            status, dados = web_app.processar_analise({
                "referencia": "DEMO-001",
                "solicitacao": "Investigue somente este caso DEMO fictício.",
            })
            consulta_real.assert_not_called()

        request = chamada["request"]
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertEqual(dados["estado"], "aguardando_aprovacao_humana")
        self.assertTrue(dados["aprovacao_humana_necessaria"])
        self.assertEqual(request.get_header("User-agent"), "GoGroupOperacoes-dev/1.0")
        self.assertEqual(body["model"], "openai/gpt-oss-20b")
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertEqual(chamada["timeout"], groq_provider.TIMEOUT_PADRAO_SEGUNDOS)
        self.assertNotIn(env["GROQ_API_KEY"], repr(dados))
        self.assertNotIn("DEMO-001", repr(body))
        self.assertNotIn("valor_pedido", repr(body))
    def test_erros_http_e_rede_chegam_a_rota_com_categorias_seguras(self):
        erros = (
            (HTTPError(groq_provider.ENDPOINT_CHAT_COMPLETIONS, 401, "segredo", None, io.BytesIO(b"privado")), "autenticacao"),
            (HTTPError(groq_provider.ENDPOINT_CHAT_COMPLETIONS, 403, "segredo", None, io.BytesIO(b"privado")), "permissao"),
            (HTTPError(groq_provider.ENDPOINT_CHAT_COMPLETIONS, 429, "segredo", None, io.BytesIO(b"privado")), "limite_requisicoes"),
            (HTTPError(groq_provider.ENDPOINT_CHAT_COMPLETIONS, 404, "segredo", None, io.BytesIO(b"privado")), "modelo_indisponivel"),
            (TimeoutError("segredo"), "timeout"),
            (URLError("segredo"), "falha_conexao"),
        )
        for erro, categoria in erros:
            with self.subTest(categoria=categoria):
                env = {
                    "GROQ_ENABLED": "1",
                    "GROQ_API_KEY": "CREDENCIAL-SINTETICA",
                    "GROQ_MODEL": "MODELO-SINTETICO",
                }
                with patch.dict("os.environ", env, clear=True), \
                        patch.object(web_app, "AGENTE", None), \
                        patch.object(web_app.servico_consulta, "consultar_pedido", return_value=resultado_sintetico()), \
                        patch.object(groq_provider, "urlopen", side_effect=erro):
                    status, resposta = web_app.processar_analise({
                        "referencia": "DEMO-001",
                        "solicitacao": "Investigue o caso fictício.",
                    })
                self.assertEqual(status, 503)
                self.assertEqual(resposta["estado"], "ia_indisponivel")
                self.assertEqual(resposta["categoria"], categoria)
                self.assertTrue(resposta["mensagem"])
                texto = repr(resposta)
                self.assertNotIn("CREDENCIAL-SINTETICA", texto)
                self.assertNotIn("segredo", texto)
                self.assertNotIn("privado", texto)

    def test_resposta_nao_estruturada_tem_categoria_segura_na_rota(self):
        corpo = json.dumps({
            "choices": [{"message": {"content": "texto fora do formato"}}],
        }).encode("utf-8")
        with patch.dict("os.environ", {
            "GROQ_ENABLED": "1",
            "GROQ_API_KEY": "CHAVE-SINTETICA",
            "GROQ_MODEL": "MODELO-SINTETICO",
        }, clear=True), patch.object(web_app, "AGENTE", None), \
                patch.object(web_app.servico_consulta, "consultar_pedido", return_value=resultado_sintetico()), \
                patch.object(groq_provider, "urlopen", return_value=io.BytesIO(corpo)):
            status, resposta = web_app.processar_analise({
                "referencia": "DEMO-001",
                "solicitacao": "Investigue o caso fictício.",
            })
        self.assertEqual(status, 503)
        self.assertEqual(resposta["estado"], "ia_indisponivel")
        self.assertEqual(resposta["categoria"], "resposta_invalida")
        self.assertNotIn("texto fora do formato", repr(resposta))
    def test_fluxo_completo_estruturado_consulta_contexto_e_recomendacao(self):
        provedor = ProvedorEstruturadoFicticio()
        agente_anterior = web_app.AGENTE
        web_app.AGENTE = AgenteOperacoes(provedor)
        payload = {
            "referencia": "REF-SINTETICA",
            "solicitacao": "Investigue este caso de teste.",
        }
        try:
            with patch.object(
                web_app.servico_consulta, "consultar_pedido",
                return_value=resultado_sintetico(),
            ) as consulta:
                status, resposta = web_app.processar_analise(payload)
        finally:
            web_app.AGENTE = agente_anterior

        self.assertEqual(status, 200)
        consulta.assert_called_once_with("REF-SINTETICA")
        self.assertEqual(resposta["estado"], "aguardando_aprovacao_humana")
        self.assertEqual(resposta["diagnostico"], "A exceção está aberta e requer conferência das informações disponíveis.")
        self.assertEqual(resposta["recomendacao"], "produzir o item novamente")
        self.assertTrue(resposta["aprovacao_humana_necessaria"])
        self.assertTrue(resposta["fundamentacao"])
        self.assertNotIn("REF-SINTETICA", repr(resposta))
        contexto_enviado = repr(provedor.pedido.contexto)
        for dado_restrito in (
            "REF-SINTETICA", "valor_pedido", "77777.77", "receita_acumulada",
            "probabilidade_cancelamento", "custo_reenvio_referencia", "99999.99",
        ):
            self.assertNotIn(dado_restrito, contexto_enviado)

    def test_http_e2e_ordem_correta_recomendacao_avisos_e_logs_privados(self):
        """Passa pelas rotas localhost e pelo serviço real com fontes sintéticas."""
        motor = web_app.servico_consulta.motor
        pedidos = [
            {
                "order_id": "REF-OUTRO-SINTETICA",
                "data_pedido": "2026-08-10",
                "status": "em_analise",
                "tipo_excecao": "tipo_sintetico_b",
            },
            {
                "order_id": "REF-ALVO-SINTETICA",
                "data_pedido": "2026-08-11",
                "status": "aberta",
                "tipo_excecao": "falha_personalizacao",
            },
        ]
        avaliacao_alvo = SimpleNamespace(
            referencia_pedido="REF-ALVO-SINTETICA",
            situacao_temporal="nao_entregue_prazo_vencido",
            dias_uteis_atraso=2,
            fila_operacional="fila_tratamento",
            idade_pendencia_dias=4,
            tratamento_indicado="produzir o item novamente",
            transportadora={"sla_contratado_dias_uteis": "3"},
            historico_cliente={"pedidos_historicos": 2, "contatos_atendimento": 1},
            justificativas=(
                "Tratamento indicado conforme regra documentada.",
                "Data complementar ausente.",
            ),
            estado_elegibilidade="nao_determinada",
            estado_ajuste_recompra="ajuste_indeterminado",
        )
        avaliacao_outro = SimpleNamespace(
            referencia_pedido="REF-OUTRO-SINTETICA",
            situacao_temporal="dentro_do_prazo",
            dias_uteis_atraso=0,
            fila_operacional="fila_tratamento",
            idade_pendencia_dias=1,
            tratamento_indicado=None,
            transportadora={"sla_contratado_dias_uteis": "5"},
            historico_cliente={},
            justificativas=(),
            estado_elegibilidade="nao_determinada",
            estado_ajuste_recompra="ajuste_indeterminado",
        )
        resultado_motor = SimpleNamespace(
            falha_validacao=False,
            assinatura_populacao_pedidos=motor.assinar_populacao_pedidos(pedidos),
            # A ordem das avaliações também difere das linhas do CSV sintético.
            avaliacoes=(avaliacao_outro, avaliacao_alvo),
        )
        provedor = ProvedorEstruturadoFicticio()
        agente_anterior = web_app.AGENTE
        web_app.AGENTE = AgenteOperacoes(provedor)
        with socket.socket() as sock:
            sock.bind((web_app.HOST_LOCAL, 0))
            porta_teste = sock.getsockname()[1]
        servidor = web_app.criar_servidor(porta_teste)
        thread = threading.Thread(
            target=servidor.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        thread.start()
        logs = io.StringIO()

        def requisitar(caminho, payload=None):
            conexao = http.client.HTTPConnection(
                "127.0.0.1", servidor.server_address[1], timeout=3
            )
            corpo = None if payload is None else json.dumps(payload).encode("utf-8")
            cabecalhos = {} if corpo is None else {"Content-Type": "application/json"}
            conexao.request("GET" if payload is None else "POST", caminho, corpo, cabecalhos)
            resposta = conexao.getresponse()
            dados = resposta.read()
            status = resposta.status
            conexao.close()
            return status, dados

        try:
            with patch.object(
                motor, "ler_csv",
                return_value=(
                    ["order_id", "data_pedido", "status", "tipo_excecao"], pedidos,
                ),
            ), patch.object(motor, "avaliar_pedidos", return_value=resultado_motor), \
                    patch.object(groq_provider, "urlopen") as chamada_externa, \
                    redirect_stdout(logs), redirect_stderr(logs):
                status_html, html = requisitar("/")
                status_js, javascript = requisitar("/app.js")
                status_config, config_body = requisitar("/api/status")
                status_consulta, corpo_consulta = requisitar(
                    "/api/consulta", {"referencia": "REF-ALVO-SINTETICA"}
                )
                status_analise, corpo_analise = requisitar(
                    "/api/analise", {
                        "referencia": "REF-ALVO-SINTETICA",
                        "solicitacao": "Investigue este caso sintético.",
                    },
                )
                chamada_externa.assert_not_called()
        finally:
            servidor.shutdown()
            servidor.server_close()
            thread.join(timeout=2)
            web_app.AGENTE = agente_anterior

        self.assertEqual((status_html, status_js, status_config), (200, 200, 200))
        self.assertIn(b"analysis-result", html)
        self.assertIn("Solicitar análise".encode("utf-8"), html)
        self.assertIn(b"/api/consulta", javascript)
        self.assertIn(b"/api/analise", javascript)
        self.assertIn(b"/api/status", javascript)
        self.assertIn(b"renderAnalysis", javascript)
        self.assertIn(b"informacoes_indisponiveis", javascript)
        self.assertIn(b"recomendacao", javascript)
        self.assertEqual(status_consulta, 200)
        consulta = json.loads(corpo_consulta.decode("utf-8"))
        self.assertEqual(consulta["status"], "aberta")
        self.assertEqual(consulta["tipo_excecao"], "falha_personalizacao")
        self.assertEqual(consulta["tratamento_indicado"], "produzir o item novamente")
        self.assertEqual(status_analise, 200)
        analise = json.loads(corpo_analise.decode("utf-8"))
        self.assertEqual(analise["recomendacao"], "produzir o item novamente")
        self.assertTrue(analise["informacoes_indisponiveis"])
        self.assertTrue(analise["aprovacao_humana_necessaria"])
        for resposta in (corpo_consulta, corpo_analise, logs.getvalue().encode("utf-8")):
            self.assertNotIn(b"REF-ALVO-SINTETICA", resposta)
            self.assertNotIn(b"REF-OUTRO-SINTETICA", resposta)
            self.assertNotIn(b"probabilidade_cancelamento", resposta)
            self.assertNotIn(b"receita_acumulada", resposta)
            self.assertNotIn(b"valor_pedido", resposta)

    def test_priorizacao_web_expone_solo_sugerencias_y_justificativas(self):
        def evaluacion(referencia, status, tipo, exposicion, probabilidad, tratamiento=None):
            return SimpleNamespace(
                referencia_pedido=referencia,
                status_pedido=status,
                tipo_excecao=tipo,
                exposicao_esperada_reembolso=exposicion,
                probabilidade_cancelamento=probabilidad,
                dias_uteis_atraso=3,
                idade_pendencia_dias=4,
                fila_operacional="fila_tratamento",
                exige_analise_humana=True,
                tratamento_indicado=tratamiento,
            )

        resultado_motor = SimpleNamespace(
            falha_validacao=False,
            referencias_duplicadas=False,
            parametros_operacionais_apto=True,
            capacidade_tratativas_por_dia=1,
            avaliacoes=(
                evaluacion("REF-DEMO-A", "aberta", "tipo_demo", 10, 0.7, "produzir o item novamente"),
                evaluacion("REF-DEMO-B", "em_analise", "tipo_demo_b", 5, 0.3),
            ),
        )
        with patch.object(web_app.motor_priorizacao, "avaliar_pedidos", return_value=resultado_motor):
            status, dados = web_app.processar_priorizacao()
        self.assertEqual(status, 200)
        self.assertEqual(dados["quantidade_selecionada"], 1)
        self.assertEqual(dados["quantidade_acima_capacidade"], 1)
        self.assertEqual(dados["selecionados"][0]["referencia"], "REF-DEMO-A")
        self.assertEqual(dados["selecionados"][0]["tratamento_indicado"], "produzir o item novamente")
        self.assertIn("Proposta da solução", dados["metodologia"])
        serialized = repr(dados)
        for proibido in ("exposicao_esperada_reembolso", "valor_pedido", "probabilidade_cancelamento", "0.7", "10"):
            self.assertNotIn(proibido, serialized)

    def test_modo_demo_isola_consulta_priori_e_agente_dos_dados_reais(self):
        provedor = ProvedorEstruturadoFicticio()
        agente_anterior = web_app.AGENTE
        web_app.AGENTE = AgenteOperacoes(provedor)
        try:
            with patch.dict("os.environ", {"GOGROUP_DEMO": "1"}, clear=True), \
                    patch.object(web_app.servico_consulta, "consultar_pedido") as consulta_real, \
                    patch.object(web_app.motor_priorizacao, "avaliar_pedidos") as motor_real, \
                    patch.object(web_app.motor_priorizacao, "ler_csv") as csv_real:
                status_consulta, consulta = web_app.processar_consulta({"referencia": "DEMO-001"})
                status_analise, analise = web_app.processar_analise({
                    "referencia": "DEMO-001",
                    "solicitacao": "Investigue este caso fictício, sem inventar regras.",
                })
                status_prioridade, prioridade = web_app.processar_priorizacao()
                status_ref_externa, rejeitada = web_app.processar_consulta({"referencia": "REF-EMPRESARIAL"})
                consulta_real.assert_not_called()
                motor_real.assert_not_called()
                csv_real.assert_not_called()
        finally:
            web_app.AGENTE = agente_anterior
        self.assertEqual(status_consulta, 200)
        self.assertEqual(consulta["tipo_excecao"], "falha_personalizacao")
        self.assertEqual(status_analise, 200)
        self.assertTrue(analise["aprovacao_humana_necessaria"])
        self.assertNotIn("DEMO-001", repr(provedor.pedido.contexto))
        self.assertNotIn("DEMO-001", provedor.pedido.solicitacao)
        self.assertEqual(status_prioridade, 200)
        self.assertEqual(prioridade["estado"], "demo_isolado")
        self.assertEqual(status_ref_externa, 422)
        self.assertEqual(rejeitada["estado"], "nao_encontrado")

    def test_html_e_javascript_conectam_dashboard_e_central_a_priorizacao(self):
        html = (SRC / "web" / "index.html").read_text(encoding="utf-8")
        javascript = (SRC / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("public-demo-warning", html)
        self.assertIn("Não informe dados reais", html)
        self.assertIn(
            "Digite uma pergunta válida para iniciar a investigação.", javascript
        )
        self.assertIn("perguntaValida(solicitacao)", javascript)
        self.assertIn('rel="icon" type="image/svg+xml" href="/favicon.svg"', html)
        self.assertIn("status.modo_publico", javascript)
        for texto in (
            "Demonstração pública",
            "Ambiente público",
            "Demonstração com dados exclusivamente fictícios",
            "Hospedado no Render • Dados DEMO",
            "Somente localhost",
            "Ambiente local",
            "Processamento neste computador",
        ):
            self.assertIn(texto, javascript)
        for indicador in (
            "environment-header-label",
            "environment-sidebar-title",
            "environment-sidebar-description",
            "environment-footer",
        ):
            self.assertIn(indicador, html)
        self.assertIn("dashboard-priority-body", html)
        self.assertIn("central-priority-body", html)
        self.assertIn("não representa política oficial da GoGroup", html)
        self.assertIn("/api/priorizacao", javascript)
        self.assertIn("aplicarFiltroPrioridades", javascript)
        self.assertIn("Investigar", javascript)

    def test_backend_identifica_modo_publico_e_local_para_indicadores(self):
        with patch.dict("os.environ", {}, clear=True):
            estado_local = web_app.estado_provedor_ia()
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "1",
        }, clear=True):
            estado_publico = web_app.estado_provedor_ia()
        self.assertFalse(estado_local["modo_publico"])
        self.assertTrue(estado_publico["modo_publico"])
    def test_servidor_configurado_somente_em_loopback(self):
        self.assertEqual(web_app.HOST_LOCAL, "127.0.0.1")
        self.assertEqual(web_app.PORTA_PADRAO, 8765)
        with patch.dict("os.environ", {}, clear=True), patch.object(
            web_app, "ThreadingHTTPServer"
        ) as servidor_mock:
            web_app.criar_servidor()
        servidor_mock.assert_called_once_with(
            ("127.0.0.1", 8765), web_app.HandlerLocal
        )

    def test_publicacao_exige_demo_antes_de_criar_servidor(self):
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "0",
        }, clear=True), patch.object(web_app, "ThreadingHTTPServer") as servidor_mock:
            with self.assertRaisesRegex(RuntimeError, "modo_publico_exige_demo"):
                web_app.criar_servidor()
        servidor_mock.assert_not_called()

    def test_publicacao_usa_host_e_porta_render_configurados(self):
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "1",
            "PORT": "18888",
        }, clear=True), patch.object(web_app, "ThreadingHTTPServer") as servidor_mock:
            web_app.criar_servidor()
        servidor_mock.assert_called_once_with(
            ("0.0.0.0", 18888), web_app.HandlerLocal
        )

    def test_publicacao_usa_porta_padrao_render_quando_port_ausente(self):
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "1",
        }, clear=True), patch.object(web_app, "ThreadingHTTPServer") as servidor_mock:
            web_app.criar_servidor()
        servidor_mock.assert_called_once_with(
            ("0.0.0.0", 10000), web_app.HandlerLocal
        )

    def test_publicacao_restringe_consultas_ao_demo_sem_acessar_fontes_reais(self):
        resultado_agente = SimpleNamespace(
            estado="aguardando_aprovacao_humana",
            diagnostico="Diagnóstico totalmente fictício.",
            informacoes_relevantes=(),
            informacoes_indisponiveis=(),
            recomendacao=None,
            fundamentacao=(),
        )
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "1",
        }, clear=True), patch.object(
            web_app.servico_consulta, "consultar_pedido"
        ) as consulta_real, patch.object(
            web_app.motor_priorizacao, "avaliar_pedidos"
        ) as motor_real, patch.object(
            web_app.motor_priorizacao, "ler_csv"
        ) as csv_real, patch.object(
            web_app, "obter_agente_operacoes"
        ) as obter_agente:
            obter_agente.return_value.responder.return_value = resultado_agente
            status_demo, demo = web_app.processar_consulta({"referencia": "DEMO-001"})
            status_real, rejeitada = web_app.processar_consulta(
                {"referencia": "REF-NAO-DEMO"}
            )
            status_analise_demo, analise_demo = web_app.processar_analise({
                "referencia": "DEMO-001",
                "solicitacao": "Investigue somente este exemplo fictício.",
            })
            status_analise, analise_rejeitada = web_app.processar_analise({
                "referencia": "REF-NAO-DEMO",
                "solicitacao": "Investigue este caso.",
            })
            status_prioridade, prioridade = web_app.processar_priorizacao()
            consulta_real.assert_not_called()
            motor_real.assert_not_called()
            csv_real.assert_not_called()
        self.assertEqual(status_demo, 200)
        self.assertEqual(demo["estado"], "encontrado")
        self.assertEqual(status_real, 422)
        self.assertEqual(rejeitada["estado"], "nao_encontrado")
        self.assertEqual(status_analise_demo, 200)
        self.assertTrue(analise_demo["aprovacao_humana_necessaria"])
        obter_agente.return_value.responder.assert_called_once()
        self.assertEqual(status_analise, 422)
        self.assertEqual(analise_rejeitada["estado"], "consulta_indisponivel")
        self.assertEqual(status_prioridade, 200)
        self.assertEqual(prioridade["estado"], "demo_isolado")

    def test_limitador_groq_rejeita_excesso_sem_chamar_agente(self):
        resultado_agente = SimpleNamespace(
            estado="aguardando_aprovacao_humana",
            diagnostico="Diagnóstico sintético.",
            informacoes_relevantes=(),
            informacoes_indisponiveis=(),
            recomendacao=None,
            fundamentacao=(),
        )
        with patch.dict("os.environ", {
            "GOGROUP_PUBLIC_DEMO": "1",
            "GOGROUP_DEMO": "1",
            "GROQ_ENABLED": "1",
            "GROQ_API_KEY": "CHAVE-SINTETICA",
            "GROQ_MODEL": "MODELO-SINTETICO",
            "GROQ_MAX_REQUESTS_PER_MINUTE": "1",
        }, clear=True), patch.object(
            web_app, "obter_agente_operacoes"
        ) as obter_agente:
            obter_agente.return_value.responder.return_value = resultado_agente
            payload = {
                "referencia": "DEMO-001",
                "solicitacao": "Investigue o caso fictício.",
            }
            primeiro = web_app.processar_analise(payload)
            segundo = web_app.processar_analise(payload)
        self.assertEqual(primeiro[0], 200)
        self.assertEqual(segundo[0], 429)
        self.assertEqual(segundo[1]["estado"], "ia_indisponivel")
        self.assertEqual(segundo[1]["categoria"], "limite_requisicoes")
        self.assertTrue(segundo[1]["mensagem"])
        obter_agente.return_value.responder.assert_called_once()

    def test_health_check_responde_ok_e_rotas_nao_mapeadas_nao_servem_arquivos(self):
        with socket.socket() as sock:
            sock.bind((web_app.HOST_LOCAL, 0))
            porta = sock.getsockname()[1]
        servidor = web_app.criar_servidor(porta)
        thread = threading.Thread(target=servidor.serve_forever, daemon=True)
        thread.start()
        try:
            conexao = http.client.HTTPConnection(
                "127.0.0.1", servidor.server_address[1], timeout=3
            )
            conexao.request("GET", "/favicon.svg")
            favicon = conexao.getresponse()
            favicon_body = favicon.read().decode("utf-8")
            conexao.request("GET", "/healthz")
            health = conexao.getresponse()
            health_body = json.loads(health.read().decode("utf-8"))
            conexao.request("GET", "/data/raw/parametros.md")
            missing = conexao.getresponse()
            missing_body = json.loads(missing.read().decode("utf-8"))
            conexao.close()
        finally:
            servidor.shutdown()
            servidor.server_close()
            thread.join(timeout=2)
        self.assertEqual(favicon.status, 200)
        self.assertEqual(favicon.getheader("Content-Type"), "image/svg+xml")
        self.assertIn("#005BAA", favicon_body)
        self.assertIn("#F37053", favicon_body)
        self.assertIn("não é logotipo oficial", favicon_body)
        self.assertEqual(health.status, 200)
        self.assertEqual(health_body, {"status": "ok"})
        self.assertEqual(missing.status, 404)
        self.assertEqual(missing_body["estado"], "recurso_nao_encontrado")

    def test_groq_exige_opt_in_explicito_no_ambiente(self):
        with patch.dict("os.environ", {}, clear=True), patch.object(
            web_app, "GroqProvider"
        ) as provedor:
            web_app.criar_agente_operacoes()
            self.assertEqual(web_app.estado_provedor_ia()["estado"], "desativado")
        provedor.assert_called_once_with(enabled=False)

        with patch.dict("os.environ", {"GROQ_ENABLED": "true"}, clear=True), patch.object(
            web_app, "GroqProvider"
        ) as provedor:
            web_app.criar_agente_operacoes()
            self.assertEqual(
                web_app.estado_provedor_ia()["estado"], "desativado"
            )
        provedor.assert_called_once_with(enabled=False)

        with patch.dict("os.environ", {
            "GROQ_ENABLED": "1",
            "GROQ_API_KEY": "CHAVE-SINTETICA",
            "GROQ_MODEL": "MODELO-SINTETICO",
        }, clear=True):
            self.assertEqual(web_app.estado_provedor_ia()["estado"], "habilitado")


if __name__ == "__main__":
    unittest.main()

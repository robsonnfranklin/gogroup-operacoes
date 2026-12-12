"""Testes do adaptador Groq com HTTP simulado e contexto fictício."""

import json
import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agente_operacoes import PedidoProvedor, _CAMPOS_RELEVANTES_PERMITIDOS
from provedores import groq_provider


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, limit=-1):
        return self.payload[:limit]


def pedido_sintetico():
    """Pedido totalmente fictício equivalente ao cenário local DEMO."""
    return PedidoProvedor(
        instrucao="Use somente o contexto DEMO sintético e não invente regras.",
        solicitacao="Explique a exceção fictícia para revisão humana.",
        contexto={
            "status_pedido": "aberta",
            "tipo_excecao": "falha_personalizacao",
            "operacao": {
                "situacao_temporal": "nao_entregue_prazo_vencido",
                "dias_uteis_atraso": 2,
                "fila_operacional": "fila_tratamento",
                "idade_pendencia_dias": 3,
                "tratamento_indicado": "produzir o item novamente",
                "maquina": "DEMO-MAQUINA-01",
                "brinde_no_pedido": "dado fictício DEMO",
            },
            "transportadora": {"sla_contratado_dias_uteis": "DEMO"},
            "historico_cliente": {"pedidos_historicos": 2, "contatos_atendimento": 1},
        },
    )

def resposta_http(texto="Resposta fictícia."):
    return json.dumps({
        "choices": [{"message": {"content": texto}}]
    }).encode("utf-8")


class TestGroqProvider(unittest.TestCase):
    def test_desativado_por_padrao_e_nao_faz_http(self):
        provedor = groq_provider.GroqProvider()
        with patch.object(groq_provider, "urlopen") as http:
            with self.assertRaises(groq_provider.GroqProviderDisabledError) as contexto:
                provedor.gerar_resposta(pedido_sintetico())
        self.assertEqual(contexto.exception.categoria, "desativado")
        http.assert_not_called()

    def test_envia_contexto_sintetico_ao_endpoint_oficial(self):
        chamada = {}

        def http_falso(request, timeout):
            chamada["request"] = request
            chamada["timeout"] = timeout
            return FakeResponse(resposta_http())

        with patch.dict("os.environ", {
            "GROQ_API_KEY": "CHAVE-FICTICIA",
            "GROQ_MODEL": "openai/gpt-oss-20b",
        }, clear=True), patch.object(groq_provider, "urlopen", side_effect=http_falso):
            texto = groq_provider.GroqProvider(enabled=True, timeout=7).gerar_resposta(
                pedido_sintetico()
            )

        requisicao = chamada["request"]
        self.assertEqual(requisicao.full_url, groq_provider.ENDPOINT_CHAT_COMPLETIONS)
        self.assertEqual(requisicao.get_method(), "POST")
        self.assertEqual(requisicao.get_header("Authorization"), "Bearer CHAVE-FICTICIA")
        self.assertEqual(
            requisicao.get_header("User-agent"), groq_provider.USER_AGENT_GROQ
        )
        self.assertEqual(chamada["timeout"], 7.0)
        corpo = json.loads(requisicao.data.decode("utf-8"))
        self.assertEqual(corpo["model"], "openai/gpt-oss-20b")
        self.assertEqual(len(corpo["messages"]), 2)
        self.assertIn("DEMO-MAQUINA-01", corpo["messages"][1]["content"])
        self.assertEqual(texto, "Resposta fictícia.")

    def test_serializa_cada_pergunta_distinta_sem_reutilizar_requisicao(self):
        corpos = []

        def http_falso(request, timeout):
            corpos.append(json.loads(request.data.decode("utf-8")))
            return FakeResponse(resposta_http())

        perguntas = (
            "Qual é o status deste pedido DEMO?",
            "Qual tratamento foi indicado no caso DEMO?",
        )
        with patch.dict("os.environ", {
            "GROQ_API_KEY": "CHAVE-FICTICIA",
            "GROQ_MODEL": "MODELO-FICTICIO",
        }, clear=True), patch.object(
            groq_provider, "urlopen", side_effect=http_falso
        ) as http:
            provedor = groq_provider.GroqProvider(enabled=True)
            for pergunta in perguntas:
                pedido = replace(pedido_sintetico(), solicitacao=pergunta)
                provedor.gerar_resposta(pedido)

        self.assertEqual(http.call_count, len(perguntas))
        self.assertEqual(len(corpos), 2)
        solicitacoes_enviadas = [
            json.loads(corpo["messages"][1]["content"])["solicitacao"]
            for corpo in corpos
        ]
        self.assertEqual(solicitacoes_enviadas, list(perguntas))

    def test_schema_strict_corresponde_exatamente_ao_contrato_do_agente(self):
        chamada = {}
        def http_falso(request, timeout):
            chamada["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse(resposta_http())

        with patch.dict("os.environ", {
            "GROQ_API_KEY": "CHAVE-DEMO",
            "GROQ_MODEL": "openai/gpt-oss-20b",
        }, clear=True), patch.object(groq_provider, "urlopen", side_effect=http_falso):
            groq_provider.GroqProvider(enabled=True).gerar_resposta(pedido_sintetico())

        formato = chamada["body"]["response_format"]
        self.assertEqual(formato["type"], "json_schema")
        self.assertTrue(formato["json_schema"]["strict"])
        esquema = formato["json_schema"]["schema"]
        self.assertEqual(set(esquema["properties"]), {"diagnostico", "campos_relevantes"})
        self.assertEqual(esquema["properties"]["diagnostico"], {"type": "string"})
        self.assertEqual(esquema["properties"]["campos_relevantes"]["type"], "array")
        self.assertEqual(
            set(esquema["properties"]["campos_relevantes"]["items"]["enum"]),
            set(_CAMPOS_RELEVANTES_PERMITIDOS),
        )
        self.assertEqual(esquema["required"], ["diagnostico", "campos_relevantes"])
        self.assertFalse(esquema["additionalProperties"])

    def test_respostas_vazias_recusadas_e_incompletas_têm_erros_seguros(self):
        respostas = (
            ({"choices": [{"message": {"content": "   "}, "finish_reason": "stop"}]}, "resposta_vazia"),
            ({"choices": [{"message": {"content": None, "refusal": "DETALHE PRIVADO"}, "finish_reason": "stop"}]}, "resposta_recusada"),
            ({"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}, "resposta_incompleta"),
            ({"choices": [{"message": {}, "finish_reason": "stop"}]}, "resposta_incompleta"),
            ({"choices": []}, "resposta_incompleta"),
        )
        for payload, categoria in respostas:
            with self.subTest(categoria=categoria, payload_keys=tuple(payload)):
                corpo = json.dumps(payload).encode("utf-8")
                with patch.dict("os.environ", {
                    "GROQ_API_KEY": "CHAVE-DEMO-PRIVADA",
                    "GROQ_MODEL": "openai/gpt-oss-20b",
                }, clear=True), patch.object(
                    groq_provider, "urlopen", return_value=FakeResponse(corpo)
                ):
                    with self.assertRaises(groq_provider.GroqProviderRequestError) as erro:
                        groq_provider.GroqProvider(enabled=True).gerar_resposta(pedido_sintetico())
                self.assertEqual(erro.exception.categoria, categoria)
                self.assertNotIn("DETALHE PRIVADO", str(erro.exception))
                self.assertNotIn("CHAVE-DEMO-PRIVADA", str(erro.exception))
    def test_configuracao_ausente_nao_faz_http(self):
        provedor = groq_provider.GroqProvider(enabled=True)
        with patch.dict("os.environ", {}, clear=True), patch.object(
            groq_provider, "urlopen"
        ) as http:
            with self.assertRaises(
                groq_provider.GroqProviderConfigurationError
            ) as contexto:
                provedor.gerar_resposta(pedido_sintetico())
        self.assertEqual(contexto.exception.categoria, "configuracao")
        http.assert_not_called()

    def test_timeout_nao_expoe_conteudo_da_solicitacao(self):
        with patch.dict("os.environ", {
            "GROQ_API_KEY": "SEGREDO-FICTICIO",
            "GROQ_MODEL": "MODELO-FICTICIO",
        }, clear=True), patch.object(
            groq_provider, "urlopen", side_effect=TimeoutError("conteudo privado")
        ):
            with self.assertRaises(groq_provider.GroqProviderRequestError) as contexto:
                groq_provider.GroqProvider(enabled=True).gerar_resposta(pedido_sintetico())
        self.assertEqual(str(contexto.exception), "timeout_groq")
        self.assertNotIn("SEGREDO-FICTICIO", str(contexto.exception))
        self.assertNotIn("conteudo privado", str(contexto.exception))

    def test_erro_http_nao_expoe_corpo_ou_chave(self):
        erro = HTTPError(
            groq_provider.ENDPOINT_CHAT_COMPLETIONS, 401, "detalhe privado",
            hdrs=None, fp=BytesIO(b"resposta privada"),
        )
        with patch.dict("os.environ", {
            "GROQ_API_KEY": "SEGREDO-FICTICIO",
            "GROQ_MODEL": "MODELO-FICTICIO",
        }, clear=True), patch.object(groq_provider, "urlopen", side_effect=erro):
            with self.assertRaises(groq_provider.GroqProviderRequestError) as contexto:
                groq_provider.GroqProvider(enabled=True).gerar_resposta(pedido_sintetico())
        self.assertEqual(str(contexto.exception), "autenticacao_groq_rejeitada")
        self.assertEqual(contexto.exception.categoria, "autenticacao")
        self.assertNotIn("resposta privada", str(contexto.exception))
        self.assertNotIn("SEGREDO-FICTICIO", str(contexto.exception))

    def test_classifica_modelo_indisponivel_e_limite_sem_expor_resposta(self):
        casos = (
            (403, "autenticacao_groq_negada", "permissao"),
            (404, "modelo_groq_indisponivel", "modelo_indisponivel"),
            (429, "limite_de_requisicoes_groq", "limite_requisicoes"),
            (400, "modelo_ou_solicitacao_groq_rejeitado", "requisicao_rejeitada"),
        )
        for codigo, esperado, categoria in casos:
            with self.subTest(codigo=codigo):
                erro = HTTPError(
                    groq_provider.ENDPOINT_CHAT_COMPLETIONS,
                    codigo,
                    "detalhe privado",
                    hdrs=None,
                    fp=BytesIO(b"corpo privado"),
                )
                with patch.dict("os.environ", {
                    "GROQ_API_KEY": "CHAVE-FICTICIA",
                    "GROQ_MODEL": "MODELO-FICTICIO",
                }, clear=True), patch.object(
                    groq_provider, "urlopen", side_effect=erro
                ):
                    with self.assertRaises(
                        groq_provider.GroqProviderRequestError
                    ) as contexto:
                        groq_provider.GroqProvider(enabled=True).gerar_resposta(
                            pedido_sintetico()
                        )
                self.assertEqual(str(contexto.exception), esperado)
                self.assertEqual(contexto.exception.categoria, categoria)
                self.assertNotIn("corpo privado", str(contexto.exception))

    def test_timeout_e_falha_de_conexao_preservam_categoria_segura(self):
        erros = (
            (TimeoutError("detalhe privado"), "timeout"),
            (groq_provider.URLError("detalhe privado"), "falha_conexao"),
        )
        for erro, categoria in erros:
            with self.subTest(categoria=categoria):
                with patch.dict("os.environ", {
                    "GROQ_API_KEY": "CHAVE-FICTICIA",
                    "GROQ_MODEL": "MODELO-FICTICIO",
                }, clear=True), patch.object(
                    groq_provider, "urlopen", side_effect=erro
                ):
                    with self.assertRaises(
                        groq_provider.GroqProviderRequestError
                    ) as contexto:
                        groq_provider.GroqProvider(enabled=True).gerar_resposta(
                            pedido_sintetico()
                        )
                self.assertEqual(contexto.exception.categoria, categoria)
                self.assertNotIn("detalhe privado", str(contexto.exception))

    def test_resposta_http_malformada_e_rejeitada(self):
        with patch.dict("os.environ", {
            "GROQ_API_KEY": "CHAVE-FICTICIA",
            "GROQ_MODEL": "MODELO-FICTICIO",
        }, clear=True), patch.object(
            groq_provider, "urlopen", return_value=FakeResponse(b"{}")
        ):
            with self.assertRaises(groq_provider.GroqProviderRequestError) as contexto:
                groq_provider.GroqProvider(enabled=True).gerar_resposta(pedido_sintetico())
        self.assertEqual(str(contexto.exception), "resposta_groq_incompleta")
        self.assertEqual(contexto.exception.categoria, "resposta_incompleta")


if __name__ == "__main__":
    unittest.main()

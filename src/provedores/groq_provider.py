"""Adaptador opcional para Chat Completions do Groq, usando apenas stdlib.

O adaptador permanece desativado por padrão. Quando habilitado explicitamente,
envia ao endpoint oficial somente a solicitação e o contexto já minimizado pelo
AgenteOperacoes. Não registra credenciais, prompts ou respostas.
"""

import json
import math
import os
import socket
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from collections.abc import Mapping

try:
    from ..agente_operacoes import PedidoProvedor, _CAMPOS_RELEVANTES_PERMITIDOS
except ImportError:
    from agente_operacoes import PedidoProvedor, _CAMPOS_RELEVANTES_PERMITIDOS


ENDPOINT_CHAT_COMPLETIONS = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT_GROQ = "GoGroupOperacoes-dev/1.0"
TIMEOUT_PADRAO_SEGUNDOS = 30
TAMANHO_MAXIMO_RESPOSTA_BYTES = 1_048_576

def _formato_resposta_estruturada():
    """Schema alinhado ao contrato que o AgenteOperacoes valida localmente."""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "analise_operacional",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "diagnostico": {"type": "string"},
                    "campos_relevantes": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": sorted(_CAMPOS_RELEVANTES_PERMITIDOS),
                        },
                    },
                },
                "required": ["diagnostico", "campos_relevantes"],
                "additionalProperties": False,
            },
        },
    }


class GroqProviderError(RuntimeError):
    """Erro seguro do adaptador, sem incluir conteúdo enviado/recebido."""

    def __init__(self, codigo_seguro, categoria="indisponivel"):
        super().__init__(codigo_seguro)
        self.categoria = categoria


class GroqProviderDisabledError(GroqProviderError):
    pass


class GroqProviderConfigurationError(GroqProviderError):
    pass


class GroqProviderRequestError(GroqProviderError):
    pass


def _json_compativel(valor):
    """Converte os tipos permitidos no contexto reduzido para JSON stdlib."""
    if isinstance(valor, Mapping):
        if any(not isinstance(chave, str) for chave in valor):
            raise TypeError("chave_de_contexto_invalida")
        return {chave: _json_compativel(item) for chave, item in valor.items()}
    if isinstance(valor, (tuple, list)):
        return [_json_compativel(item) for item in valor]
    if isinstance(valor, Decimal):
        if not valor.is_finite():
            raise TypeError("numero_de_contexto_invalido")
        return format(valor, "f")
    if valor is None or isinstance(valor, (str, int, float, bool)):
        return valor
    raise TypeError("tipo_de_contexto_nao_suportado")


class GroqProvider:
    """Implementa o contrato ProvedorIA; requer habilitação explícita."""

    def __init__(
        self,
        enabled=False,
        timeout=TIMEOUT_PADRAO_SEGUNDOS,
        max_response_bytes=TAMANHO_MAXIMO_RESPOSTA_BYTES,
    ):
        if not isinstance(enabled, bool):
            raise TypeError("enabled_deve_ser_booleano")
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout_invalido")
        if (not isinstance(max_response_bytes, int)
                or isinstance(max_response_bytes, bool) or max_response_bytes <= 0):
            raise ValueError("limite_de_resposta_invalido")
        self._enabled = enabled
        self._timeout = float(timeout)
        self._max_response_bytes = max_response_bytes

    def gerar_resposta(self, pedido):
        """Faz uma chamada única ao endpoint quando explicitamente habilitado."""
        if not self._enabled:
            raise GroqProviderDisabledError(
                "provedor_groq_desativado", categoria="desativado"
            )
        if not isinstance(pedido, PedidoProvedor):
            raise TypeError("pedido_provedor_invalido")

        # As únicas credenciais/configurações lidas são variáveis de ambiente.
        api_key = os.environ.get("GROQ_API_KEY", "").strip()
        model = os.environ.get("GROQ_MODEL", "").strip()
        if not api_key or not model:
            raise GroqProviderConfigurationError(
                "GROQ_API_KEY_ou_GROQ_MODEL_indisponivel",
                categoria="configuracao",
            )

        try:
            contexto = _json_compativel(pedido.contexto)
            conteudo_usuario = json.dumps(
                {"solicitacao": pedido.solicitacao, "contexto": contexto},
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
            corpo = json.dumps(
                {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": pedido.instrucao},
                        {"role": "user", "content": conteudo_usuario},
                    ],
                    "response_format": _formato_resposta_estruturada(),
                },
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError):
            raise GroqProviderRequestError(
                "contexto_nao_serializavel", categoria="requisicao_rejeitada"
            ) from None
        requisicao = Request(
            ENDPOINT_CHAT_COMPLETIONS,
            data=corpo,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT_GROQ,
            },
            method="POST",
        )

        try:
            with urlopen(requisicao, timeout=self._timeout) as resposta:
                status = getattr(resposta, "status", 200)
                if not isinstance(status, int) or not 200 <= status < 300:
                    raise GroqProviderRequestError("resposta_http_nao_sucesso")
                dados = resposta.read(self._max_response_bytes + 1)
        except HTTPError as erro:
            codigo_http = getattr(erro, "code", None)
            erro.close()
            erros_http = {
                400: ("modelo_ou_solicitacao_groq_rejeitado", "requisicao_rejeitada"),
                401: ("autenticacao_groq_rejeitada", "autenticacao"),
                403: ("autenticacao_groq_negada", "permissao"),
                404: ("modelo_groq_indisponivel", "modelo_indisponivel"),
                429: ("limite_de_requisicoes_groq", "limite_requisicoes"),
            }
            mensagem, categoria = erros_http.get(
                codigo_http, ("erro_http_groq", "indisponivel")
            )
            raise GroqProviderRequestError(mensagem, categoria=categoria) from None
        except (TimeoutError, socket.timeout):
            raise GroqProviderRequestError("timeout_groq", categoria="timeout") from None
        except URLError:
            raise GroqProviderRequestError(
                "falha_de_conexao_groq", categoria="falha_conexao"
            ) from None
        except OSError:
            raise GroqProviderRequestError(
                "falha_de_transporte_groq", categoria="falha_conexao"
            ) from None

        if len(dados) > self._max_response_bytes:
            raise GroqProviderRequestError(
                "resposta_groq_excede_limite", categoria="resposta_invalida"
            )
        try:
            payload = json.loads(dados.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GroqProviderRequestError(
                "resposta_groq_invalida", categoria="resposta_invalida"
            ) from None
        if not isinstance(payload, dict):
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        escolha = choices[0]
        mensagem = escolha.get("message")
        if not isinstance(mensagem, dict):
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        if mensagem.get("refusal") or escolha.get("finish_reason") == "content_filter":
            raise GroqProviderRequestError(
                "resposta_groq_recusada", categoria="resposta_recusada"
            )
        motivo_fim = escolha.get("finish_reason")
        if motivo_fim not in (None, "stop"):
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        if "content" not in mensagem:
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        texto = mensagem.get("content")
        if texto is None or (isinstance(texto, str) and not texto.strip()):
            raise GroqProviderRequestError(
                "resposta_groq_vazia", categoria="resposta_vazia"
            )
        if not isinstance(texto, str):
            raise GroqProviderRequestError(
                "resposta_groq_incompleta", categoria="resposta_incompleta"
            )
        return texto.strip()

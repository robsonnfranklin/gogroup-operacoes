"""Orquestra análise estruturada sobre consulta local e contexto minimizado.

O provedor é injetado e pode estar desativado. O modelo informa um diagnóstico
e seleciona caminhos de contexto; os valores são preenchidos localmente. A
recomendação só vem do tratamento já indicado pelo motor e segue sujeita a
aprovação humana.
"""

from dataclasses import dataclass, field
import json
from types import MappingProxyType
from typing import Mapping, Protocol
import unicodedata

try:
    from .motor_priorizacao import TRATAMENTO_REPRODUZIR
except ImportError:
    from motor_priorizacao import TRATAMENTO_REPRODUZIR


INSTRUCOES_PROVEDOR = (
    "Considere o campo solicitacao como a pergunta atual do operador em cada "
    "requisição e responda a essa pergunta no campo diagnostico. Não substitua "
    "uma pergunta específica por um resumo genérico da exceção nem reutilize "
    "respostas de solicitações anteriores. Analise a exceção usando apenas os "
    "fatos e justificativas fornecidos. Se a pergunta não puder ser respondida "
    "com o contexto deste pedido ou não tiver relação com a exceção, explique "
    "essa limitação sem inventar informações. "
    "Responda exclusivamente com um objeto JSON válido com as chaves "
    "diagnostico (texto curto) e campos_relevantes (lista de caminhos de campo "
    "existentes no contexto). Não inclua valores nos caminhos: a aplicação "
    "os preencherá a partir do contexto. Não sugira tratamentos; a aplicação "
    "só apresentará o tratamento já indicado pelo motor. Não invente fatos, "
    "regras ou informação ausente. Não recalcule ou altere qualquer resultado "
    "determinístico. A análise é consultiva e qualquer recomendação exige "
    "aprovação humana."
)

_CAMPOS_OPERACIONAIS = (
    "situacao_temporal",
    "dias_uteis_atraso",
    "fila_operacional",
    "idade_pendencia_dias",
    "tratamento_indicado",
    "transportadora",
)
_CAMPOS_HISTORICO = ("pedidos_historicos", "contatos_atendimento")
_CAMPOS_TRANSPORTADORA = ("sla_contratado_dias_uteis",)
_CAMPOS_REPRODUCAO = (
    "maquina", "brinde_no_pedido", "campanha_promocional_disponivel",
)
_TERMOS_FINANCEIROS_OU_PRIORIZACAO = (
    "custo", "valor", "financeir", "probabil", "cancelamento", "receita",
    "recompra", "prioriz", "priorid", "selecion", "prejuizo", "reembolso", "reenvio",
)
_CAMPOS_RELEVANTES_PERMITIDOS = frozenset((
    "status_pedido",
    "tipo_excecao",
    "operacao.situacao_temporal",
    "operacao.dias_uteis_atraso",
    "operacao.fila_operacional",
    "operacao.idade_pendencia_dias",
    "operacao.tratamento_indicado",
    "operacao.maquina",
    "operacao.brinde_no_pedido",
    "operacao.campanha_promocional_disponivel",
    "transportadora.sla_contratado_dias_uteis",
    "historico_cliente.pedidos_historicos",
    "historico_cliente.contatos_atendimento",
))
_CATEGORIAS_ERRO_PROVEDOR_SEGURAS = frozenset((
    "autenticacao", "permissao", "limite_requisicoes", "modelo_indisponivel",
    "timeout", "falha_conexao", "desativado", "configuracao",
    "requisicao_rejeitada", "resposta_invalida", "resposta_vazia",
    "resposta_recusada", "resposta_incompleta", "indisponivel",
))


@dataclass(frozen=True)
class PedidoProvedor:
    """Entrada mínima, imutável, passada ao provedor injetado."""

    instrucao: str
    solicitacao: str
    contexto: Mapping[str, object]


class ProvedorIA(Protocol):
    """Contrato para futuro adaptador local ou API compatível."""

    def gerar_resposta(self, pedido: PedidoProvedor) -> str:
        """Produz texto explicativo; não recebe autorização para executar ações."""
        ...


def solicitacao_valida(solicitacao):
    """Exige ao menos uma letra ou número para descartar pontuação vazia."""
    return (
        isinstance(solicitacao, str)
        and any(caractere.isalnum() for caractere in solicitacao)
    )


@dataclass(frozen=True, repr=False)
class ResultadoAgente:
    """Análise estruturada consultiva; nunca substitui avaliação do motor."""

    estado: str
    diagnostico: str = field(default="", repr=False)
    informacoes_relevantes: tuple = field(default_factory=tuple, repr=False)
    informacoes_indisponiveis: tuple = field(default_factory=tuple, repr=False)
    recomendacao: str = field(default=None, repr=False)
    fundamentacao: tuple = field(default_factory=tuple, repr=False)
    categoria_erro: str = field(default=None, repr=False)
    aprovacao_humana_necessaria: bool = True

    @property
    def resposta(self):
        """Compatibilidade para consumidores antigos; equivale ao diagnóstico."""
        return self.diagnostico

    def __repr__(self):
        return (
            f"ResultadoAgente(estado={self.estado!r}, "
            f"aprovacao_humana_necessaria={self.aprovacao_humana_necessaria})"
        )


def _congelar(valor):
    """Torna recursivamente imutáveis os mapas e sequências do contexto."""
    if isinstance(valor, Mapping):
        return MappingProxyType({chave: _congelar(item) for chave, item in valor.items()})
    if isinstance(valor, (list, tuple)):
        return tuple(_congelar(item) for item in valor)
    return valor


def _textos_operacionais(textos):
    """Remove justificativas financeiras ou de priorização alheias à consulta."""
    seguros = []
    for texto in textos or ():
        if not isinstance(texto, str):
            continue
        normalizado = unicodedata.normalize("NFKD", texto.casefold())
        normalizado = "".join(
            caractere for caractere in normalizado
            if not unicodedata.combining(caractere)
        )
        if any(termo in normalizado for termo in _TERMOS_FINANCEIROS_OU_PRIORIZACAO):
            continue
        seguros.append(texto)
    return tuple(seguros)


def montar_contexto(resultado_consulta):
    """Seleciona apenas fatos operacionais pertinentes; exclui IDs e finanças."""
    if getattr(resultado_consulta, "estado", None) != "encontrado":
        raise ValueError("resultado_consulta_indisponivel")

    operacionais = getattr(resultado_consulta, "informacoes_operacionais", {}) or {}
    historico = getattr(resultado_consulta, "historico_cliente", {}) or {}
    transportadora = operacionais.get("transportadora", {}) or {}
    tratamento = operacionais.get("tratamento_indicado")
    campos_operacao = list(_CAMPOS_OPERACIONAIS)
    if tratamento == TRATAMENTO_REPRODUZIR:
        campos_operacao.extend(_CAMPOS_REPRODUCAO)
    contexto = {
        "status_pedido": getattr(resultado_consulta, "status_pedido", None),
        "tipo_excecao": getattr(resultado_consulta, "tipo_excecao", None),
        "operacao": {
            campo: operacionais.get(campo)
            for campo in campos_operacao
            if campo in operacionais and campo != "transportadora"
            and (
                campo not in _CAMPOS_REPRODUCAO
                or campo == "campanha_promocional_disponivel"
                or operacionais.get(campo) is not None
            )
            and not (
                isinstance(operacionais.get(campo), str)
                and not operacionais.get(campo).strip()
            )
        },
        "transportadora": {
            campo: transportadora.get(campo)
            for campo in _CAMPOS_TRANSPORTADORA
            if campo in transportadora
        },
        "historico_cliente": {
            campo: historico.get(campo)
            for campo in _CAMPOS_HISTORICO
            if campo in historico
        },
        "justificativas": _textos_operacionais(
            getattr(resultado_consulta, "justificativas", ())
        ),
        "regras_nao_mapeadas": _textos_operacionais(
            getattr(resultado_consulta, "regras_nao_mapeadas", ())
        ),
        "informacoes_indisponiveis": _textos_operacionais(
            getattr(resultado_consulta, "informacoes_indisponiveis", ())
        ),
    }
    return _congelar(contexto)


def _normalizar_texto(texto):
    normalizado = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(
        caractere for caractere in normalizado
        if not unicodedata.combining(caractere)
    )


def _obter_caminho(contexto, caminho):
    atual = contexto
    for parte in caminho.split("."):
        if not isinstance(atual, Mapping) or parte not in atual:
            return None
        atual = atual[parte]
    return atual


def _interpretar_resposta(texto, contexto):
    """Valida o JSON do provedor e só aceita caminhos do contexto permitido."""
    if not isinstance(texto, str) or len(texto) > 6000:
        return None
    try:
        dados = json.loads(texto)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(dados, dict) or set(dados) != {
        "diagnostico", "campos_relevantes",
    }:
        return None
    diagnostico = dados["diagnostico"]
    campos = dados["campos_relevantes"]
    if (not isinstance(diagnostico, str) or not diagnostico.strip()
            or len(diagnostico) > 1200 or not isinstance(campos, list)
            or len(campos) > len(_CAMPOS_RELEVANTES_PERMITIDOS)):
        return None
    termos_restritos = _normalizar_texto(diagnostico)
    if any(termo in termos_restritos for termo in _TERMOS_FINANCEIROS_OU_PRIORIZACAO):
        return None
    fatos = []
    vistos = set()
    for caminho in campos:
        if (not isinstance(caminho, str)
                or caminho not in _CAMPOS_RELEVANTES_PERMITIDOS
                or caminho in vistos):
            return None
        valor = _obter_caminho(contexto, caminho)
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            return None
        fatos.append((caminho, valor))
        vistos.add(caminho)
    return diagnostico.strip(), tuple(fatos)


class AgenteOperacoes:
    """Orquestra futuro provedor sem alterar regras ou resultados do motor."""

    def __init__(self, provedor: ProvedorIA):
        if not callable(getattr(provedor, "gerar_resposta", None)):
            raise TypeError("provedor_incompativel")
        self._provedor = provedor

    def responder(self, resultado_consulta, solicitacao):
        if not solicitacao_valida(solicitacao):
            return ResultadoAgente(estado="solicitacao_invalida")
        try:
            contexto = montar_contexto(resultado_consulta)
        except (AttributeError, TypeError, ValueError):
            return ResultadoAgente(estado="consulta_indisponivel")

        pedido = PedidoProvedor(
            instrucao=INSTRUCOES_PROVEDOR,
            solicitacao=solicitacao.strip(),
            contexto=contexto,
        )
        try:
            texto = self._provedor.gerar_resposta(pedido)
        except Exception as erro:
            # Preserva somente categorias allowlisted; oculta texto e detalhes.
            categoria = getattr(erro, "categoria", None)
            if categoria not in _CATEGORIAS_ERRO_PROVEDOR_SEGURAS:
                categoria = "indisponivel"
            return ResultadoAgente(
                estado="provedor_indisponivel",
                categoria_erro=categoria,
            )
        interpretado = _interpretar_resposta(texto, contexto)
        if interpretado is None:
            return ResultadoAgente(estado="resposta_invalida")
        diagnostico, fatos = interpretado
        operacao = contexto.get("operacao", {})
        tratamento = operacao.get("tratamento_indicado")
        justificativas = tuple(contexto.get("justificativas", ()))
        regras = tuple(contexto.get("regras_nao_mapeadas", ()))
        fundamentacao = justificativas + regras
        indisponiveis = tuple(contexto.get("informacoes_indisponiveis", ()))
        if not fundamentacao:
            fundamentacao = ("O serviço local não forneceu justificativas adicionais.",)
        if not indisponiveis:
            indisponiveis = ("Nenhuma indisponibilidade foi registrada na consulta.",)
        if not isinstance(tratamento, str) or not tratamento.strip():
            tratamento = None
            fundamentacao += (
                "O motor não indicou tratamento aplicável; é necessária análise humana.",
            )
        return ResultadoAgente(
            estado="aguardando_aprovacao_humana",
            diagnostico=diagnostico,
            informacoes_relevantes=fatos,
            informacoes_indisponiveis=indisponiveis,
            recomendacao=tratamento,
            fundamentacao=fundamentacao,
            aprovacao_humana_necessaria=True,
        )

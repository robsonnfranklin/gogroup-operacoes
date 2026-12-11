"""Motor determinístico de avaliação e priorização de pedidos.

Todas as leituras são locais e ocorrem somente na execução manual. Avaliações
individuais permanecem em memória e nunca são impressas ou salvas. O motor não
executa reenvio, reembolso ou cancelamento. Sem regra documentada de elegibilidade
e desempate oficiais, utiliza a metodologia proposta neste módulo, que não representa política oficial da GoGroup. A seleção proposta não autoriza operações.
"""

import csv
import hashlib
import json
import re
import unittest
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

try:
    from .regras_cancelamento import (
        interpretar_probabilidade, ler_tabela, obter_probabilidade,
    )
except ImportError:
    from regras_cancelamento import (
        interpretar_probabilidade, ler_tabela, obter_probabilidade,
    )


DADOS = Path(__file__).resolve().parent.parent / "data" / "raw"
ARQUIVO_PARAMETROS = DADOS / "parametros.md"
ARQUIVOS = {
    "pedidos": DADOS / "pedidos_excecao.csv",
    "clientes": DADOS / "clientes.csv",
    "transportadoras": DADOS / "transportadoras.csv",
}
CODIFICACOES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")

DATA_REFERENCIA = date(2026, 9, 30)
DATA_INICIAL_PEDIDOS = date(2026, 8, 1)
DATA_FINAL_PEDIDOS = date(2026, 9, 27)

# Calendário nacional explicitamente informado pelo cenário. Sábados e
# domingos também são excluídos. Não são acrescentados feriados locais.
FERIADOS_NACIONAIS = frozenset({
    date(2026, 9, 7),
    date(2026, 10, 12),
})

# Custo unitário por contato; média ponderada de WhatsApp, e-mail e Reclame Aqui.
# Não é multiplicado por pedidos, pois não há contagem de contatos por pedido.
CUSTO_UNITARIO_ATENDIMENTO_POR_CONTATO = Decimal("9.00")
CANAIS_ATENDIMENTO_CUSTO = ("WhatsApp", "e-mail", "Reclame Aqui")

CAMPOS = {
    "referencia_pedido": ("order_id",),
    "customer_id": ("customer_id",),
    "transportadora": ("transportadora",),
    "uf_pedido": ("uf",),
    "uf_atendida": ("uf_atendida",),
    "tipo_excecao": ("tipo_excecao",),
    "status": ("status",),
    "data_abertura_excecao": ("data_abertura_excecao",),
    "valor_pedido": ("valor", "valor_pedido", "valor_total"),
    "marca": ("marca",),
    "data_pedido": ("data_pedido",),
    "data_entrega": ("data_entrega",),
    "data_prometida": ("data_prometida",),
    "pedidos_historicos": ("n_pedidos", "pedidos_historicos", "qtd_pedidos_historicos"),
    "receita_acumulada": ("receita_acumulada", "valor_receita_acumulada", "receita_total"),
    "contatos_atendimento": ("n_contatos_atendimento", "contatos_atendimento", "qtd_contatos_atendimento"),
    "sla": ("sla_contratado_dias_uteis", "sla_contratado", "sla"),
    "custo_frete_referencia": ("custo_medio_frete", "custo_frete", "valor_frete", "frete"),
}


@dataclass(frozen=True)
class AvaliacaoPedido:
    """Avaliação individual em memória; referência interna omitida do repr."""

    situacao_temporal: str
    dias_uteis_atraso: Optional[int]
    probabilidade_cancelamento: Optional[Decimal]
    valor_pedido: Optional[Decimal]
    historico_cliente: dict
    transportadora: dict
    exige_analise_humana: bool
    justificativas: tuple
    estado_elegibilidade: str
    fila_operacional: str
    idade_pendencia_dias: Optional[int]
    tratamento_indicado: Optional[str]
    custo_reenvio_referencia: Optional[Decimal]
    custo_reembolso_referencia: Optional[Decimal]
    exposicao_esperada_reembolso: Optional[Decimal]
    comparacao_alternativas_documentada: bool
    reenvio_aplicabilidade_documentada: Optional[bool]
    diferenca_custos_alternativas: Optional[Decimal]
    probabilidade_recompra_base: Optional[Decimal]
    probabilidade_recompra_ajustada: Optional[Decimal]
    estado_ajuste_recompra: str
    horizonte_recompra_meses: Optional[int]
    referencia_pedido: Optional[str] = field(default=None, repr=False)
    status_pedido: Optional[str] = field(default=None, repr=False)
    tipo_excecao: Optional[str] = field(default=None, repr=False)


@dataclass
class ResultadoMotor:
    """Resultados agregados da execução local do motor."""

    avaliacoes: tuple
    pedidos_fonte: int
    pedidos_populacao: int
    pedidos_sem_data_pedido: int
    pedidos_data_pedido_invalida: int
    pedidos_fora_periodo: int
    pedidos_sem_cliente: int
    pedidos_sem_transportadora: int
    referencias_duplicadas: bool
    tabela_probabilidades_apta: bool
    falha_validacao: bool = False
    motivo_falha: str = ""
    parametros_operacionais_apto: bool = False
    capacidade_tratativas_por_dia: Optional[int] = None
    tempo_medio_tratativa_minutos: Optional[Decimal] = None
    parametros_financeiros_apto: bool = False
    assinatura_populacao_pedidos: str = field(default="", repr=False)


@dataclass(frozen=True)
class ItemPriorizado:
    """Posição proposta em memória; avaliação não aparece no repr."""

    avaliacao: AvaliacaoPedido = field(repr=False)
    posicao: int
    selecionado: bool
    justificativa: str
    probabilidade_nao_aplicavel_ou_ausente: bool
    exige_analise_humana: bool


@dataclass(frozen=True)
class ResultadoPriorizacao:
    """Resultado da proposta, separado das recomendações de tratamento."""

    itens: tuple
    quantidade_candidatos: int
    quantidade_selecionada: int
    quantidade_acima_capacidade: Optional[int]
    capacidade_disponivel: bool


ROTULO_PRIORIZACAO_PROPOSTA = (
    "Proposta da solução; não representa política oficial da GoGroup"
)

@dataclass(frozen=True)
class ParametrosFinanceiros:
    """Parâmetros de custo e fórmulas lidos localmente do documento oficial."""

    proporcao_cmv: Optional[Decimal]
    formula_reenvio_documentada: bool
    formula_reembolso_documentada: bool
    exposicao_reembolso_sustentada: bool
    apto: bool


@dataclass(frozen=True)
class ParametrosRecompra:
    """Regra de recompra carregada do documento oficial."""

    limite_receita_acumulada: Optional[Decimal]
    probabilidade_acima_limite: Optional[Decimal]
    probabilidade_demais_clientes: Optional[Decimal]
    horizonte_meses: Optional[int]
    reducao_por_excecao_mal_resolvida_documentada: bool
    apto: bool


def normalizar_nome(valor):
    return re.sub(r"\s+", "_", (valor or "").strip().casefold())


def normalizar_rotulo_parametro(valor):
    texto = unicodedata.normalize("NFKD", valor.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", texto)


def interpretar_capacidade(valor):
    correspondencia = re.fullmatch(
        r"\s*(\d+)\s*(?:tratativas?(?:\s*/\s*dia)?|pedidos?|por\s+dia)?\s*",
        valor,
        flags=re.IGNORECASE,
    )
    if not correspondencia:
        return None
    capacidade = int(correspondencia.group(1))
    return capacidade if capacidade > 0 else None


def interpretar_tempo_tratativa(valor):
    """Converte duração explicitamente unitizada em minutos, sem adivinhar."""
    valor = valor.strip().strip("*_`").strip()
    correspondencia = re.fullmatch(
        r"\s*(\d+(?:[.,]\d+)?)\s*(segundos?|secs?|s|minutos?|mins?|min|horas?|hrs?|h)"
        r"(?:\s+por\s+tratativa)?\s*[.]?\s*",
        valor,
        flags=re.IGNORECASE,
    )
    if not correspondencia:
        return None
    try:
        quantidade = Decimal(correspondencia.group(1).replace(",", "."))
    except InvalidOperation:
        return None
    unidade = correspondencia.group(2).casefold()
    if unidade.startswith(("seg", "sec")) or unidade == "s":
        quantidade /= Decimal(60)
    elif unidade.startswith("h"):
        quantidade *= Decimal(60)
    return quantidade if quantidade > 0 and quantidade.is_finite() else None


def ler_parametros_operacionais():
    """Lê localmente os dois parâmetros por rótulos/formatos explícitos."""
    rotulos = {
        "quantidadedetratativaspordia": "capacidade",
        "quantidadediariadetratativas": "capacidade",
        "tempomedioportratativa": "tempo",
        "tempomediodeumatratativa": "tempo",
    }
    encontrados = {"capacidade": [], "tempo": []}
    conteudo = None
    for codificacao in CODIFICACOES:
        try:
            conteudo = ARQUIVO_PARAMETROS.read_text(encoding=codificacao)
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            return None, None, False
    if conteudo is None:
        return None, None, False

    for linha in conteudo.splitlines():
        # O documento também expressa a capacidade como uma afirmação textual
        # (“N tratativas por dia”), sem rótulo e separador de chave/valor.
        capacidade_textual = re.search(
            r"(?<!\d)(\d+)\s+tratativas?\s+por\s+dia\b",
            linha,
            flags=re.IGNORECASE,
        )
        if capacidade_textual:
            encontrados["capacidade"].append(capacidade_textual.group(1))
            continue

        partes = [parte.strip() for parte in linha.strip().strip("|").split("|")]
        if len(partes) >= 2:
            rotulo, valor = partes[0], partes[1]
        elif ":" in linha:
            rotulo, valor = linha.split(":", 1)
        elif "=" in linha:
            rotulo, valor = linha.split("=", 1)
        else:
            continue

        rotulo = re.sub(r"^[\s>*_`#-]+|[\s*_`]+$", "", rotulo)
        tipo = rotulos.get(normalizar_rotulo_parametro(rotulo))
        if tipo:
            encontrados[tipo].append(valor.strip().strip("*_` "))

    if any(len(valores) != 1 for valores in encontrados.values()):
        return None, None, False
    capacidade = interpretar_capacidade(encontrados["capacidade"][0])
    tempo = interpretar_tempo_tratativa(encontrados["tempo"][0])
    apto = capacidade is not None and tempo is not None
    return capacidade, tempo, apto


def normalizar_regra_financeira(valor):
    texto = unicodedata.normalize("NFKD", valor.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.strip().strip("*_` "))


def interpretar_proporcao_cmv(valor):
    texto = normalizar_regra_financeira(valor)
    correspondencia = re.fullmatch(
        r"(\d+(?:[.,]\d+)?)\s*%\s+do valor do pedido(?:,?\s+em media)?[.]?",
        texto,
    )
    if not correspondencia:
        return None
    try:
        percentual = Decimal(correspondencia.group(1).replace(",", "."))
    except InvalidOperation:
        return None
    if not percentual.is_finite() or percentual < 0 or percentual > 100:
        return None
    return percentual / Decimal(100)


def ler_parametros_financeiros():
    """Valida fórmulas e taxa de CMV sem exibir parâmetros do documento."""
    texto = None
    for codificacao in CODIFICACOES:
        try:
            texto = ARQUIVO_PARAMETROS.read_text(encoding=codificacao)
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            break
    if texto is None:
        return ParametrosFinanceiros(None, False, False, False, False)

    linhas = {}
    for linha in texto.splitlines():
        if "|" not in linha:
            continue
        celulas = [celula.strip() for celula in linha.strip().strip("|").split("|")]
        if len(celulas) < 2:
            continue
        rotulo = normalizar_rotulo_parametro(celulas[0].strip("*_` "))
        if rotulo in {"custodamercadoriacmv", "custodereenvio", "custodereembolso"}:
            linhas.setdefault(rotulo, []).append(celulas[1].strip())

    chaves = ("custodamercadoriacmv", "custodereenvio", "custodereembolso")
    if any(len(linhas.get(chave, ())) != 1 for chave in chaves):
        return ParametrosFinanceiros(None, False, False, False, False)

    proporcao = interpretar_proporcao_cmv(linhas[chaves[0]][0])
    regra_reenvio = normalizar_regra_financeira(linhas[chaves[1]][0])
    regra_reembolso = normalizar_regra_financeira(linhas[chaves[2]][0]).strip(" .")
    formula_reenvio = bool(re.search(
        r"cmv do pedido\s*\+\s*frete medio da transportadora",
        regra_reenvio,
    ))
    formula_reembolso = regra_reembolso == "valor pago pelo cliente"

    # O documento define a probabilidade do evento cancelar + pedir reembolso
    # e o custo do reembolso como valor pago. A exposição esperada usa P(evento)*custo.
    evento = "probabilidade de o cliente cancelar e pedir reembolso"
    exposicao_sustentada = (
        evento in normalizar_regra_financeira(texto)
        and formula_reembolso
    )
    apto = proporcao is not None and formula_reenvio and formula_reembolso
    return ParametrosFinanceiros(
        proporcao, formula_reenvio, formula_reembolso, exposicao_sustentada, apto
    )


def custo_reenvio_referencia(valor_pedido, frete_referencia, parametros):
    """CMV percentual do pedido mais frete médio de referência da transportadora."""
    if (not parametros.formula_reenvio_documentada or parametros.proporcao_cmv is None
            or valor_pedido is None or frete_referencia is None
            or valor_pedido < 0 or frete_referencia < 0):
        return None
    return valor_pedido * parametros.proporcao_cmv + frete_referencia


def custo_reembolso_referencia(valor_pago, parametros):
    """O parâmetro do cenário define o reembolso como valor pago pelo cliente."""
    if (not parametros.formula_reembolso_documentada or valor_pago is None
            or valor_pago < 0):
        return None
    return valor_pago


def exposicao_esperada_reembolso(probabilidade, custo_reembolso, parametros):
    """Calcula P(cancelamento + pedido de reembolso) × custo se ocorrer."""
    if (not parametros.exposicao_reembolso_sustentada or probabilidade is None
            or custo_reembolso is None or not Decimal(0) <= probabilidade <= Decimal(1)):
        return None
    return probabilidade * custo_reembolso


def ler_parametros_recompra():
    """Lê a segmentação e as probabilidades sem expor os valores do documento."""
    texto = None
    for codificacao in CODIFICACOES:
        try:
            texto = ARQUIVO_PARAMETROS.read_text(encoding=codificacao)
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            break
    if texto is None:
        return ParametrosRecompra(None, None, None, None, False, False)

    dentro_secao = False
    regra_limite = []
    regra_demais = []
    regra_reducao = False
    for linha in texto.splitlines():
        linha_normalizada = normalizar_regra_financeira(linha)
        if linha_normalizada.startswith("## "):
            dentro_secao = linha_normalizada.strip("# ") == "valor do cliente"
            continue
        if not dentro_secao:
            continue
        conteudo = linha_normalizada.strip().lstrip("-* ")
        limite = re.fullmatch(
            r"clientes com receita acumulada acima de (.+?) recompram em "
            r"(\d+)\s+meses em (.+?) dos casos[.]?",
            conteudo,
        )
        demais = re.fullmatch(
            r"os demais recompram em (.+?) dos casos[.]?",
            conteudo,
        )
        if limite:
            regra_limite.append(limite.groups())
        if demais:
            regra_demais.append(demais.group(1))
        if "excecao mal resolvida" in conteudo and "reduzida pela metade" in conteudo:
            regra_reducao = True

    if len(regra_limite) != 1 or len(regra_demais) != 1:
        return ParametrosRecompra(None, None, None, None, regra_reducao, False)

    texto_limite, texto_horizonte, texto_prob_alta = regra_limite[0]
    # A normalização textual usada para reconhecer os rótulos deixa "r$" em
    # minúsculas; numero_decimal espera o prefixo monetário canônico "R$".
    texto_limite = re.sub(r"^r\$", "R$", texto_limite.strip())
    limite_receita = numero_decimal(texto_limite)
    prob_alta = interpretar_probabilidade(texto_prob_alta)
    prob_demais = interpretar_probabilidade(regra_demais[0])
    try:
        horizonte = int(texto_horizonte)
    except ValueError:
        horizonte = None
    apto = (
        limite_receita is not None and limite_receita >= 0
        and prob_alta is not None and prob_demais is not None
        and horizonte is not None and horizonte > 0
        and regra_reducao
    )
    return ParametrosRecompra(
        limite_receita, prob_alta, prob_demais, horizonte, regra_reducao, apto
    )


def calcular_probabilidades_recompra(
    receita_acumulada, parametros, excecao_mal_resolvida=None
):
    """Retorna (base, ajustada, estado); desconhecido nunca é presumido falso."""
    if (not parametros.apto or receita_acumulada is None
            or not receita_acumulada.is_finite() or receita_acumulada < 0):
        return None, None, "dados_ou_parametros_indisponiveis"

    if receita_acumulada > parametros.limite_receita_acumulada:
        base = parametros.probabilidade_acima_limite
    else:
        base = parametros.probabilidade_demais_clientes

    if excecao_mal_resolvida is True:
        if not parametros.reducao_por_excecao_mal_resolvida_documentada:
            return base, None, "regra_de_reducao_indisponivel"
        return base, base / Decimal(2), "reducao_aplicada"
    if excecao_mal_resolvida is False:
        return base, base, "reducao_nao_aplicavel"
    return base, None, "ajuste_indeterminado"


class TestPriorizacaoProposta(unittest.TestCase):
    """Valida a proposta somente com avaliações sintéticas."""

    @staticmethod
    def avaliacao(exposicao, probabilidade, atraso, idade, fila="fila_tratamento", tratamento=None):
        from types import SimpleNamespace
        return SimpleNamespace(
            exposicao_esperada_reembolso=exposicao,
            probabilidade_cancelamento=probabilidade,
            dias_uteis_atraso=atraso,
            idade_pendencia_dias=idade,
            fila_operacional=fila,
            exige_analise_humana=tratamento is None,
            tratamento_indicado=tratamento,
        )

    def test_ordenacao_por_exposicao_e_desempate_por_probabilidade(self):
        a = self.avaliacao(Decimal("10"), Decimal("0.2"), 4, 3)
        b = self.avaliacao(Decimal("10"), Decimal("0.3"), 1, 2)
        c = self.avaliacao(Decimal("9"), Decimal("0.9"), 8, 8)
        resultado = priorizar_pedidos((a, b, c), 3)
        self.assertEqual([item.avaliacao for item in resultado.itens], [b, a, c])

    def test_usa_atraso_e_idade_em_empates_sucessivos(self):
        a = self.avaliacao(Decimal("5"), Decimal("0.2"), 2, 3)
        b = self.avaliacao(Decimal("5"), Decimal("0.2"), 4, 1)
        c = self.avaliacao(Decimal("5"), Decimal("0.2"), 4, 7)
        resultado = priorizar_pedidos((a, b, c), 3)
        self.assertEqual([item.avaliacao for item in resultado.itens], [c, b, a])

    def test_ausencias_nao_viram_zero_e_sao_sinalizadas(self):
        sem_prob = self.avaliacao(None, None, 5, 2)
        prob_zero_real = self.avaliacao(None, Decimal("0"), 1, 1)
        resultado = priorizar_pedidos((sem_prob, prob_zero_real), 1)
        self.assertIs(resultado.itens[0].avaliacao, prob_zero_real)
        self.assertTrue(resultado.itens[1].probabilidade_nao_aplicavel_ou_ausente)
        self.assertIn("não foi substituída por zero", resultado.itens[1].justificativa)

    def test_filtra_fila_e_respeita_capacidade_com_excedente(self):
        a = self.avaliacao(Decimal("3"), Decimal("0.3"), 3, 3, tratamento=TRATAMENTO_REPRODUZIR)
        b = self.avaliacao(Decimal("2"), Decimal("0.2"), 2, 2)
        c = self.avaliacao(Decimal("1"), Decimal("0.1"), 1, 1)
        acompanhamento = self.avaliacao(Decimal("99"), Decimal("0.9"), 9, 9, fila="acompanhamento_cliente")
        resultado = priorizar_pedidos((a, b, c, acompanhamento), 2)
        self.assertEqual(resultado.quantidade_candidatos, 3)
        self.assertEqual(resultado.quantidade_selecionada, 2)
        self.assertEqual(resultado.quantidade_acima_capacidade, 1)
        self.assertEqual(sum(item.selecionado for item in resultado.itens), 2)
        self.assertEqual(resultado.itens[0].avaliacao.tratamento_indicado, TRATAMENTO_REPRODUZIR)
        self.assertTrue(resultado.itens[1].exige_analise_humana)

    def test_capacidade_indisponivel_nao_seleciona(self):
        candidato = self.avaliacao(Decimal("1"), Decimal("0.1"), 1, 1)
        resultado = priorizar_pedidos((candidato,), None)
        self.assertEqual(resultado.quantidade_selecionada, 0)
        self.assertIsNone(resultado.quantidade_acima_capacidade)
        self.assertFalse(resultado.capacidade_disponivel)
        self.assertIn("Capacidade diária não validada", resultado.itens[0].justificativa)

def _parametros_recompra_ficticios():
    """Fixture exclusiva dos testes; não representa valores do negócio."""
    return ParametrosRecompra(
        limite_receita_acumulada=Decimal("1000"),
        probabilidade_acima_limite=Decimal("0.4"),
        probabilidade_demais_clientes=Decimal("0.2"),
        horizonte_meses=12,
        reducao_por_excecao_mal_resolvida_documentada=True,
        apto=True,
    )


class TestProbabilidadeRecompra(unittest.TestCase):
    """Testes unitários com valores fictícios, sem leitura de dados locais."""

    def test_segmento_acima_do_limite(self):
        base, ajustada, estado = calcular_probabilidades_recompra(
            Decimal("1001"), _parametros_recompra_ficticios()
        )
        self.assertEqual(base, Decimal("0.4"))
        self.assertIsNone(ajustada)
        self.assertEqual(estado, "ajuste_indeterminado")

    def test_limite_inclusivo_no_segmento_demais_clientes(self):
        base, _, _ = calcular_probabilidades_recompra(
            Decimal("1000"), _parametros_recompra_ficticios(), False
        )
        self.assertEqual(base, Decimal("0.2"))

    def test_reducao_aplicada_somente_quando_confirmada(self):
        base, ajustada, estado = calcular_probabilidades_recompra(
            Decimal("1001"), _parametros_recompra_ficticios(), True
        )
        self.assertEqual(ajustada, base / Decimal(2))
        self.assertEqual(estado, "reducao_aplicada")

    def test_condicao_desconhecida_preserva_base_e_sinaliza(self):
        base, ajustada, estado = calcular_probabilidades_recompra(
            Decimal("500"), _parametros_recompra_ficticios(), None
        )
        self.assertEqual(base, Decimal("0.2"))
        self.assertIsNone(ajustada)
        self.assertEqual(estado, "ajuste_indeterminado")

    def test_receita_ausente_nao_define_segmento(self):
        base, ajustada, estado = calcular_probabilidades_recompra(
            None, _parametros_recompra_ficticios()
        )
        self.assertIsNone(base)
        self.assertIsNone(ajustada)
        self.assertEqual(estado, "dados_ou_parametros_indisponiveis")


def reenvio_aplicavel_por_regra(marca, tipo_excecao):
    """Reconhece a condição positiva documentada; demais casos ficam indeterminados."""
    marca_norm = normalizar_rotulo_parametro(marca or "")
    excecao_norm = normalizar_rotulo_parametro(tipo_excecao or "")
    categorias_falha_personalizacao = {
        "falhadepersonalizacao",
        "falhapersonalizacao",  # forma categórica existente no CSV
    }
    if marca_norm == "gocase" and excecao_norm in categorias_falha_personalizacao:
        return True
    return None


def testar_regra_reenvio_personalizacao():
    """Teste unitário sintético da equivalência e da exigência de marca."""
    assert reenvio_aplicavel_por_regra("Gocase", "falha_personalizacao") is True
    assert reenvio_aplicavel_por_regra("gOcAsE", "falha de personalização") is True
    assert reenvio_aplicavel_por_regra("outra_marca", "falha_personalizacao") is None
    assert reenvio_aplicavel_por_regra("Gocase", "outra_excecao") is None
    return 4


TRATAMENTO_REPRODUZIR = "produzir o item novamente"


def tratamento_indicado_por_regra(marca, tipo_excecao):
    """Retorna o tratamento explicitamente definido para a exceção reconhecida."""
    if reenvio_aplicavel_por_regra(marca, tipo_excecao) is True:
        return TRATAMENTO_REPRODUZIR
    return None


def comparar_alternativas_se_aplicavel(
    custo_reenvio, custo_reembolso, reenvio_aplicavel,
    reembolso_aplicavel, tratamento_indicado,
):
    """Não compara alternativas quando a regra já indica produzir novamente."""
    if tratamento_indicado == TRATAMENTO_REPRODUZIR:
        return None
    return comparar_custos_alternativas(
        custo_reenvio, custo_reembolso, reenvio_aplicavel, reembolso_aplicavel
    )


class TestTratamentoRegraPersonalizacao(unittest.TestCase):
    """Casos sintéticos; não lê CSVs nem parâmetros."""

    def test_gocase_falha_personalizacao_indica_nova_producao(self):
        self.assertEqual(
            tratamento_indicado_por_regra("Gocase", "falha_personalizacao"),
            TRATAMENTO_REPRODUZIR,
        )

    def test_forma_oficial_com_preposicao_e_acento(self):
        self.assertEqual(
            tratamento_indicado_por_regra("Gocase", "falha de personalização"),
            TRATAMENTO_REPRODUZIR,
        )

    def test_marca_diferente_nao_indica_tratamento(self):
        self.assertIsNone(
            tratamento_indicado_por_regra("outra_marca", "falha_personalizacao")
        )

    def test_outra_excecao_exige_mapeamento_humano(self):
        self.assertIsNone(
            tratamento_indicado_por_regra("Gocase", "outra_excecao")
        )

    def test_tratamento_indicado_nao_compara_com_reembolso(self):
        diferenca = comparar_alternativas_se_aplicavel(
            Decimal("10"), Decimal("8"), True, True, TRATAMENTO_REPRODUZIR
        )
        self.assertIsNone(diferenca)


class TestCustoUnitarioAtendimento(unittest.TestCase):
    """Valida o parâmetro unitário sem ler dados nem multiplicá-lo por pedidos."""

    def test_valor_e_canais_da_media_ponderada(self):
        self.assertEqual(
            CUSTO_UNITARIO_ATENDIMENTO_POR_CONTATO,
            Decimal("9.00"),
        )
        self.assertEqual(
            CANAIS_ATENDIMENTO_CUSTO,
            ("WhatsApp", "e-mail", "Reclame Aqui"),
        )


def comparar_custos_alternativas(
    custo_reenvio, custo_reembolso, reenvio_aplicavel, reembolso_aplicavel
):
    """Compara referências somente se ambas as aplicações estiverem documentadas."""
    if (custo_reenvio is None or custo_reembolso is None
            or reenvio_aplicavel is not True or reembolso_aplicavel is not True):
        return None
    return custo_reenvio - custo_reembolso


def normalizar_chave(valor):
    if valor is None:
        return None
    chave = " ".join(valor.split()).casefold()
    return chave or None


def localizar_coluna(cabecalhos, campo):
    mapa = {normalizar_nome(nome): nome for nome in cabecalhos}
    for candidato in CAMPOS[campo]:
        coluna = mapa.get(normalizar_nome(candidato))
        if coluna is not None:
            return coluna
    return None


def ler_csv(caminho):
    """Carrega CSV local com codificações usuais; não imprime células."""
    ultimo_erro = "não foi possível decodificar"
    for codificacao in CODIFICACOES:
        try:
            with caminho.open("r", encoding=codificacao, newline="") as arquivo:
                leitor = csv.DictReader(arquivo, strict=True)
                if leitor.fieldnames is None:
                    return [], []
                return leitor.fieldnames, list(leitor)
        except UnicodeDecodeError:
            ultimo_erro = "erro de codificação"
        except (OSError, csv.Error) as erro:
            raise ValueError(type(erro).__name__) from None
    raise ValueError(ultimo_erro)


def numero_decimal(valor):
    """Interpreta decimal/moeda validando formato e mantendo Decimal."""
    if valor is None:
        return None
    texto = valor.strip()
    if not texto:
        return None
    if texto.startswith("R$"):
        texto = texto[2:].strip()
    elif "R$" in texto:
        return None
    texto = texto.replace(" ", "")

    parenteses = texto.startswith("(") and texto.endswith(")")
    if "(" in texto or ")" in texto:
        if not parenteses:
            return None
        texto = texto[1:-1]
        if texto.startswith(("+", "-")):
            return None

    sinal = ""
    if texto.startswith(("+", "-")):
        sinal, texto = texto[0], texto[1:]
    if not texto or not re.fullmatch(r"\d+(?:[.,]\d+)*", texto):
        return None

    ponto, virgula = "." in texto, "," in texto
    if ponto and virgula:
        separador_decimal = "." if texto.rfind(".") > texto.rfind(",") else ","
        separador_milhar = "," if separador_decimal == "." else "."
        inteiro, fracao = texto.rsplit(separador_decimal, 1)
        grupos = inteiro.split(separador_milhar)
        if (not 1 <= len(fracao) <= 2 or not fracao.isdigit()
                or not 1 <= len(grupos[0]) <= 3 or not grupos[0].isdigit()
                or any(len(grupo) != 3 or not grupo.isdigit() for grupo in grupos[1:])):
            return None
        normalizado = "".join(grupos) + "." + fracao
    elif ponto or virgula:
        separador = "." if ponto else ","
        partes = texto.split(separador)
        if len(partes) == 2 and len(partes[1]) != 3:
            if not partes[0].isdigit() or not partes[1].isdigit() or len(partes[1]) > 2:
                return None
            normalizado = partes[0] + "." + partes[1]
        else:
            if (not 1 <= len(partes[0]) <= 3 or not partes[0].isdigit()
                    or any(len(grupo) != 3 or not grupo.isdigit() for grupo in partes[1:])):
                return None
            normalizado = "".join(partes)
    else:
        normalizado = texto

    try:
        resultado = Decimal(sinal + normalizado)
    except InvalidOperation:
        return None
    if parenteses:
        resultado = -abs(resultado)
    return resultado if resultado.is_finite() else None


def interpretar_data(valor):
    if valor is None or not valor.strip():
        return None
    valor = valor.strip()
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for formato in (
        "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y",
        "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S",
    ):
        try:
            return datetime.strptime(valor, formato).date()
        except ValueError:
            continue
    return None


def classificar_fila(status):
    """Mapeia somente os quatro status operacionais definidos pelo negócio."""
    normalizado = " ".join((status or "").split()).casefold()
    filas = {
        "aberta": "fila_tratamento",
        "em_analise": "fila_tratamento",
        "aguardando_transportadora": "acompanhamento_transportadora",
        "aguardando_cliente": "acompanhamento_cliente",
    }
    return filas.get(normalizado, "status_nao_mapeado")


def calcular_idade_pendencia(data_abertura_bruta):
    """Retorna idade em dias corridos até a referência, se a data for válida."""
    abertura = interpretar_data(data_abertura_bruta)
    if abertura is None or abertura > DATA_REFERENCIA:
        return None
    return (DATA_REFERENCIA - abertura).days


def dias_uteis_atraso(data_prometida, data_final):
    """Conta dias úteis após o prazo até a data final inclusive."""
    if data_final <= data_prometida:
        return 0
    total = 0
    atual = data_prometida + timedelta(days=1)
    while atual <= data_final:
        if atual.weekday() < 5 and atual not in FERIADOS_NACIONAIS:
            total += 1
        atual += timedelta(days=1)
    return total


def avaliar_tempo(data_entrega, data_prometida, data_pedido):
    """Classifica prazo na data fixa de referência e devolve atraso provisório."""
    entrega_ausente = data_entrega is None or not data_entrega.strip()
    prometida_ausente = data_prometida is None or not data_prometida.strip()
    entrega = interpretar_data(data_entrega) if not entrega_ausente else None

    if not entrega_ausente and entrega is None:
        return "data_entrega_invalida", None, True
    if entrega is not None and entrega < data_pedido:
        return "entrega_anterior_ao_pedido", None, True

    # Uma entrega posterior à referência ainda não ocorreu para esta avaliação.
    ainda_nao_entregue = entrega_ausente or (
        entrega is not None and entrega > DATA_REFERENCIA
    )
    prometida = interpretar_data(data_prometida) if not prometida_ausente else None
    if prometida_ausente:
        return "data_prometida_ausente", None, True
    if prometida is None:
        return "data_prometida_invalida", None, True

    if ainda_nao_entregue:
        if prometida >= DATA_REFERENCIA:
            return "dentro_do_prazo", 0, False
        atraso = dias_uteis_atraso(prometida, DATA_REFERENCIA)
        if atraso == 0:
            return "dentro_do_prazo", 0, False
        return "nao_entregue_prazo_vencido", atraso, False

    if entrega is None:
        return "data_entrega_invalida", None, True
    if entrega < prometida:
        return "entregue_no_prazo_ou_antecipado", 0, False
    atraso = dias_uteis_atraso(prometida, entrega)
    if atraso:
        return "entregue_com_atraso", atraso, False
    return "entregue_no_prazo_ou_antecipado", 0, False


def construir_chave_transportadora(linha, col_transportadora, col_uf):
    transportadora = normalizar_chave(linha.get(col_transportadora))
    uf = normalizar_chave(linha.get(col_uf))
    return (transportadora, uf) if transportadora and uf else None


def contar_duplicidades(chaves):
    contagens = Counter(chave for chave in chaves if chave is not None)
    duplicadas = sum(quantidade > 1 for quantidade in contagens.values())
    excedentes = sum(quantidade - 1 for quantidade in contagens.values() if quantidade > 1)
    return duplicadas, excedentes


def assinar_populacao_pedidos(pedidos):
    """Assinatura estável da população filtrada, independente da ordem das linhas."""
    registros = sorted(
        json.dumps(pedido, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        for pedido in pedidos
    )
    conteudo = json.dumps(registros, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(conteudo.encode("utf-8")).hexdigest()


def campos_da_tabela(cabecalhos, campos):
    return {campo: localizar_coluna(cabecalhos, campo) for campo in campos}


def avaliar_pedidos():
    """Carrega fontes e retorna avaliações agregadas e individuais em memória."""
    try:
        headers_p, pedidos = ler_csv(ARQUIVOS["pedidos"])
        headers_c, clientes = ler_csv(ARQUIVOS["clientes"])
        headers_t, transportadoras = ler_csv(ARQUIVOS["transportadoras"])
    except (OSError, ValueError) as erro:
        return ResultadoMotor(
            (), 0, 0, 0, 0, 0, 0, 0, False, False, True, type(erro).__name__
        )

    capacidade_dia, tempo_medio_minutos, parametros_operacionais_apto = (
        ler_parametros_operacionais()
    )
    parametros_financeiros = ler_parametros_financeiros()
    parametros_recompra = ler_parametros_recompra()

    campos_p = campos_da_tabela(headers_p, (
        "referencia_pedido", "customer_id", "transportadora", "uf_pedido", "tipo_excecao",
        "status", "valor_pedido", "data_pedido", "data_entrega", "data_prometida",
    ))
    # data_abertura_excecao é opcional: a ausência não interrompe a avaliação.
    campo_data_abertura = localizar_coluna(headers_p, "data_abertura_excecao")
    campo_marca = localizar_coluna(headers_p, "marca")
    campos_c = campos_da_tabela(headers_c, (
        "customer_id", "pedidos_historicos", "receita_acumulada",
        "contatos_atendimento",
    ))
    campos_t = campos_da_tabela(headers_t, (
        "transportadora", "uf_atendida", "sla", "custo_frete_referencia",
    ))
    necessarias = (
        *(coluna for campo, coluna in campos_p.items() if campo != "referencia_pedido"),
        *campos_c.values(), *campos_t.values()
    )
    if any(coluna is None for coluna in necessarias):
        ausentes = sum(coluna is None for coluna in necessarias)
        return ResultadoMotor(
            (), len(pedidos), 0, 0, 0, 0, 0, 0, False, False, True,
            f"colunas_necessarias_ausentes_{ausentes}",
        )

    customer_keys = [normalizar_chave(row.get(campos_c["customer_id"])) for row in clientes]
    carrier_keys = [
        construir_chave_transportadora(
            row, campos_t["transportadora"], campos_t["uf_atendida"]
        )
        for row in transportadoras
    ]
    customer_duplicates, _ = contar_duplicidades(customer_keys)
    carrier_duplicates, _ = contar_duplicidades(carrier_keys)
    duplicidades = customer_duplicates > 0 or carrier_duplicates > 0

    customer_lookup = Counter(key for key in customer_keys if key is not None)
    carrier_lookup = Counter(key for key in carrier_keys if key is not None)

    população = []
    sem_data_pedido = data_pedido_invalida = fora_periodo = 0
    for pedido in pedidos:
        raw_data = pedido.get(campos_p["data_pedido"])
        if raw_data is None or not raw_data.strip():
            sem_data_pedido += 1
            continue
        data_pedido = interpretar_data(raw_data)
        if data_pedido is None:
            data_pedido_invalida += 1
            continue
        if DATA_INICIAL_PEDIDOS <= data_pedido <= DATA_FINAL_PEDIDOS:
            população.append((pedido, data_pedido))
        else:
            fora_periodo += 1

    if duplicidades:
        return ResultadoMotor(
            (), len(pedidos), len(população), sem_data_pedido,
            data_pedido_invalida, fora_periodo, 0, 0, True, False, True,
            "chaves_de_referencia_duplicadas",
        )

    clientes_por_chave = {
        key: row for key, row in zip(customer_keys, clientes) if key is not None
    }
    transportadoras_por_chave = {
        key: row for key, row in zip(carrier_keys, transportadoras) if key is not None
    }

    resultado_probabilidades = ler_tabela()
    probabilidade_apta = resultado_probabilidades.apta_para_utilizacao
    avaliacoes = []
    sem_cliente = sem_transportadora = 0

    for pedido, data_pedido in população:
        justificativas = []
        exige_humana = False

        customer_key = normalizar_chave(pedido.get(campos_p["customer_id"]))
        carrier_key = construir_chave_transportadora(
            pedido, campos_p["transportadora"], campos_p["uf_pedido"]
        )
        cliente = clientes_por_chave.get(customer_key) if customer_key else None
        transportadora = transportadoras_por_chave.get(carrier_key) if carrier_key else None

        if cliente is None:
            sem_cliente += 1
            exige_humana = True
            justificativas.append("Relacionamento com cliente ausente ou não encontrado.")
        if transportadora is None:
            sem_transportadora += 1
            exige_humana = True
            justificativas.append("Relacionamento com transportadora ausente ou não encontrado.")

        situacao, atraso, requer_revisao_temporal = avaliar_tempo(
            pedido.get(campos_p["data_entrega"]),
            pedido.get(campos_p["data_prometida"]),
            data_pedido,
        )
        if requer_revisao_temporal:
            exige_humana = True
            justificativas.append("Dados temporais ausentes, inválidos ou inconsistentes.")
        else:
            justificativas.append(
                "Prazo calculado até 30/09/2026 usando dias úteis provisórios; "
                "sábados, domingos e feriados nacionais informados foram excluídos."
            )

        probabilidade = None
        if situacao in ("entregue_com_atraso", "nao_entregue_prazo_vencido"):
            if probabilidade_apta:
                probabilidade, definida = obter_probabilidade(
                    atraso, resultado_probabilidades
                )
                if not definida:
                    exige_humana = True
                    justificativas.append(
                        "A tabela oficial não define probabilidade para o atraso calculado."
                    )
                else:
                    justificativas.append(
                        "Probabilidade consultada diretamente na tabela oficial."
                    )
            else:
                exige_humana = True
                justificativas.append("Tabela oficial de probabilidades indisponível ou inválida.")

        valor = numero_decimal(pedido.get(campos_p["valor_pedido"]))
        if valor is None:
            exige_humana = True
            justificativas.append("Valor do pedido ausente ou inválido.")
        else:
            justificativas.append(
                "Valor informado é montante associado ao pedido; não é classificado como prejuízo."
            )

        historico = {}
        if cliente is None:
            historico = {
                "pedidos_historicos": None,
                "receita_acumulada": None,
                "contatos_atendimento": None,
            }
        else:
            historico = {
                "pedidos_historicos": numero_decimal(
                    cliente.get(campos_c["pedidos_historicos"])
                ),
                "receita_acumulada": numero_decimal(
                    cliente.get(campos_c["receita_acumulada"])
                ),
                "contatos_atendimento": numero_decimal(
                    cliente.get(campos_c["contatos_atendimento"])
                ),
            }
            if any(value is None for value in historico.values()):
                justificativas.append(
                    "Perfil do cliente contém indicador ausente/inválido; receita "
                    "acumulada não altera automaticamente a priorização."
                )
                exige_humana = True
            else:
                justificativas.append(
                    "Histórico do cliente mantido como contexto; receita acumulada "
                    "não é usada como prioridade automática."
                )

        # Não existe indicador de qualidade da resolução no CSV ou regra que
        # permita inferi-la a partir do status; mantenha a redução indeterminada.
        excecao_mal_resolvida = None
        (
            probabilidade_recompra_base,
            probabilidade_recompra_ajustada,
            estado_ajuste_recompra,
        ) = calcular_probabilidades_recompra(
            historico.get("receita_acumulada"),
            parametros_recompra,
            excecao_mal_resolvida,
        )
        if probabilidade_recompra_base is None:
            exige_humana = True
            justificativas.append(
                "Probabilidade-base de recompra indisponível por parâmetro ou "
                "receita acumulada ausente/inválido."
            )
        elif estado_ajuste_recompra == "ajuste_indeterminado":
            exige_humana = True
            justificativas.append(
                "Probabilidade-base de recompra disponível; ajuste por exceção mal "
                "resolvida indeterminado por falta de indicador nos dados."
            )

        info_transportadora = {}
        if transportadora is None:
            info_transportadora = {
                "sla_contratado_dias_uteis": None,
                "custo_medio_frete_referencia": None,
            }
        else:
            info_transportadora = {
                "sla_contratado_dias_uteis": transportadora.get(campos_t["sla"]),
                "custo_medio_frete_referencia": numero_decimal(
                    transportadora.get(campos_t["custo_frete_referencia"])
                ),
            }
            if (not info_transportadora["sla_contratado_dias_uteis"]
                    or info_transportadora["custo_medio_frete_referencia"] is None):
                exige_humana = True
                justificativas.append(
                    "Informação de SLA ou custo médio de frete de referência ausente/inválida."
                )

        # Regra oficial do cenário: `valor` representa o valor pago.
        valor_pago = valor
        frete_referencia = info_transportadora.get(
            "custo_medio_frete_referencia"
        )
        custo_reenvio = custo_reenvio_referencia(
            valor, frete_referencia, parametros_financeiros
        )
        custo_reembolso = custo_reembolso_referencia(
            valor_pago, parametros_financeiros
        )
        exposicao_reembolso = exposicao_esperada_reembolso(
            probabilidade, custo_reembolso, parametros_financeiros
        )
        marca_bruta = pedido.get(campo_marca) if campo_marca else None
        reenvio_aplicavel = reenvio_aplicavel_por_regra(
            marca_bruta, pedido.get(campos_p["tipo_excecao"])
        )
        tratamento_indicado = tratamento_indicado_por_regra(
            marca_bruta, pedido.get(campos_p["tipo_excecao"])
        )
        # Não há regra geral documentada de aplicabilidade para reembolso.
        reembolso_aplicavel = None
        diferenca_custos = comparar_alternativas_se_aplicavel(
            custo_reenvio,
            custo_reembolso,
            reenvio_aplicavel,
            reembolso_aplicavel,
            tratamento_indicado,
        )
        if not parametros_financeiros.apto:
            exige_humana = True
            justificativas.append(
                "Parâmetros ou fórmulas de custo não reconhecidos integralmente; "
                "validação humana necessária."
            )
        if custo_reenvio is None:
            exige_humana = True
            justificativas.append(
                "Estimativa de referência de reenvio indisponível por falta de "
                "valor do pedido, CMV ou frete de referência."
            )
        if custo_reembolso is None:
            exige_humana = True
            justificativas.append(
                "Custo de reembolso indisponível: valor efetivamente pago não "
                "foi identificado; não foi inferido do valor do pedido."
            )
        if probabilidade is not None and custo_reembolso is not None:
            if exposicao_reembolso is None:
                exige_humana = True
                justificativas.append(
                    "Exposição esperada não calculada porque a fórmula não foi "
                    "sustentada integralmente pelas regras documentadas."
                )
            else:
                justificativas.append(
                    "Exposição esperada a reembolso calculada como probabilidade "
                    "oficial do evento vezes custo definido de reembolso."
                )
        elif situacao in ("entregue_com_atraso", "nao_entregue_prazo_vencido"):
            exige_humana = True
            justificativas.append(
                "Exposição esperada indisponível: probabilidade oficial ou valor pago ausente."
            )
        comparacao_documentada = diferenca_custos is not None
        if tratamento_indicado == TRATAMENTO_REPRODUZIR:
            justificativas.append(
                "Regra GoGroup para Gocase + falha_personalizacao: "
                "produzir o item novamente; não comparar com reembolso."
            )
        else:
            exige_humana = True
            justificativas.append(
                "Tratamento não determinado: falta regra documentada de aplicabilidade "
                "para este tipo de exceção; análise humana necessária."
            )

        justificativas.append(
            "Elegibilidade não determinada: falta mapeamento explícito das situações "
            "de status permitido pelo negócio; decisão requer análise humana."
        )
        exige_humana = True

        status_bruto = pedido.get(campos_p["status"], "")
        fila_operacional = classificar_fila(status_bruto)
        idade_pendencia = calcular_idade_pendencia(
            pedido.get(campo_data_abertura) if campo_data_abertura else None
        )

        justificativas.append(
            "Nenhum peso, limite ou desempate foi inventado; avaliação não implica seleção."
        )
        avaliacoes.append(AvaliacaoPedido(
            situacao_temporal=situacao,
            dias_uteis_atraso=atraso,
            probabilidade_cancelamento=probabilidade,
            valor_pedido=valor,
            historico_cliente=historico,
            transportadora=info_transportadora,
            exige_analise_humana=exige_humana,
            justificativas=tuple(justificativas),
            estado_elegibilidade="nao_determinada_mapeamento_negocio_ausente",
            fila_operacional=fila_operacional,
            idade_pendencia_dias=idade_pendencia,
            tratamento_indicado=tratamento_indicado,
            custo_reenvio_referencia=custo_reenvio,
            custo_reembolso_referencia=custo_reembolso,
            exposicao_esperada_reembolso=exposicao_reembolso,
            comparacao_alternativas_documentada=comparacao_documentada,
            reenvio_aplicabilidade_documentada=reenvio_aplicavel,
            diferenca_custos_alternativas=diferenca_custos,
            probabilidade_recompra_base=probabilidade_recompra_base,
            probabilidade_recompra_ajustada=probabilidade_recompra_ajustada,
            estado_ajuste_recompra=estado_ajuste_recompra,
            horizonte_recompra_meses=(
                parametros_recompra.horizonte_meses
                if parametros_recompra.apto else None
            ),
            status_pedido=status_bruto,
            tipo_excecao=pedido.get(campos_p["tipo_excecao"], ""),
            referencia_pedido=(
                pedido.get(campos_p["referencia_pedido"])
                if campos_p["referencia_pedido"] else None
            ),
        ))

    return ResultadoMotor(
        tuple(avaliacoes),
        len(pedidos),
        len(população),
        sem_data_pedido,
        data_pedido_invalida,
        fora_periodo,
        sem_cliente,
        sem_transportadora,
        False,
        probabilidade_apta,
        parametros_operacionais_apto=parametros_operacionais_apto,
        capacidade_tratativas_por_dia=capacidade_dia,
        tempo_medio_tratativa_minutos=tempo_medio_minutos,
        parametros_financeiros_apto=parametros_financeiros.apto,
        assinatura_populacao_pedidos=assinar_populacao_pedidos(
            [pedido for pedido, _ in população]
        ),
    )


def _indicador_ordenavel(valor):
    """Valores ausentes/inválidos ficam separados; nunca viram zero de negócio."""
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        return valor if valor.is_finite() else None
    if isinstance(valor, int) and not isinstance(valor, bool):
        return valor
    return None


def _chave_prioridade_proposta(avaliacao):
    """Ordem proposta: exposição, probabilidade, atraso e idade, todos desc."""
    indicadores = (
        _indicador_ordenavel(avaliacao.exposicao_esperada_reembolso),
        _indicador_ordenavel(avaliacao.probabilidade_cancelamento),
        _indicador_ordenavel(avaliacao.dias_uteis_atraso),
        _indicador_ordenavel(avaliacao.idade_pendencia_dias),
    )
    # A presença é comparada antes do valor. O zero abaixo só preenche o tipo
    # da chave quando ausente e nunca substitui o indicador para fins de ranking.
    chave = []
    for indicador in indicadores:
        chave.extend((indicador is None, -indicador if indicador is not None else 0))
    return tuple(chave)


def priorizar_pedidos(avaliacoes, capacidade_diaria):
    """Aplica a metodologia proposta apenas à fila aberta/em análise.

    Não é política oficial GoGroup. A posição é uma sugestão de ordem de
    tratamento; não autoriza ação. Tratamentos indicados e análise humana
    permanecem nos campos originais de cada avaliação e não são alterados.
    """
    candidatos = [
        avaliacao for avaliacao in avaliacoes
        if avaliacao.fila_operacional == "fila_tratamento"
    ]
    ordenados = sorted(candidatos, key=_chave_prioridade_proposta)
    capacidade_valida = (
        isinstance(capacidade_diaria, int)
        and not isinstance(capacidade_diaria, bool)
        and capacidade_diaria > 0
    )
    selecionados = capacidade_diaria if capacidade_valida else 0
    itens = []
    for posicao, avaliacao in enumerate(ordenados, start=1):
        foi_selecionado = capacidade_valida and posicao <= selecionados
        probabilidade_ausente = (
            _indicador_ordenavel(avaliacao.probabilidade_cancelamento) is None
        )
        motivos = [
            f"{ROTULO_PRIORIZACAO_PROPOSTA}: posição {posicao} na fila de tratamento.",
            "Ordem: exposição esperada a reembolso decrescente; em empate ou "
            "indisponibilidade, probabilidade oficial, dias úteis de atraso e "
            "idade da exceção, nessa ordem.",
        ]
        if avaliacao.exposicao_esperada_reembolso is None:
            motivos.append(
                "Exposição indisponível; critérios seguintes disponíveis foram usados."
            )
        if probabilidade_ausente:
            motivos.append(
                "Probabilidade oficial não aplicável ou indisponível; não foi "
                "substituída por zero."
            )
        if avaliacao.dias_uteis_atraso is None:
            motivos.append("Dias úteis de atraso indisponíveis.")
        if avaliacao.idade_pendencia_dias is None:
            motivos.append("Idade da exceção indisponível.")
        if not capacidade_valida:
            motivos.append(
                "Capacidade diária não validada; nenhuma vaga foi selecionada."
            )
        motivos.append(
            "Tratamento e aprovação humana permanecem independentes da posição."
        )
        itens.append(ItemPriorizado(
            avaliacao=avaliacao,
            posicao=posicao,
            selecionado=foi_selecionado,
            justificativa=" ".join(motivos),
            probabilidade_nao_aplicavel_ou_ausente=probabilidade_ausente,
            exige_analise_humana=(
                avaliacao.exige_analise_humana
                or avaliacao.tratamento_indicado is None
            ),
        ))
    quantidade_selecionada = sum(item.selecionado for item in itens)
    acima = (
        len(candidatos) - quantidade_selecionada if capacidade_valida else None
    )
    return ResultadoPriorizacao(
        itens=tuple(itens),
        quantidade_candidatos=len(candidatos),
        quantidade_selecionada=quantidade_selecionada,
        quantidade_acima_capacidade=acima,
        capacidade_disponivel=capacidade_valida,
    )

def selecionar_por_capacidade(avaliacoes, capacidade_diaria, criterio_selecao=None):
    """Prepara a etapa de capacidade sem criar elegibilidade ou desempate.

    Esta versão não seleciona pedidos enquanto a elegibilidade e, quando
    necessária, a regra oficial de ordenação/desempate não forem fornecidas.
    Retorna lista vazia e um estado agregado descritivo nesses casos.
    """
    if not isinstance(capacidade_diaria, int) or isinstance(capacidade_diaria, bool):
        return [], "capacidade_nao_definida"
    if capacidade_diaria < 0:
        return [], "capacidade_invalida"

    elegiveis = [
        avaliacao for avaliacao in avaliacoes
        if avaliacao.estado_elegibilidade == "elegivel_por_regra_documentada"
        and not avaliacao.exige_analise_humana
    ]
    if not elegiveis:
        return [], "sem_pedidos_com_elegibilidade_documentada"
    if criterio_selecao is None and len(elegiveis) > capacidade_diaria:
        return [], "desempate_oficial_necessario"
    if criterio_selecao is None:
        return [], "criterio_de_selecao_oficial_necessario"
    ordenados = sorted(elegiveis, key=criterio_selecao)
    return ordenados[:capacidade_diaria], "selecionados_conforme_regra_fornecida"


def imprimir_resumo(resultado):
    """Imprime somente contagens agregadas, sem dados individuais."""
    print(
        "Custo unitário médio por contato: "
        f"R$ {CUSTO_UNITARIO_ATENDIMENTO_POR_CONTATO:.2f} "
        "(média ponderada de WhatsApp, e-mail e Reclame Aqui; "
        "não multiplicado pela quantidade de pedidos)"
    )
    print(f"Pedidos na fonte: {resultado.pedidos_fonte}")
    print(f"Pedidos dentro da população: {resultado.pedidos_populacao}")
    print(f"Pedidos sem data_pedido: {resultado.pedidos_sem_data_pedido}")
    print(f"Pedidos com data_pedido inválida: {resultado.pedidos_data_pedido_invalida}")
    print(f"Pedidos fora do período: {resultado.pedidos_fora_periodo}")
    if resultado.falha_validacao:
        print("Motor apto para avaliar: não")
        print("Pedidos avaliados individualmente: 0")
        return

    print(f"Referências com chaves duplicadas: {'sim' if resultado.referencias_duplicadas else 'não'}")
    print(f"Tabela oficial de probabilidades apta: {'sim' if resultado.tabela_probabilidades_apta else 'não'}")
    print(f"Pedidos avaliados em memória: {len(resultado.avaliacoes)}")
    print(f"Pedidos que exigem análise humana: {sum(a.exige_analise_humana for a in resultado.avaliacoes)}")
    print("Regra de recompra (somente contagens; probabilidades e faixas não exibidas):")
    print(
        "  Probabilidade-base disponível: "
        f"{sum(a.probabilidade_recompra_base is not None for a in resultado.avaliacoes)}"
    )
    print(
        "  Ajuste por exceção mal resolvida aplicado: "
        f"{sum(a.estado_ajuste_recompra == 'reducao_aplicada' for a in resultado.avaliacoes)}"
    )
    print(
        "  Ajuste indeterminado por falta de indicador: "
        f"{sum(a.estado_ajuste_recompra == 'ajuste_indeterminado' for a in resultado.avaliacoes)}"
    )
    print(f"Pedidos sem correspondência de cliente: {resultado.pedidos_sem_cliente}")
    print(f"Pedidos sem correspondência de transportadora: {resultado.pedidos_sem_transportadora}")
    grupos_fila = (
        ("Fila de tratamento (aberta + em_analise)", "fila_tratamento"),
        ("Fila de acompanhamento (aguardando_transportadora)", "acompanhamento_transportadora"),
        ("Fila de acompanhamento (aguardando_cliente)", "acompanhamento_cliente"),
        ("Status não mapeados", "status_nao_mapeado"),
    )
    denominador = len(resultado.avaliacoes)
    print("Distribuição das filas operacionais (percentual sobre pedidos da população avaliados):")
    for rotulo, categoria in grupos_fila:
        quantidade = sum(a.fila_operacional == categoria for a in resultado.avaliacoes)
        percentual = quantidade / denominador * 100 if denominador else 0.0
        print(f"  {rotulo}: {quantidade} ({percentual:.2f}%)")

    fila_tratamento = sum(
        a.fila_operacional == "fila_tratamento" for a in resultado.avaliacoes
    )
    fila_acompanhamento_transportadora = sum(
        a.fila_operacional == "acompanhamento_transportadora"
        for a in resultado.avaliacoes
    )
    fila_acompanhamento_cliente = sum(
        a.fila_operacional == "acompanhamento_cliente"
        for a in resultado.avaliacoes
    )
    print("Planejamento de capacidade (somente fila de tratamento):")
    if not resultado.parametros_operacionais_apto:
        print("  Parâmetros operacionais indisponíveis ou inválidos; validação humana necessária.")
        print("  Capacidade e esforço estimado: indisponíveis.")
    else:
        capacidade = resultado.capacidade_tratativas_por_dia
        tempo_minutos = resultado.tempo_medio_tratativa_minutos
        dias_operacionais = (
            (fila_tratamento + capacidade - 1) // capacidade
            if fila_tratamento else 0
        )
        minutos_totais = tempo_minutos * fila_tratamento
        horas_totais = minutos_totais / Decimal(60)
        percentual_primeiro_dia = (
            min(fila_tratamento, capacidade) / capacidade * 100
            if capacidade else 0.0
        )
        print("  Parâmetros operacionais identificados; valores de origem omitidos.")
        print(f"  Dias operacionais estimados para a fila atual: {dias_operacionais}")
        print(f"  Uso estimado da capacidade no primeiro dia: {percentual_primeiro_dia:.2f}%")
        print(f"  Esforço total estimado da fila de tratamento: {horas_totais:.2f} horas")
    print(
        "  Filas de acompanhamento não foram incluídas no cálculo de capacidade "
        f"({fila_acompanhamento_transportadora} transportadora; "
        f"{fila_acompanhamento_cliente} cliente)."
    )

    print("Avaliação financeira agregada das alternativas (valores de referência):")
    print(
        "  Fórmulas e parâmetro de CMV reconhecidos: "
        f"{'sim' if resultado.parametros_financeiros_apto else 'não'}"
    )
    custos_reenvio = [
        a.custo_reenvio_referencia for a in resultado.avaliacoes
        if a.custo_reenvio_referencia is not None
    ]
    custos_reembolso = [
        a.custo_reembolso_referencia for a in resultado.avaliacoes
        if a.custo_reembolso_referencia is not None
    ]
    exposicoes = [
        a.exposicao_esperada_reembolso for a in resultado.avaliacoes
        if a.exposicao_esperada_reembolso is not None
    ]
    probabilidades = [
        a.probabilidade_cancelamento for a in resultado.avaliacoes
        if a.probabilidade_cancelamento is not None
    ]
    comparacoes = sum(
        a.comparacao_alternativas_documentada for a in resultado.avaliacoes
    )
    tratamentos_indicados = sum(
        a.tratamento_indicado == TRATAMENTO_REPRODUZIR
        for a in resultado.avaliacoes
    )
    sem_regra_de_tratamento = sum(
        a.tratamento_indicado is None for a in resultado.avaliacoes
    )
    reenvios_com_aplicabilidade = sum(
        a.reenvio_aplicabilidade_documentada is True
        for a in resultado.avaliacoes
    )
    aplicabilidade_indeterminada = sum(
        a.reenvio_aplicabilidade_documentada is None
        for a in resultado.avaliacoes
    )
    situacoes_com_risco = ("entregue_com_atraso", "nao_entregue_prazo_vencido")
    sem_probabilidade = sum(
        a.situacao_temporal in situacoes_com_risco
        and a.probabilidade_cancelamento is None
        for a in resultado.avaliacoes
    )
    sem_valor_financeiro = sum(
        a.valor_pedido is None for a in resultado.avaliacoes
    )
    print(f"  Referências de custo de reenvio calculáveis: {len(custos_reenvio)}")
    if custos_reenvio:
        print(f"  Média do custo de reenvio de referência: {sum(custos_reenvio) / len(custos_reenvio):.2f}")
    print(f"  Custos de reembolso calculáveis com valor pago identificado: {len(custos_reembolso)}")
    if custos_reembolso:
        print(f"  Média do custo de reembolso de referência: {sum(custos_reembolso) / len(custos_reembolso):.2f}")
    print(f"  Pedidos com probabilidade oficial definida: {len(probabilidades)}")
    print(f"  Casos com atraso sujeito a risco sem probabilidade definida: {sem_probabilidade}")
    print(f"  Pedidos sem valor financeiro disponível: {sem_valor_financeiro}")
    print(f"  Exposições esperadas a reembolso calculáveis: {len(exposicoes)}")
    if exposicoes:
        print(
            "  Média da exposição esperada a reembolso: "
            f"{sum(exposicoes) / len(exposicoes):.2f} "
            "(denominador: custos pagos e probabilidades oficiais válidos)"
        )
    print(f"  Comparações com aplicabilidade documentada: {comparacoes}")
    print(f"  Tratamento indicado: produzir o item novamente: {tratamentos_indicados}")
    print(f"  Pedidos sem regra de tratamento; análise humana necessária: {sem_regra_de_tratamento}")
    print(f"  Condição explícita de reenvio reconhecida: {reenvios_com_aplicabilidade}")
    print(f"  Casos sem mapeamento suficiente de aplicabilidade do reenvio: {aplicabilidade_indeterminada}")
    if comparacoes:
        diferencas = [
            a.diferenca_custos_alternativas for a in resultado.avaliacoes
            if a.diferenca_custos_alternativas is not None
        ]
        print(
            "  Diferença média entre referências (reenvio menos reembolso): "
            f"{sum(diferencas) / len(diferencas):.2f}"
        )
    print(
        "  Custos são estimativas de referência, não prejuízo realizado. "
        "Sem mapeamento de aplicabilidade por exceção, a escolha requer análise humana."
    )

    idades = [
        a.idade_pendencia_dias for a in resultado.avaliacoes
        if a.fila_operacional != "status_nao_mapeado"
        and a.idade_pendencia_dias is not None
    ]
    print("Idade das pendências em dias corridos até 30/09/2026:")
    print(f"  Pendências com data de abertura válida: {len(idades)}")
    if idades:
        print(f"  Média: {sum(idades) / len(idades):.2f} dias (denominador: datas válidas)")
    else:
        print("  Média: indisponível (denominador: 0)")
    priorizacao = priorizar_pedidos(
        resultado.avaliacoes,
        resultado.capacidade_tratativas_por_dia
        if resultado.parametros_operacionais_apto else None,
    )
    print(f"Metodologia: {ROTULO_PRIORIZACAO_PROPOSTA}.")
    print("A seleção representa ordem sugerida para tratamento; exige aprovação humana.")
    print(f"Pedidos selecionados pela proposta: {priorizacao.quantidade_selecionada}")
    if priorizacao.quantidade_acima_capacidade is None:
        print("Pedidos acima da capacidade diária: indisponível (capacidade não validada)")
    else:
        print(
            "Pedidos acima da capacidade diária: "
            f"{priorizacao.quantidade_acima_capacidade}"
        )
    print(
        "Pedidos selecionados que ainda exigem análise humana: "
        f"{sum(item.exige_analise_humana for item in priorizacao.itens if item.selecionado)}"
    )
    print(
        "Pedidos selecionados sem probabilidade oficial aplicável/disponível: "
        f"{sum(item.probabilidade_nao_aplicavel_ou_ausente for item in priorizacao.itens if item.selecionado)}"
    )


def main():
    resultado = avaliar_pedidos()
    imprimir_resumo(resultado)


if __name__ == "__main__":
    main()

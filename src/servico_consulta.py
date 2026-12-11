"""Serviço local de consulta por referência única do pedido (order_id).

O serviço reutiliza uma avaliação recém-calculada pelo motor e associa-a por
referência, nunca por posição. Referências e avaliações individuais não são
impressas, registradas ou incluídas na resposta estruturada.
"""

from dataclasses import dataclass, field
from typing import Optional

try:
    from . import motor_priorizacao as motor
except ImportError:
    import motor_priorizacao as motor


@dataclass(frozen=True, repr=False)
class ResultadoConsultaPedido:
    """Resposta estruturada; conteúdos do pedido não aparecem no repr."""

    estado: str
    status_pedido: Optional[str] = field(default=None, repr=False)
    tipo_excecao: Optional[str] = field(default=None, repr=False)
    avaliacao_motor: Optional[dict] = field(default=None, repr=False)
    informacoes_operacionais: dict = field(default_factory=dict, repr=False)
    historico_cliente: dict = field(default_factory=dict, repr=False)
    justificativas: tuple = field(default_factory=tuple, repr=False)
    regras_nao_mapeadas: tuple = field(default_factory=tuple, repr=False)
    informacoes_indisponiveis: tuple = field(default_factory=tuple, repr=False)

    def __repr__(self):
        return (
            f"ResultadoConsultaPedido(estado={self.estado!r}, "
            f"encontrado={self.estado == 'encontrado'})"
        )


def _coluna(cabecalhos, nome_normalizado):
    for cabecalho in cabecalhos:
        if motor.normalizar_rotulo_parametro(cabecalho) == nome_normalizado:
            return cabecalho
    return None


def _linhas_populacao(linhas, coluna_data_pedido):
    resultado = []
    for linha in linhas:
        bruto = linha.get(coluna_data_pedido) if coluna_data_pedido else None
        if not bruto or not bruto.strip():
            continue
        data = motor.interpretar_data(bruto)
        if data is not None and motor.DATA_INICIAL_PEDIDOS <= data <= motor.DATA_FINAL_PEDIDOS:
            resultado.append(linha)
    return resultado


def _separar_avisos(avaliacao):
    justificativas = tuple(getattr(avaliacao, "justificativas", ()) or ())
    chaves_regra = (
        "não determinada", "não determinado", "não mapeada", "não documentada",
        "indeterminado", "sem regra", "falta regra", "falta mapeamento",
    )
    chaves_indisponivel = (
        "ausente", "inválido", "indisponível", "não encontrado",
        "não define", "não reconhecido",
    )
    regras = [
        texto for texto in justificativas
        if any(chave in texto.casefold() for chave in chaves_regra)
    ]
    indisponiveis = [
        texto for texto in justificativas
        if any(chave in texto.casefold() for chave in chaves_indisponivel)
    ]
    if getattr(avaliacao, "fila_operacional", None) == "status_nao_mapeado":
        regras.append("Status operacional sem mapeamento documentado.")
    if getattr(avaliacao, "estado_ajuste_recompra", None) == "ajuste_indeterminado":
        regras.append("Ajuste por exceção mal resolvida não pôde ser determinado.")
    return tuple(dict.fromkeys(regras)), tuple(dict.fromkeys(indisponiveis))


def _avaliacao_publica(avaliacao):
    """Copia os campos da avaliação, removendo a referência interna do pedido."""
    campos = getattr(motor.AvaliacaoPedido, "__dataclass_fields__", {})
    nomes = campos.keys() if campos else vars(avaliacao).keys()
    return {
        nome: getattr(avaliacao, nome)
        for nome in nomes
        if nome != "referencia_pedido" and hasattr(avaliacao, nome)
    }


def _resposta_encontrada(pedido, avaliacao):
    regras, indisponiveis = _separar_avisos(avaliacao)
    avaliacao_publica = _avaliacao_publica(avaliacao)
    tratamento = avaliacao_publica.get("tratamento_indicado")
    info_operacional = {
        chave: avaliacao_publica.get(chave)
        for chave in (
            "situacao_temporal", "dias_uteis_atraso", "fila_operacional",
            "idade_pendencia_dias", "tratamento_indicado", "transportadora",
        )
    }
    coluna_transportadora = _coluna(pedido.keys(), "transportadora")
    nome_transportadora = (
        pedido.get(coluna_transportadora) if coluna_transportadora else None
    )
    if (nome_transportadora is not None
            and (not isinstance(nome_transportadora, str) or nome_transportadora.strip())):
        info_operacional["transportadora_nome"] = nome_transportadora
    if tratamento == motor.TRATAMENTO_REPRODUZIR:
        for campo, nome_coluna in (
            ("maquina", "maquina"),
            ("brinde_no_pedido", "brindenopedido"),
        ):
            coluna = _coluna(pedido.keys(), nome_coluna)
            valor = pedido.get(coluna) if coluna else None
            if valor is not None and (not isinstance(valor, str) or valor.strip()):
                info_operacional[campo] = valor

        # A disponibilidade deriva apenas do campo explícito da campanha;
        # brinde_no_pedido não é usado para inferir participação promocional.
        coluna_campanha = _coluna(pedido.keys(), "campanhapromocional")
        valor_campanha = pedido.get(coluna_campanha) if coluna_campanha else None
        info_operacional["campanha_promocional_disponivel"] = bool(
            valor_campanha is not None
            and (not isinstance(valor_campanha, str) or valor_campanha.strip())
        )
    return ResultadoConsultaPedido(
        estado="encontrado",
        status_pedido=pedido.get("status"),
        tipo_excecao=pedido.get("tipo_excecao"),
        avaliacao_motor=avaliacao_publica,
        informacoes_operacionais=info_operacional,
        historico_cliente=dict(avaliacao_publica.get("historico_cliente") or {}),
        justificativas=tuple(avaliacao_publica.get("justificativas") or ()),
        regras_nao_mapeadas=regras,
        informacoes_indisponiveis=indisponiveis,
    )


def consultar_pedido(referencia):
    """Consulta por order_id; rejeita referências ausentes, ambíguas ou sem avaliação."""
    if not isinstance(referencia, str) or not referencia.strip():
        return ResultadoConsultaPedido(estado="referencia_invalida")
    referencia = referencia.strip()

    try:
        # Nunca aceita ResultadoMotor fornecido por chamadores: cada consulta
        # usa uma avaliação nova, vinculada ao conteúdo local atual.
        resultado = motor.avaliar_pedidos()
        if getattr(resultado, "falha_validacao", False):
            return ResultadoConsultaPedido(estado="motor_indisponivel")
        cabecalhos, pedidos = motor.ler_csv(motor.ARQUIVOS["pedidos"])
    except (OSError, ValueError, KeyError):
        return ResultadoConsultaPedido(estado="dados_locais_indisponiveis")

    coluna_referencia = _coluna(cabecalhos, "orderid")
    coluna_data = _coluna(cabecalhos, "datapedido")
    if coluna_referencia is None or coluna_data is None:
        return ResultadoConsultaPedido(estado="campos_de_consulta_indisponiveis")

    linhas_referencia = [
        linha for linha in pedidos
        if (linha.get(coluna_referencia) or "").strip() == referencia
    ]
    if not linhas_referencia:
        return ResultadoConsultaPedido(estado="nao_encontrado")
    if len(linhas_referencia) != 1:
        return ResultadoConsultaPedido(estado="referencia_duplicada")
    pedido = linhas_referencia[0]

    bruto_data = pedido.get(coluna_data)
    data_pedido = motor.interpretar_data(bruto_data) if bruto_data else None
    if (data_pedido is None or not
            motor.DATA_INICIAL_PEDIDOS <= data_pedido <= motor.DATA_FINAL_PEDIDOS):
        return ResultadoConsultaPedido(estado="fora_da_populacao")

    populacao = _linhas_populacao(pedidos, coluna_data)
    assinatura_atual = motor.assinar_populacao_pedidos(populacao)
    if (
        not getattr(resultado, "assinatura_populacao_pedidos", "")
        or assinatura_atual != resultado.assinatura_populacao_pedidos
        or len(populacao) != len(getattr(resultado, "avaliacoes", ()))
    ):
        return ResultadoConsultaPedido(estado="avaliacao_antiga_ou_inconsistente")

    avaliacoes = tuple(getattr(resultado, "avaliacoes", ()))
    referencias_avaliacoes = [
        getattr(avaliacao, "referencia_pedido", None)
        for avaliacao in avaliacoes
    ]
    if any(not isinstance(valor, str) or not valor.strip() for valor in referencias_avaliacoes):
        return ResultadoConsultaPedido(estado="avaliacao_sem_referencia")

    correspondencias = [
        avaliacao for avaliacao in avaliacoes
        if avaliacao.referencia_pedido.strip() == referencia
    ]
    if not correspondencias:
        return ResultadoConsultaPedido(estado="avaliacao_sem_correspondencia")
    if len(correspondencias) != 1:
        return ResultadoConsultaPedido(estado="referencia_duplicada")
    return _resposta_encontrada(pedido, correspondencias[0])

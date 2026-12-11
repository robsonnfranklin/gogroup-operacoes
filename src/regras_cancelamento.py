"""Leitor local da tabela oficial de probabilidade de cancelamento.

A leitura de data/raw/parametros.md só ocorre quando este arquivo é executado
diretamente ou quando sua função pública de leitura é chamada. Nenhuma faixa
ou probabilidade é impressa no terminal. Não há gravação nem transmissão.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional


ARQUIVO_PARAMETROS = (
    Path(__file__).resolve().parent.parent / "data" / "raw" / "parametros.md"
)
CABECALHOS_ESPERADOS = (
    "dias úteis de atraso",
    "probabilidade de cancelamento",
)


@dataclass(frozen=True)
class FaixaProbabilidade:
    """Intervalo de dias e probabilidade Decimal correspondente.

    inicio e fim são inclusivos; fim=None representa ausência de limite superior.
    """

    inicio: int
    fim: Optional[int]
    probabilidade: Decimal


@dataclass
class ResultadoTabela:
    """Resultado agregado da leitura e validação da tabela."""

    tabela_encontrada: bool
    faixas: tuple
    linhas_nao_reconhecidas: int
    sobreposicoes: bool
    lacunas: bool
    apta_para_utilizacao: bool
    quantidade_colunas_incorreta: int = 0
    faixa_nao_reconhecida: int = 0
    probabilidade_nao_reconhecida: int = 0
    ambos_campos_nao_reconhecidos: int = 0
    erro_leitura: str = ""

    def probabilidade_para(self, dias_uteis_atraso):
        """Retorna (probabilidade, definida); nunca interpola ou extrapola."""
        if not isinstance(dias_uteis_atraso, int) or isinstance(dias_uteis_atraso, bool):
            return None, False
        for faixa in self.faixas:
            if faixa.inicio <= dias_uteis_atraso and (
                faixa.fim is None or dias_uteis_atraso <= faixa.fim
            ):
                return faixa.probabilidade, True
        return None, False


def dividir_celulas(linha):
    """Divide uma linha Markdown em células, sem interpretar valores internos."""
    texto = linha.strip()
    if texto.startswith("|"):
        texto = texto[1:]
    if texto.endswith("|"):
        texto = texto[:-1]
    return [celula.strip() for celula in texto.split("|")]


def e_separador_markdown(linha):
    celulas = dividir_celulas(linha)
    return bool(celulas) and all(
        re.fullmatch(r":?-{3,}:?", celula.replace(" ", "")) for celula in celulas
    )


def interpretar_intervalo(texto):
    """Aceita dias únicos, intervalos fechados ou a expressão Mais de N."""
    valor = texto.strip()
    aberto = re.fullmatch(r"mais\s+de\s+(\d+)", valor, flags=re.IGNORECASE)
    if aberto:
        return int(aberto.group(1)) + 1, None

    individual = re.fullmatch(r"(\d+)", valor)
    if individual:
        numero = int(individual.group(1))
        return numero, numero

    intervalo = re.fullmatch(
        r"(\d+)\s*(?:-|–|—|a|até)\s*(\d+)",
        valor,
        flags=re.IGNORECASE,
    )
    if not intervalo:
        return None

    inicio, fim = map(int, intervalo.groups())
    if inicio > fim:
        return None
    return inicio, fim


def interpretar_probabilidade(texto):
    """Converte probabilidade decimal ou percentual explícito para Decimal.

    Percentuais com '%' são convertidos à escala [0, 1]. Valores sem '%' só
    são aceitos entre 0 e 1. Vírgula ou ponto podem ser separador decimal;
    separadores de milhar e símbolos/formatos não reconhecidos são rejeitados.
    """
    valor = texto.strip()
    percentual = valor.endswith("%")
    if percentual:
        valor = valor[:-1].strip()

    if not re.fullmatch(r"\d+(?:[.,]\d+)?", valor):
        return None

    normalizado = valor.replace(",", ".")
    try:
        numero = Decimal(normalizado)
    except InvalidOperation:
        return None

    if not numero.is_finite() or numero < 0:
        return None
    if percentual:
        if numero > 100:
            return None
        return numero / Decimal(100)
    if numero > 1:
        return None
    return numero


def localizar_tabela(linhas):
    """Localiza linha de cabeçalho com os dois nomes especificados."""
    esperados = tuple(c.casefold() for c in CABECALHOS_ESPERADOS)
    for indice, linha in enumerate(linhas):
        if "|" not in linha:
            continue
        celulas = tuple(c.casefold() for c in dividir_celulas(linha))
        if celulas == esperados:
            return indice
    return None


def validar_faixas(faixas):
    """Detecta sobreposições/duplicidades e lacunas entre faixas inteiras.

    Uma faixa aberta cobre todos os inteiros a partir de seu início. Portanto,
    qualquer faixa posterior, na ordem crescente, sobrepõe-se a ela.
    """
    ordenadas = sorted(
        faixas,
        key=lambda faixa: (faixa.inicio, faixa.fim is None, faixa.fim or 0),
    )
    sobreposicoes = False
    lacunas = False
    maior_fim = None
    limite_aberto_encontrado = False

    for faixa in ordenadas:
        if limite_aberto_encontrado:
            sobreposicoes = True
        elif maior_fim is not None:
            if faixa.inicio <= maior_fim:
                sobreposicoes = True
            elif faixa.inicio > maior_fim + 1:
                lacunas = True
        if faixa.fim is None:
            limite_aberto_encontrado = True
        elif not limite_aberto_encontrado:
            maior_fim = faixa.fim if maior_fim is None else max(maior_fim, faixa.fim)

    return sobreposicoes, lacunas


def ler_tabela(caminho=ARQUIVO_PARAMETROS):
    """Lê e valida a tabela local sem imprimir seu conteúdo."""
    try:
        conteudo = caminho.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as erro:
        return ResultadoTabela(
            tabela_encontrada=False,
            faixas=(),
            linhas_nao_reconhecidas=0,
            sobreposicoes=False,
            lacunas=False,
            apta_para_utilizacao=False,
            erro_leitura=type(erro).__name__,
        )

    linhas = conteudo.splitlines()
    indice_cabecalho = localizar_tabela(linhas)
    if indice_cabecalho is None:
        return ResultadoTabela(False, (), 0, False, False, False)

    cursor = indice_cabecalho + 1
    if cursor < len(linhas) and e_separador_markdown(linhas[cursor]):
        cursor += 1

    faixas = []
    nao_reconhecidas = 0
    colunas_incorretas = 0
    faixas_nao_reconhecidas = 0
    probabilidades_nao_reconhecidas = 0
    ambos_nao_reconhecidos = 0
    encontrou_linha_de_dados = False

    while cursor < len(linhas):
        linha = linhas[cursor]
        cursor += 1
        if not linha.strip():
            break
        if "|" not in linha:
            break

        celulas = dividir_celulas(linha)
        encontrou_linha_de_dados = True
        if len(celulas) != 2:
            nao_reconhecidas += 1
            colunas_incorretas += 1
            continue

        intervalo = interpretar_intervalo(celulas[0])
        probabilidade = interpretar_probabilidade(celulas[1])
        if intervalo is None and probabilidade is None:
            nao_reconhecidas += 1
            ambos_nao_reconhecidos += 1
            continue
        if intervalo is None:
            nao_reconhecidas += 1
            faixas_nao_reconhecidas += 1
            continue
        if probabilidade is None:
            nao_reconhecidas += 1
            probabilidades_nao_reconhecidas += 1
            continue

        inicio, fim = intervalo
        faixas.append(FaixaProbabilidade(inicio, fim, probabilidade))

    sobreposicoes, lacunas = validar_faixas(faixas)
    apta = (
        encontrou_linha_de_dados
        and bool(faixas)
        and nao_reconhecidas == 0
        and not sobreposicoes
        and not lacunas
    )
    return ResultadoTabela(
        tabela_encontrada=True,
        faixas=tuple(sorted(
            faixas,
            key=lambda faixa: (faixa.inicio, faixa.fim is None, faixa.fim or 0),
        )),
        linhas_nao_reconhecidas=nao_reconhecidas,
        sobreposicoes=sobreposicoes,
        lacunas=lacunas,
        apta_para_utilizacao=apta,
        quantidade_colunas_incorreta=colunas_incorretas,
        faixa_nao_reconhecida=faixas_nao_reconhecidas,
        probabilidade_nao_reconhecida=probabilidades_nao_reconhecidas,
        ambos_campos_nao_reconhecidos=ambos_nao_reconhecidos,
    )


def obter_probabilidade(dias_uteis_atraso, resultado=None):
    """Retorna a probabilidade oficial ou (None, False) se não definida.

    Se resultado não for fornecido, lê parametros.md localmente. Não cria
    valores para dias sem faixa aplicável.
    """
    if resultado is None:
        resultado = ler_tabela()
    if not resultado.tabela_encontrada or not resultado.apta_para_utilizacao:
        return None, False
    return resultado.probabilidade_para(dias_uteis_atraso)


def exibir_resumo(resultado):
    """Imprime somente os indicadores agregados autorizados."""
    print(f"Tabela encontrada: {'sim' if resultado.tabela_encontrada else 'não'}")
    print(f"Quantidade de faixas reconhecidas: {len(resultado.faixas)}")
    print(f"Linhas com quantidade incorreta de colunas: {resultado.quantidade_colunas_incorreta}")
    print(f"Linhas com formato da faixa de dias úteis não reconhecido: {resultado.faixa_nao_reconhecida}")
    print(f"Linhas com formato da probabilidade não reconhecido: {resultado.probabilidade_nao_reconhecida}")
    print(f"Linhas com ambos os campos não reconhecidos: {resultado.ambos_campos_nao_reconhecidos}")
    print(f"Existência de sobreposições ou duplicidades: {'sim' if resultado.sobreposicoes else 'não'}")
    print(f"Existência de lacunas entre intervalos: {'sim' if resultado.lacunas else 'não'}")
    print(f"Tabela apta para utilização: {'sim' if resultado.apta_para_utilizacao else 'não'}")


def main():
    resultado = ler_tabela()
    exibir_resumo(resultado)


if __name__ == "__main__":
    main()

"""Análise exploratória agregada de pedidos com exceção.

O CSV é lido localmente apenas ao executar este arquivo diretamente. A saída
contém somente métricas agregadas; nenhum identificador ou registro é exibido.
Não há transmissão externa nem gravação de resultados.
"""

import csv
import re
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


ARQUIVO_DADOS = Path(__file__).resolve().parent.parent / "data" / "raw" / "pedidos_excecao.csv"
CODIFICACOES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")

# Campos opcionais usados nas agregações operacionais.
CAMPOS_OPERACIONAIS = {
    "transportadora": ("transportadora", "nome_transportadora"),
    "UF": ("uf",),
    "marca": ("marca",),
    "máquina": ("maquina", "máquina"),
    "turno": ("turno",),
    "CD": ("cd", "centro_distribuicao", "centro de distribuição"),
}
FORMATOS_DATA = (
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y",
    "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S",
)


def normalizar_nome(nome):
    """Normaliza cabeçalhos sem depender de bibliotecas externas."""
    return re.sub(r"\s+", "_", nome.strip().lower())


def localizar_coluna(cabecalhos, candidatos):
    """Encontra um campo por nome normalizado; retorna None se ausente."""
    mapa = {normalizar_nome(nome): nome for nome in cabecalhos}
    for candidato in candidatos:
        nome_original = mapa.get(normalizar_nome(candidato))
        if nome_original is not None:
            return nome_original
    return None


def texto(valor):
    """Converte vazio/ausente em rótulo agregado."""
    if valor is None or not valor.strip():
        return "(ausente)"
    return valor.strip()


def decimal_monetario(valor):
    """Converte formatos monetários brasileiro/internacional em Decimal.

    Aceita, por exemplo, ``R$ 1.234,56``, ``1,234.56``, ``-123,45`` e
    ``(123.45)``. Um separador único seguido por três dígitos é interpretado
    como milhar; nos demais casos, como separador decimal. Formatos ambíguos
    seguem essa convenção explicitamente. Caracteres fora dos formatos
    aceitos invalidam o valor em vez de serem descartados.
    """
    if valor is None:
        return None

    bruto = valor.strip()
    if not bruto:
        return None

    # O símbolo de moeda pode aparecer somente como prefixo; espaços podem
    # separar o símbolo do número ou agrupar os dígitos.
    if bruto.startswith("R$"):
        bruto = bruto[2:].strip()
    elif "R$" in bruto:
        return None
    bruto = bruto.replace(" ", "")

    negativo_parenteses = bruto.startswith("(") and bruto.endswith(")")
    if "(" in bruto or ")" in bruto:
        if not negativo_parenteses:
            return None
        bruto = bruto[1:-1]
        if bruto.startswith(("+", "-")):
            return None

    sinal = ""
    if bruto.startswith(("+", "-")):
        sinal, bruto = bruto[0], bruto[1:]
    if not bruto or not re.fullmatch(r"\d+(?:[.,]\d+)*", bruto):
        return None

    tem_ponto = "." in bruto
    tem_virgula = "," in bruto
    if tem_ponto and tem_virgula:
        separador_decimal = "." if bruto.rfind(".") > bruto.rfind(",") else ","
        separador_milhar = "," if separador_decimal == "." else "."
        inteiro, fracao = bruto.rsplit(separador_decimal, 1)
        grupos = inteiro.split(separador_milhar)
        if (not fracao.isdigit() or not 1 <= len(fracao) <= 2
                or not grupos[0].isdigit() or not 1 <= len(grupos[0]) <= 3
                or any(len(grupo) != 3 or not grupo.isdigit() for grupo in grupos[1:])):
            return None
        normalizado = "".join(grupos) + "." + fracao
    elif tem_ponto or tem_virgula:
        separador = "." if tem_ponto else ","
        partes = bruto.split(separador)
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
        normalizado = bruto

    try:
        numero = Decimal(sinal + normalizado)
        if negativo_parenteses:
            numero = -abs(numero)
        return numero if numero.is_finite() else None
    except InvalidOperation:
        return None


def data_iso(valor):
    """Interpreta formatos conhecidos; None indica data inválida."""
    if valor is None or not valor.strip():
        return None
    valor = valor.strip()
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for formato in FORMATOS_DATA:
        try:
            return datetime.strptime(valor, formato).date()
        except ValueError:
            continue
    return None


def ler_registros(caminho):
    """Lê o CSV localmente, tentando codificações comuns."""
    ultimo_erro = None
    for codificacao in CODIFICACOES:
        try:
            with caminho.open("r", encoding=codificacao, newline="") as arquivo:
                leitor = csv.DictReader(arquivo, strict=True)
                if leitor.fieldnames is None:
                    return [], None
                return list(leitor), None
        except UnicodeDecodeError:
            ultimo_erro = f"codificação incompatível ({codificacao})"
        except (csv.Error, OSError) as erro:
            return None, f"falha de leitura/formato ({type(erro).__name__})"
    return None, ultimo_erro or "não foi possível decodificar o arquivo"


def percentual(parte, total):
    return (parte / total * 100) if total else 0.0


def imprimir_distribuicao(titulo, contagens, total):
    print(titulo)
    if not contagens:
        print("  (sem dados)")
        return
    for categoria, quantidade in sorted(contagens.items(), key=lambda item: (-item[1], item[0])):
        print(f"  {categoria}: {quantidade} ({percentual(quantidade, total):.2f}%)")


def auditar(caminho=ARQUIVO_DADOS):
    """Imprime visões agregadas dos pedidos com exceção."""
    registros, erro = ler_registros(caminho)
    if erro:
        print(f"Não foi possível ler pedidos_excecao.csv: {erro}.")
        return
    if registros is None:
        return

    cabecalhos = list(registros[0].keys()) if registros else []
    col_tipo = localizar_coluna(cabecalhos, ("tipo_excecao",))
    col_status = localizar_coluna(cabecalhos, ("status",))
    col_valor = localizar_coluna(cabecalhos, ("valor_pedido", "valor", "valor_total"))
    col_entrega = localizar_coluna(cabecalhos, ("data_entrega",))
    col_prometida = localizar_coluna(cabecalhos, ("data_prometida",))
    col_operacionais = {
        nome: localizar_coluna(cabecalhos, candidatos)
        for nome, candidatos in CAMPOS_OPERACIONAIS.items()
    }

    total = len(registros)
    tipos = Counter(texto(registro.get(col_tipo)) if col_tipo else "(coluna ausente)" for registro in registros)
    status = Counter(texto(registro.get(col_status)) if col_status else "(coluna ausente)" for registro in registros)

    print("VISÃO GERAL")
    print(f"Quantidade total de pedidos: {total}")
    imprimir_distribuicao("Por tipo_excecao:", tipos, total)
    imprimir_distribuicao("Por status:", status, total)

    print("\nTIPO DE EXCEÇÃO POR STATUS (contagens)")
    cruzamento = defaultdict(Counter)
    for registro in registros:
        tipo = texto(registro.get(col_tipo)) if col_tipo else "(coluna ausente)"
        situacao = texto(registro.get(col_status)) if col_status else "(coluna ausente)"
        cruzamento[tipo][situacao] += 1
    if cruzamento:
        categorias_status = sorted({s for contagem in cruzamento.values() for s in contagem})
        print("  tipo_excecao | " + " | ".join(categorias_status))
        for tipo in sorted(cruzamento):
            print("  " + tipo + " | " + " | ".join(str(cruzamento[tipo][s]) for s in categorias_status))
    else:
        print("  (sem dados)")

    print("\nANÁLISE FINANCEIRA")
    print("Valores são montantes financeiros associados aos pedidos com exceção; não são classificados como prejuízo ou valor recuperável.")
    valores_por_tipo = defaultdict(list)
    invalidos_valor = 0
    for registro in registros:
        tipo = texto(registro.get(col_tipo)) if col_tipo else "(coluna ausente)"
        valor = decimal_monetario(registro.get(col_valor)) if col_valor else None
        if valor is None:
            invalidos_valor += 1
        else:
            valores_por_tipo[tipo].append(valor)
    if col_valor is None:
        print("Coluna de valor não identificada; métricas financeiras indisponíveis.")
    else:
        print("  tipo_excecao | quantidade de pedidos | quantidade com valor válido | soma associada (R$) | média (R$)")
        for tipo in sorted(tipos):
            valores = valores_por_tipo.get(tipo, [])
            soma = sum(valores, Decimal("0"))
            media = soma / len(valores) if valores else Decimal("0")
            print(f"  {tipo} | {tipos[tipo]} | {len(valores)} | {soma:.2f} | {media:.2f}")
        soma_total = sum((v for lista in valores_por_tipo.values() for v in lista), Decimal("0"))
        print(f"  Soma total associada aos pedidos com exceção (valores válidos): R$ {soma_total:.2f}")
        print(f"  Registros com valor ausente/inválido: {invalidos_valor}")

    print("\nANÁLISE DE PRAZOS")
    no_prazo = atrasados = sem_entrega = sem_prometida = datas_invalidas = 0
    atrasos = []
    for registro in registros:
        valor_entrega = registro.get(col_entrega) if col_entrega else None
        valor_prometida = registro.get(col_prometida) if col_prometida else None
        falta_entrega = valor_entrega is None or not valor_entrega.strip()
        falta_prometida = valor_prometida is None or not valor_prometida.strip()
        if falta_entrega:
            sem_entrega += 1
        if falta_prometida:
            sem_prometida += 1
        if falta_entrega or falta_prometida:
            continue
        entrega = data_iso(valor_entrega)
        prometida = data_iso(valor_prometida)
        if entrega is None or prometida is None:
            datas_invalidas += 1
            continue
        diferenca = (entrega - prometida).days
        if diferenca > 0:
            atrasados += 1
            atrasos.append(diferenca)
        else:
            no_prazo += 1
    print(f"Entregues no prazo ou antes: {no_prazo}")
    print(f"Entregues com atraso: {atrasados}")
    print(f"Dias de atraso acumulados: {sum(atrasos)}")
    media_atraso = sum(atrasos) / len(atrasos) if atrasos else 0.0
    print(f"Média de dias de atraso entre entregas atrasadas: {media_atraso:.2f}")
    print(f"Sem data de entrega (não classificadas como atraso): {sem_entrega}")
    print(f"Sem data prometida: {sem_prometida}")
    print(f"Com datas inválidas: {datas_invalidas}")
    if col_entrega is None or col_prometida is None:
        print("Aviso: uma ou mais colunas de data não foram identificadas.")

    print("\nANÁLISE OPERACIONAL (contagens e percentuais agregados)")
    for dimensao, coluna in col_operacionais.items():
        if coluna is None:
            print(f"{dimensao}: coluna não identificada.")
            continue
        contagem = Counter(texto(registro.get(coluna)) for registro in registros)
        imprimir_distribuicao(f"{dimensao} (maiores contagens primeiro):", contagem, total)


if __name__ == "__main__":
    auditar()


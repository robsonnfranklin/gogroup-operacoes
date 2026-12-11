"""Valida relacionamentos entre pedidos, clientes e transportadoras.

Todas as leituras são locais e só ocorrem quando este arquivo é executado
diretamente. A saída contém exclusivamente contagens e percentuais agregados.
Não altera os CSVs, não salva resultados e não transmite dados.
"""

import csv
from collections import Counter
from pathlib import Path


DIRETORIO_DADOS = Path(__file__).resolve().parent.parent / "data" / "raw"
ARQUIVOS = {
    "pedidos": DIRETORIO_DADOS / "pedidos_excecao.csv",
    "clientes": DIRETORIO_DADOS / "clientes.csv",
    "transportadoras": DIRETORIO_DADOS / "transportadoras.csv",
}
CODIFICACOES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def normalizar_coluna(nome):
    """Padroniza cabeçalhos ignorando espaços externos e caixa."""
    return nome.strip().casefold() if nome else ""


def normalizar_chave(valor):
    """Padroniza chave textual para comparação sem expor seu conteúdo."""
    if valor is None:
        return None
    valor = " ".join(valor.split()).casefold()
    return valor or None


def ler_csv(caminho):
    """Lê um CSV local e retorna cabeçalhos/linhas ou mensagem técnica segura."""
    ultimo_erro = None
    for codificacao in CODIFICACOES:
        try:
            with caminho.open("r", encoding=codificacao, newline="") as arquivo:
                leitor = csv.DictReader(arquivo, strict=True)
                if leitor.fieldnames is None:
                    return [], [], None
                cabecalhos = leitor.fieldnames
                linhas = list(leitor)
                return cabecalhos, linhas, None
        except UnicodeDecodeError:
            ultimo_erro = "erro de codificação"
        except (csv.Error, OSError) as erro:
            return None, None, f"erro de formato ou leitura ({type(erro).__name__})"
    return None, None, ultimo_erro or "não foi possível decodificar o arquivo"


def localizar_coluna(cabecalhos, nome):
    """Localiza coluna ignorando caixa e espaços externos."""
    mapa = {normalizar_coluna(cabecalho): cabecalho for cabecalho in cabecalhos}
    return mapa.get(normalizar_coluna(nome))


def extrair_chave(linha, coluna):
    """Obtém chave normalizada; None representa chave ausente."""
    return normalizar_chave(linha.get(coluna)) if coluna else None


def contagem_duplicidades(chaves):
    """Retorna quantidade de chaves distintas duplicadas e linhas excedentes."""
    contagens = Counter(chave for chave in chaves if chave is not None)
    chaves_duplicadas = sum(1 for quantidade in contagens.values() if quantidade > 1)
    linhas_excedentes = sum(quantidade - 1 for quantidade in contagens.values() if quantidade > 1)
    return chaves_duplicadas, linhas_excedentes


def pct(qtd, total):
    return (qtd / total * 100) if total else 0.0


def imprimir_taxa(rotulo, quantidade, total):
    print(f"{rotulo}: {quantidade} ({pct(quantidade, total):.2f}%)")


def validar():
    """Executa validações sem exibir valores das chaves ou registros."""
    dados = {}
    for nome, caminho in ARQUIVOS.items():
        cabecalhos, linhas, erro = ler_csv(caminho)
        if erro:
            print(f"Validação não realizada: falha ao ler arquivo de {nome} ({erro}).")
            return
        dados[nome] = (cabecalhos, linhas)

    h_pedidos, pedidos = dados["pedidos"]
    h_clientes, clientes = dados["clientes"]
    h_transp, transportadoras = dados["transportadoras"]

    col_customer_pedido = localizar_coluna(h_pedidos, "customer_id")
    col_customer_cliente = localizar_coluna(h_clientes, "customer_id")
    col_transp_pedido = localizar_coluna(h_pedidos, "transportadora")
    col_uf_pedido = localizar_coluna(h_pedidos, "uf")
    col_transp_ref = localizar_coluna(h_transp, "transportadora")
    col_uf_ref = localizar_coluna(h_transp, "uf_atendida")

    colunas_obrigatorias = (
        col_customer_pedido, col_customer_cliente, col_transp_pedido,
        col_uf_pedido, col_transp_ref, col_uf_ref,
    )
    if any(coluna is None for coluna in colunas_obrigatorias):
        print("Validação não realizada: falta uma ou mais colunas necessárias.")
        return

    # Verifica as chaves das tabelas de referência antes de qualquer
    # correspondência. As contagens são feitas sem realizar junções.
    chaves_clientes = [extrair_chave(linha, col_customer_cliente) for linha in clientes]
    chaves_transportadoras = [
        (extrair_chave(linha, col_transp_ref), extrair_chave(linha, col_uf_ref))
        for linha in transportadoras
    ]
    chaves_clientes_duplicadas, linhas_clientes_excedentes = contagem_duplicidades(chaves_clientes)
    contagens_clientes_ref = Counter(chave for chave in chaves_clientes if chave is not None)

    chaves_transp_validas = [
        chave for chave in chaves_transportadoras
        if chave[0] is not None and chave[1] is not None
    ]
    contagens_transp_ref = Counter(chaves_transp_validas)
    chaves_transp_duplicadas = sum(
        1 for quantidade in contagens_transp_ref.values() if quantidade > 1
    )
    linhas_transp_excedentes = sum(
        quantidade - 1 for quantidade in contagens_transp_ref.values() if quantidade > 1
    )

    pedidos_customer = [extrair_chave(linha, col_customer_pedido) for linha in pedidos]
    customer_ausente = sum(chave is None for chave in pedidos_customer)
    customer_correspondencia_unica = 0
    customer_correspondencia_multipla = 0
    customer_sem_correspondencia = 0
    for chave in pedidos_customer:
        if chave is None:
            continue
        quantidade = contagens_clientes_ref.get(chave, 0)
        if quantidade == 0:
            customer_sem_correspondencia += 1
        elif quantidade == 1:
            customer_correspondencia_unica += 1
        else:
            customer_correspondencia_multipla += 1

    pedidos_transportadora = [
        (extrair_chave(linha, col_transp_pedido), extrair_chave(linha, col_uf_pedido))
        for linha in pedidos
    ]
    chave_transp_ausente = sum(
        transportadora is None or uf is None
        for transportadora, uf in pedidos_transportadora
    )

    correspondencias_unicas = 0
    correspondencias_multiplas = 0
    sem_correspondencia_transp = 0
    for chave in pedidos_transportadora:
        if chave[0] is None or chave[1] is None:
            continue
        quantidade = contagens_transp_ref.get(chave, 0)
        if quantidade == 0:
            sem_correspondencia_transp += 1
        elif quantidade == 1:
            correspondencias_unicas += 1
        else:
            correspondencias_multiplas += 1

    total_pedidos = len(pedidos)
    total_clientes = len(clientes)
    total_transportadoras = len(transportadoras)

    print("RELACIONAMENTO PEDIDOS → CLIENTES")
    print(f"Pedidos avaliados: {total_pedidos}")
    imprimir_taxa("Pedidos com customer_id informado e correspondência única", customer_correspondencia_unica, total_pedidos)
    imprimir_taxa("Pedidos com customer_id informado e correspondência múltipla", customer_correspondencia_multipla, total_pedidos)
    imprimir_taxa("Pedidos com customer_id informado e sem correspondência", customer_sem_correspondencia, total_pedidos)
    imprimir_taxa("Pedidos com customer_id ausente", customer_ausente, total_pedidos)
    imprimir_taxa("Clientes com customer_id ausente", sum(k is None for k in chaves_clientes), total_clientes)
    imprimir_taxa(
        "customer_id duplicados na referência (percentual das chaves informadas distintas)",
        chaves_clientes_duplicadas,
        len(contagens_clientes_ref),
    )
    imprimir_taxa(
        "Linhas excedentes por duplicidade na referência de clientes (percentual das linhas)",
        linhas_clientes_excedentes,
        total_clientes,
    )

    print("\nRELACIONAMENTO PEDIDOS → TRANSPORTADORAS")
    print(f"Pedidos avaliados: {total_pedidos}")
    imprimir_taxa("Pedidos com transportadora/UF informadas e correspondência única", correspondencias_unicas, total_pedidos)
    imprimir_taxa("Pedidos com transportadora/UF informadas e correspondência múltipla", correspondencias_multiplas, total_pedidos)
    imprimir_taxa("Pedidos com transportadora/UF informadas e sem correspondência", sem_correspondencia_transp, total_pedidos)
    imprimir_taxa("Pedidos com transportadora/UF ausente", chave_transp_ausente, total_pedidos)
    imprimir_taxa(
        "Linhas de referência com transportadora/UF ausente",
        sum(a is None or b is None for a, b in chaves_transportadoras),
        total_transportadoras,
    )
    imprimir_taxa(
        "Chaves transportadora + UF duplicadas na referência (percentual dos pares válidos distintos)",
        chaves_transp_duplicadas,
        len(contagens_transp_ref),
    )
    imprimir_taxa(
        "Linhas excedentes por duplicidade na referência de transportadoras",
        linhas_transp_excedentes,
        total_transportadoras,
    )

    print("\nCRITÉRIOS")
    print("Percentuais das categorias de pedidos usam o total de pedidos como denominador; chaves ausentes são exibidas separadamente e excluídas das categorias de chave informada.")
    print("Correspondência única/múltipla conta ocorrências do customer_id na referência de clientes; pedidos ausentes são uma categoria separada.")
    print("Chave de transportadora é o par transportadora + UF; a referência usa transportadora + uf_atendida.")
    print("As chaves textuais são comparadas após remover espaços externos, reduzir espaços repetidos e ignorar caixa.")
    print("Pedidos com chave de transportadora/UF incompleta são destacados como ausentes e excluídos das categorias de correspondência.")
    print("Duplicidades na referência são identificadas antes da avaliação; não são expandidas em junções.")


if __name__ == "__main__":
    validar()

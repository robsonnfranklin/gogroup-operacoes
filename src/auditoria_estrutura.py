"""Audita a estrutura de arquivos CSV sem exibir dados individuais.

A leitura dos arquivos ocorre somente quando este módulo é executado diretamente.
Usa apenas bibliotecas padrão do Python e processa os arquivos localmente.
"""

import csv
import hashlib
from pathlib import Path


DIRETORIO_CSV = Path(__file__).resolve().parent.parent / "data" / "raw"
CODIFICACOES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def hash_registro(linha):
    """Gera um hash estável da representação CSV de um registro."""
    conteudo = bytearray()
    for campo in linha:
        bytes_campo = campo.encode("utf-8")
        conteudo.extend(len(bytes_campo).to_bytes(8, "big"))
        conteudo.extend(bytes_campo)
    return hashlib.sha256(conteudo).digest()


def ler_csv(caminho):
    """Retorna métricas estruturais agregadas ou um erro de leitura."""
    ultimo_erro = None

    for codificacao in CODIFICACOES:
        try:
            with caminho.open("r", encoding=codificacao, newline="") as arquivo:
                leitor = csv.reader(arquivo, strict=True)
                cabecalho = next(leitor, None)
                if cabecalho is None:
                    return {
                        "registros": 0,
                        "colunas": [],
                        "ausentes": [],
                        "duplicados": 0,
                        "campos_incorretos": 0,
                        "linhas_vazias": 0,
                        "observacao": "arquivo vazio",
                    }

                total_registros = 0
                totais_nao_vazios = [0] * len(cabecalho)
                hashes_vistos = set()
                duplicados = 0
                campos_incorretos = 0
                linhas_vazias = 0

                for linha in leitor:
                    if not linha or all(campo.strip() == "" for campo in linha):
                        linhas_vazias += 1
                        continue

                    total_registros += 1
                    if len(linha) != len(cabecalho):
                        campos_incorretos += 1

                    digest = hash_registro(linha)
                    if digest in hashes_vistos:
                        duplicados += 1
                    else:
                        hashes_vistos.add(digest)

                    for indice in range(min(len(cabecalho), len(linha))):
                        if linha[indice].strip() != "":
                            totais_nao_vazios[indice] += 1

            ausentes = []
            for indice, nome in enumerate(cabecalho):
                quantidade = total_registros - totais_nao_vazios[indice]
                percentual = (quantidade / total_registros * 100) if total_registros else 0.0
                ausentes.append((nome, quantidade, percentual))

            return {
                "registros": total_registros,
                "colunas": cabecalho,
                "ausentes": ausentes,
                "duplicados": duplicados,
                "campos_incorretos": campos_incorretos,
                "linhas_vazias": linhas_vazias,
                "observacao": None,
            }
        except UnicodeDecodeError:
            ultimo_erro = f"erro de codificação ({codificacao})"
        except (csv.Error, OSError) as erro:
            return {"erro": f"erro de formato ou leitura: {type(erro).__name__}"}

    return {"erro": ultimo_erro or "não foi possível decodificar o arquivo"}


def auditar():
    """Imprime apenas nomes de arquivos/colunas e métricas agregadas."""
    if not DIRETORIO_CSV.is_dir():
        print("Diretório data/raw/ não encontrado.")
        return

    arquivos = sorted(DIRETORIO_CSV.glob("*.csv"))
    if not arquivos:
        print("Nenhum arquivo CSV encontrado em data/raw/.")
        return

    for caminho in arquivos:
        resultado = ler_csv(caminho)
        print(f"\nArquivo: {caminho.name}")
        if "erro" in resultado:
            print(f"Leitura: falhou ({resultado['erro']}).")
            continue

        print("Leitura: correta.")
        print(f"Registros não vazios: {resultado['registros']}")
        print(f"Colunas: {len(resultado['colunas'])}")
        print("Nomes das colunas:")
        for nome in resultado["colunas"]:
            print(f"- {nome}")
        print("Valores ausentes por coluna:")
        for nome, quantidade, percentual in resultado["ausentes"]:
            print(f"- {nome}: {quantidade} ({percentual:.2f}%)")
        print(f"Registros inteiramente duplicados: {resultado['duplicados']}")
        print(f"Registros com quantidade incorreta de campos: {resultado['campos_incorretos']}")
        print(f"Linhas vazias: {resultado['linhas_vazias']}")
        if resultado["observacao"]:
            print(f"Observação: {resultado['observacao']}.")


if __name__ == "__main__":
    auditar()

"""Verifica a consulta local das probabilidades oficiais de cancelamento.

Ao ser executado manualmente, carrega e valida a tabela com ler_tabela(),
testa limites derivados das faixas reconhecidas e imprime apenas os totais
de aprovações e reprovações. Não exibe faixas, percentuais ou valores.
"""

from regras_cancelamento import ler_tabela, obter_probabilidade


def dentro_de_faixa(dias, faixas):
    return any(
        faixa.inicio <= dias
        and (faixa.fim is None or dias <= faixa.fim)
        for faixa in faixas
    )


def valor_sem_faixa(faixas):
    """Deriva um inteiro sem cobertura a partir dos próprios intervalos."""
    ordenadas = sorted(faixas, key=lambda faixa: faixa.inicio)

    if not ordenadas:
        return 0

    if ordenadas[0].inicio > 0:
        return ordenadas[0].inicio - 1

    fim_anterior = ordenadas[0].fim
    for faixa in ordenadas[1:]:
        if fim_anterior is not None and faixa.inicio > fim_anterior + 1:
            return fim_anterior + 1
        if faixa.fim is None:
            return -1
        fim_anterior = max(fim_anterior, faixa.fim)

    if fim_anterior is not None:
        return fim_anterior + 1
    return -1


def executar():
    aprovados = 0
    reprovados = 0

    def verificar(condicao):
        nonlocal aprovados, reprovados
        if condicao:
            aprovados += 1
        else:
            reprovados += 1

    try:
        resultado = ler_tabela()
    except Exception:
        print("Testes aprovados: 0")
        print("Testes reprovados: 1")
        return

    verificar(resultado.apta_para_utilizacao)
    faixas = resultado.faixas

    if resultado.apta_para_utilizacao:
        for faixa in faixas:
            # O valor esperado vem diretamente da faixa oficial carregada.
            consultas = [faixa.inicio]
            if faixa.fim is not None:
                consultas.append(faixa.fim)
            else:
                # Mais de um ponto de consulta interno, sem limite artificial.
                consultas.extend((faixa.inicio + 1, faixa.inicio + 2))

            for dias in consultas:
                probabilidade, definida = obter_probabilidade(dias, resultado)
                verificar(definida and probabilidade == faixa.probabilidade)

    dia_sem_faixa = valor_sem_faixa(faixas)
    verificar(not dentro_de_faixa(dia_sem_faixa, faixas))
    probabilidade, definida = obter_probabilidade(dia_sem_faixa, resultado)
    verificar(not definida and probabilidade is None)

    for entrada_invalida in (None, "inválido", 1.5, True):
        probabilidade, definida = obter_probabilidade(entrada_invalida, resultado)
        verificar(not definida and probabilidade is None)

    print(f"Testes aprovados: {aprovados}")
    print(f"Testes reprovados: {reprovados}")


if __name__ == "__main__":
    executar()

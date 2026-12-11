"""Análise integrada local de pedidos, clientes e transportadoras.

A leitura ocorre apenas quando o arquivo é executado diretamente. Nenhum dado
é transmitido ou salvo. Resultados são agregados; chaves e dados individuais
nunca são exibidos. Duplicidades nas referências interrompem a análise antes
da construção dos mapas usados para combinar registros.
"""

import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path


DADOS = Path(__file__).resolve().parent.parent / "data" / "raw"
ARQUIVOS = {
    "pedidos": DADOS / "pedidos_excecao.csv",
    "clientes": DADOS / "clientes.csv",
    "transportadoras": DADOS / "transportadoras.csv",
}
CODIFICACOES = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
DATA_REFERENCIA = date(2026, 9, 30)
DATA_INICIAL_PEDIDOS = date(2026, 8, 1)
DATA_FINAL_PEDIDOS = date(2026, 9, 27)
FERIADOS_NACIONAIS = frozenset({
    date(2026, 9, 7),
    date(2026, 10, 12),
})

# Candidatos para nomes de campos equivalentes. Nenhum campo de identificação
# individual é impresso; estes campos só são usados internamente como chaves.
CAMPOS = {
    "customer_id": ("customer_id",),
    "transportadora": ("transportadora",),
    "uf_pedido": ("uf",),
    "uf_atendida": ("uf_atendida",),
    "tipo_excecao": ("tipo_excecao",),
    "status": ("status",),
    "sla": ("sla_contratado_dias_uteis", "sla_contratado", "sla"),
    "data_entrega": ("data_entrega",),
    "data_prometida": ("data_prometida",),
    "data_pedido": ("data_pedido",),
    "data_abertura_excecao": ("data_abertura_excecao",),
    "valor_pedido": ("valor", "valor_pedido", "valor_total"),
    "custo_frete": ("custo_medio_frete", "custo_frete", "valor_frete", "frete"),
    "pedidos_historicos": ("n_pedidos", "pedidos_historicos", "qtd_pedidos_historicos", "total_pedidos"),
    "receita_acumulada": ("receita_acumulada", "valor_receita_acumulada", "receita_total"),
    "contatos_atendimento": ("n_contatos_atendimento", "contatos_atendimento", "qtd_contatos_atendimento", "total_contatos"),
}


def normalizar_nome(valor):
    return re.sub(r"\s+", "_", (valor or "").strip().casefold())


def normalizar_chave(valor):
    if valor is None:
        return None
    chave = " ".join(valor.split()).casefold()
    return chave or None


def localizar_coluna(cabecalhos, campo):
    mapa = {normalizar_nome(nome): nome for nome in cabecalhos}
    for candidato in CAMPOS[campo]:
        nome = mapa.get(normalizar_nome(candidato))
        if nome is not None:
            return nome
    return None


def ler_csv(caminho):
    """Lê CSV localmente e tenta codificações usuais."""
    erro_codificacao = None
    for codificacao in CODIFICACOES:
        try:
            with caminho.open("r", encoding=codificacao, newline="") as arquivo:
                leitor = csv.DictReader(arquivo, strict=True)
                if leitor.fieldnames is None:
                    return [], [], None
                return leitor.fieldnames, list(leitor), None
        except UnicodeDecodeError:
            erro_codificacao = "erro de codificação"
        except (csv.Error, OSError) as erro:
            return None, None, f"erro de leitura/formato ({type(erro).__name__})"
    return None, None, erro_codificacao or "não foi possível decodificar o arquivo"


def numero_decimal(valor):
    """Interpreta decimal ou moeda com separadores brasileiros/internacionais.

    Espaços e prefixo R$ são aceitos. O agrupamento precisa ser válido; entradas
    malformadas retornam None. Valores zero permanecem zero, distintos de None.
    Em caso ambíguo de separador único seguido por três dígitos, assume milhar.
    """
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
        decimal_sep = "." if texto.rfind(".") > texto.rfind(",") else ","
        milhar_sep = "," if decimal_sep == "." else "."
        inteiro, fracao = texto.rsplit(decimal_sep, 1)
        grupos = inteiro.split(milhar_sep)
        if (not 1 <= len(fracao) <= 2 or not fracao.isdigit()
                or not 1 <= len(grupos[0]) <= 3 or not grupos[0].isdigit()
                or any(len(g) != 3 or not g.isdigit() for g in grupos[1:])):
            return None
        normalizado = "".join(grupos) + "." + fracao
    elif ponto or virgula:
        sep = "." if ponto else ","
        partes = texto.split(sep)
        if len(partes) == 2 and len(partes[1]) != 3:
            if not partes[0].isdigit() or not partes[1].isdigit() or len(partes[1]) > 2:
                return None
            normalizado = partes[0] + "." + partes[1]
        else:
            if (not 1 <= len(partes[0]) <= 3 or not partes[0].isdigit()
                    or any(len(g) != 3 or not g.isdigit() for g in partes[1:])):
                return None
            normalizado = "".join(partes)
    else:
        normalizado = texto

    try:
        valor_decimal = Decimal(sinal + normalizado)
        if parenteses:
            valor_decimal = -abs(valor_decimal)
        return valor_decimal if valor_decimal.is_finite() else None
    except InvalidOperation:
        return None


def numero_inteiro_ou_decimal(valor):
    if valor is None or not valor.strip():
        return None
    try:
        numero = Decimal(valor.strip())
        return numero if numero.is_finite() else None
    except InvalidOperation:
        return None


def interpretar_data(valor):
    if valor is None or not valor.strip():
        return None
    valor = valor.strip()
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for formato in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y",
                    "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(valor, formato).date()
        except ValueError:
            continue
    return None


def dias_uteis_atraso(data_prometida, data_final):
    """Conta dias úteis após o prazo até a data final, inclusive.

    Sábados, domingos e as datas presentes em FERIADOS_NACIONAIS são excluídos.
    O calendário contempla somente os feriados nacionais informados; o
    resultado segue provisório até confirmação do calendário aplicável.
    """
    if data_final <= data_prometida:
        return 0
    dias = 0
    atual = data_prometida + timedelta(days=1)
    while atual <= data_final:
        if atual.weekday() < 5 and atual not in FERIADOS_NACIONAIS:
            dias += 1
        atual += timedelta(days=1)
    return dias


def avaliar_prazo(data_entrega_bruta, data_prometida_bruta, data_pedido_bruta=None):
    """Retorna situação temporal e dias úteis provisórios de atraso.

    Para pedidos entregues, conta do dia seguinte ao prazo até a entrega.
    Para pedidos sem entrega, só considera vencido quando o prazo prometido
    antecede a data fixa de referência. Prazo igual ou posterior à referência
    não é classificado como atrasado.
    """
    sem_entrega = data_entrega_bruta is None or not data_entrega_bruta.strip()
    sem_prometida = data_prometida_bruta is None or not data_prometida_bruta.strip()
    entrega = None
    if not sem_entrega:
        entrega = interpretar_data(data_entrega_bruta)
        if entrega is None:
            return "data_invalida", None, False
        if entrega > DATA_REFERENCIA:
            # Data futura é conhecida, mas não é acontecimento realizado na
            # referência; trate o pedido como ainda não entregue até então.
            sem_entrega = True
        elif data_pedido_bruta is not None:
            data_pedido = interpretar_data(data_pedido_bruta)
            if data_pedido is not None and entrega < data_pedido:
                return "entrega_anterior_data_pedido", None, False
    if sem_prometida:
        return "data_prometida_ausente", None, sem_entrega
    prometida = interpretar_data(data_prometida_bruta)
    if prometida is None:
        return "data_invalida", None, sem_entrega
    if sem_entrega:
        if prometida >= DATA_REFERENCIA:
            return "prazo_nao_vencido", 0, True
        atraso = dias_uteis_atraso(prometida, DATA_REFERENCIA)
        return ("atrasado_em_aberto" if atraso else "prazo_nao_vencido"), atraso, True
    atraso = dias_uteis_atraso(prometida, entrega)
    return ("entregue_com_atraso" if atraso else "entregue_no_prazo_ou_antecipado"), atraso, False


def valor_campo(linha, coluna):
    return linha.get(coluna) if coluna else None


def rotulo(valor):
    return " ".join(valor.split()) if valor and valor.strip() else "(ausente)"


def imprimir_media(rotulo_indicador, soma, quantidade):
    if quantidade:
        print(f"  {rotulo_indicador}: {soma / quantidade:.2f} (n válido={quantidade})")
    else:
        print(f"  {rotulo_indicador}: indisponível (n válido=0)")


def imprimir_distribuicao(titulo, contagens, denominador):
    print(titulo)
    if not contagens:
        print("  sem registros")
        return
    for categoria, quantidade in sorted(contagens.items(), key=lambda item: (-item[1], item[0])):
        percentual = quantidade / denominador * 100 if denominador else 0.0
        print(f"  {categoria}: {quantidade} ({percentual:.2f}%)")


def auditar():
    """Valida referências e, se únicas, imprime análises agregadas."""
    tabelas = {}
    for nome, caminho in ARQUIVOS.items():
        cabecalhos, linhas, erro = ler_csv(caminho)
        if erro:
            print(f"Análise interrompida: falha ao ler arquivo de {nome} ({erro}).")
            return
        tabelas[nome] = (cabecalhos, linhas)

    hp, pedidos = tabelas["pedidos"]
    hc, clientes = tabelas["clientes"]
    ht, transportadoras = tabelas["transportadoras"]

    col_p_customer = localizar_coluna(hp, "customer_id")
    col_c_customer = localizar_coluna(hc, "customer_id")
    col_p_transp = localizar_coluna(hp, "transportadora")
    col_p_uf = localizar_coluna(hp, "uf_pedido")
    col_data_pedido = localizar_coluna(hp, "data_pedido")
    col_data_abertura = localizar_coluna(hp, "data_abertura_excecao")
    col_t_transp = localizar_coluna(ht, "transportadora")
    col_t_uf = localizar_coluna(ht, "uf_atendida")

    colunas_necessarias = (
        (col_p_customer, "customer_id"),
        (col_c_customer, "customer_id"),
        (col_p_transp, "transportadora"),
        (col_p_uf, "uf"),
        (col_data_pedido, "data_pedido"),
        (col_data_abertura, "data_abertura_excecao"),
        (col_t_transp, "transportadora"),
        (col_t_uf, "uf_atendida"),
        (localizar_coluna(hp, "tipo_excecao"), "tipo_excecao"),
        (localizar_coluna(hp, "status"), "status"),
        (localizar_coluna(hp, "data_entrega"), "data_entrega"),
        (localizar_coluna(hp, "data_prometida"), "data_prometida"),
        (localizar_coluna(hp, "valor_pedido"), "valor"),
        (localizar_coluna(hc, "pedidos_historicos"), "n_pedidos"),
        (localizar_coluna(hc, "receita_acumulada"), "receita_acumulada"),
        (localizar_coluna(hc, "contatos_atendimento"), "n_contatos_atendimento"),
        (localizar_coluna(ht, "sla"), "sla_contratado_dias_uteis"),
        (localizar_coluna(ht, "custo_frete"), "custo_medio_frete"),
    )
    colunas_ausentes = [esperada for coluna, esperada in colunas_necessarias if coluna is None]
    if colunas_ausentes:
        for nome in dict.fromkeys(colunas_ausentes):
            print(nome)
        return

    # A população analisada usa exclusivamente data_pedido e limites inclusivos.
    # Registros fora da faixa, sem data ou com data inválida não entram nas
    # análises seguintes; suas contagens agregadas são mantidas para transparência.
    total_pedidos_fonte = len(pedidos)
    pedidos_sem_data_pedido = 0
    pedidos_com_data_pedido_invalida = 0
    pedidos_fora_periodo = 0
    pedidos_populacao = []
    for pedido in pedidos:
        data_pedido_bruta = valor_campo(pedido, col_data_pedido)
        if data_pedido_bruta is None or not data_pedido_bruta.strip():
            pedidos_sem_data_pedido += 1
            continue
        data_pedido = interpretar_data(data_pedido_bruta)
        if data_pedido is None:
            pedidos_com_data_pedido_invalida += 1
            continue
        if DATA_INICIAL_PEDIDOS <= data_pedido <= DATA_FINAL_PEDIDOS:
            pedidos_populacao.append(pedido)
        else:
            pedidos_fora_periodo += 1
    pedidos = pedidos_populacao

    # Fase de pré-validação: conta chaves nas referências, campos ausentes e
    # pedidos sem correspondência. Nenhum mapa de junção é construído ainda.
    customer_ref = [normalizar_chave(r.get(col_c_customer)) for r in clientes]
    transp_ref = [
        (normalizar_chave(r.get(col_t_transp)), normalizar_chave(r.get(col_t_uf)))
        for r in transportadoras
    ]
    customer_counts = Counter(k for k in customer_ref if k is not None)
    transp_counts = Counter(k for k in transp_ref if None not in k)
    customer_duplicate_keys = sum(n > 1 for n in customer_counts.values())
    customer_excess_rows = sum(n - 1 for n in customer_counts.values() if n > 1)
    transp_duplicate_keys = sum(n > 1 for n in transp_counts.values())
    transp_excess_rows = sum(n - 1 for n in transp_counts.values() if n > 1)

    order_customer = [normalizar_chave(r.get(col_p_customer)) for r in pedidos]
    order_transp = [
        (normalizar_chave(r.get(col_p_transp)), normalizar_chave(r.get(col_p_uf)))
        for r in pedidos
    ]
    customer_missing = sum(k is None for k in order_customer)
    customer_unmatched = sum(k is not None and customer_counts.get(k, 0) == 0 for k in order_customer)
    transp_missing = sum(a is None or b is None for a, b in order_transp)
    transp_unmatched = sum(
        a is not None and b is not None and transp_counts.get((a, b), 0) == 0
        for a, b in order_transp
    )

    any_duplicates = customer_duplicate_keys > 0 or transp_duplicate_keys > 0
    if any_duplicates:
        print("ANÁLISE INTERROMPIDA: chaves duplicadas nas tabelas de referência.")
        print("Contagens agregadas da pré-validação:")
        print(f"Pedidos na população filtrada: {len(pedidos)}")
        print(f"Pedidos na fonte: {total_pedidos_fonte}")
        print(f"Pedidos com data_pedido ausente: {pedidos_sem_data_pedido}")
        print(f"Pedidos com data_pedido inválida: {pedidos_com_data_pedido_invalida}")
        print(f"Pedidos fora do período: {pedidos_fora_periodo}")
        print(f"Chaves customer_id duplicadas na referência de clientes: {customer_duplicate_keys}")
        print(f"Linhas excedentes por duplicidade em clientes: {customer_excess_rows}")
        print(f"Chaves transportadora + UF duplicadas na referência: {transp_duplicate_keys}")
        print(f"Linhas excedentes por duplicidade em transportadoras: {transp_excess_rows}")
        print(f"Pedidos com customer_id ausente: {customer_missing}")
        print(f"Pedidos com customer_id informado sem correspondência: {customer_unmatched}")
        print(f"Pedidos com transportadora/UF ausente: {transp_missing}")
        print(f"Pedidos com transportadora/UF informadas sem correspondência: {transp_unmatched}")
        return

    # As chaves de referência foram confirmadas únicas. Os mapas agora
    # preservam no máximo uma linha de referência por chave, portanto não
    # multiplicam pedidos.
    clientes_por_chave = {k: r for k, r in zip(customer_ref, clientes) if k is not None}
    transportadoras_por_chave = {
        k: r for k, r in zip(transp_ref, transportadoras) if None not in k
    }

    pedidos_com_cliente = []
    pedidos_com_transp = []
    cliente_sem_correspondencia = 0
    transp_sem_correspondencia = 0
    for pedido, chave_cliente, chave_transp in zip(pedidos, order_customer, order_transp):
        cliente = clientes_por_chave.get(chave_cliente) if chave_cliente is not None else None
        transportadora = (
            transportadoras_por_chave.get(chave_transp)
            if chave_transp[0] is not None and chave_transp[1] is not None
            else None
        )
        if cliente is None:
            cliente_sem_correspondencia += 1
        else:
            pedidos_com_cliente.append((pedido, cliente))
        if transportadora is None:
            transp_sem_correspondencia += 1
        else:
            pedidos_com_transp.append((pedido, transportadora))

    col_tipo = localizar_coluna(hp, "tipo_excecao")
    col_status = localizar_coluna(hp, "status")
    col_sla_pedido = localizar_coluna(hp, "sla")
    col_data_entrega = localizar_coluna(hp, "data_entrega")
    col_data_prometida = localizar_coluna(hp, "data_prometida")
    col_valor = localizar_coluna(hp, "valor_pedido")
    col_frete_pedido = localizar_coluna(hp, "custo_frete")
    col_sla_ref = localizar_coluna(ht, "sla")
    col_frete_ref = localizar_coluna(ht, "custo_frete")
    col_hist = localizar_coluna(hc, "pedidos_historicos")
    col_receita = localizar_coluna(hc, "receita_acumulada")
    col_contatos = localizar_coluna(hc, "contatos_atendimento")

    def dimensoes(pedido):
        tipo = rotulo(valor_campo(pedido, col_tipo))
        estado = rotulo(valor_campo(pedido, col_status))
        return tipo, estado

    def sla_do(pedido, transportadora):
        # Prioriza o SLA informado no registro do pedido; usa a referência
        # somente se o pedido não trouxer SLA preenchido.
        sla = valor_campo(pedido, col_sla_pedido)
        if sla is None or not sla.strip():
            sla = valor_campo(transportadora, col_sla_ref)
        return rotulo(sla)

    print("PRÉ-VALIDAÇÃO DOS RELACIONAMENTOS")
    print(f"Data de referência temporal: {DATA_REFERENCIA.isoformat()}")
    print(f"Intervalo inclusivo de data_pedido: {DATA_INICIAL_PEDIDOS.isoformat()} a {DATA_FINAL_PEDIDOS.isoformat()}")
    print(f"Pedidos na fonte: {total_pedidos_fonte}; sem data_pedido: {pedidos_sem_data_pedido}; data_pedido inválida: {pedidos_com_data_pedido_invalida}; fora do período: {pedidos_fora_periodo}")
    print(f"Pedidos: {len(pedidos)}")
    print(f"Clientes com customer_id ausente: {sum(k is None for k in customer_ref)}")
    print(f"Linhas de transportadora com chave composta ausente: {sum(a is None or b is None for a, b in transp_ref)}")
    print(f"Pedidos com customer_id ausente: {customer_missing}")
    print(f"Pedidos com customer_id informado sem correspondência: {customer_unmatched}")
    print(f"Pedidos com transportadora/UF ausente: {transp_missing}")
    print(f"Pedidos com transportadora/UF informadas sem correspondência: {transp_unmatched}")
    print(f"Pedidos sem correspondência de cliente por chave ausente ou não encontrada: {cliente_sem_correspondencia}")
    print(f"Pedidos sem correspondência de transportadora por chave ausente ou não encontrada: {transp_sem_correspondencia}")

    # 0. Medidas temporais: dias úteis provisórios excluem fins de semana,
    # mas não feriados. Idade da exceção é calculada separadamente em dias corridos.
    print("\nANÁLISE TEMPORAL DA POPULAÇÃO FILTRADA")
    print("Dias úteis considerados excluem sábados, domingos e os feriados nacionais informados.")
    print("Feriados nacionais considerados: 07/09/2026 e 12/10/2026; 12/10/2026 fica fora do horizonte até 30/09/2026.")
    print("Os dias úteis são provisórios até confirmação do calendário aplicável; nenhum feriado estadual ou municipal é presumido.")
    print("Nenhuma probabilidade ou taxa de cancelamento é consultada com base nestes valores provisórios.")
    atrasos_entregues = []
    atrasos_abertos = []
    entregues_no_prazo_ou_antecipadas = 0
    entregas_anteriores_ao_pedido = 0
    entregas_posteriores_referencia = 0
    prazos_abertos_nao_vencidos = 0
    entregas_sem_data = 0
    promessas_sem_data = 0
    entregas_com_data_invalida = 0
    promessas_com_data_invalida = 0
    datas_prazo_invalidas = 0
    datas_prazo_inconsistentes = 0
    idades_excecao = []
    excecoes_sem_data_abertura = 0
    datas_abertura_invalidas = 0
    datas_abertura_inconsistentes = 0
    for pedido in pedidos:
        raw_entrega = valor_campo(pedido, col_data_entrega)
        raw_prometida = valor_campo(pedido, col_data_prometida)
        if raw_entrega is None or not raw_entrega.strip():
            entregas_sem_data += 1
        if raw_prometida is None or not raw_prometida.strip():
            promessas_sem_data += 1
        else:
            if interpretar_data(raw_prometida) is None:
                promessas_com_data_invalida += 1
        if raw_entrega is not None and raw_entrega.strip():
            data_entrega_parseada = interpretar_data(raw_entrega)
            if data_entrega_parseada is None:
                entregas_com_data_invalida += 1
            elif data_entrega_parseada > DATA_REFERENCIA:
                entregas_posteriores_referencia += 1
        raw_data_pedido = valor_campo(pedido, col_data_pedido)
        situacao_prazo, atraso, entrega_ausente = avaliar_prazo(
            raw_entrega, raw_prometida, raw_data_pedido
        )
        if situacao_prazo == "data_invalida":
            datas_prazo_invalidas += 1
        elif situacao_prazo == "datas_inconsistentes":
            datas_prazo_inconsistentes += 1
        elif situacao_prazo == "entrega_anterior_data_pedido":
            entregas_anteriores_ao_pedido += 1
            datas_prazo_inconsistentes += 1
        elif situacao_prazo == "entregue_no_prazo_ou_antecipado":
            entregues_no_prazo_ou_antecipadas += 1
        elif situacao_prazo == "entregue_com_atraso":
            atrasos_entregues.append(atraso)
        elif situacao_prazo == "atrasado_em_aberto":
            atrasos_abertos.append(atraso)
        elif situacao_prazo == "prazo_nao_vencido":
            prazos_abertos_nao_vencidos += 1

        raw_abertura = valor_campo(pedido, col_data_abertura)
        if raw_abertura is None or not raw_abertura.strip():
            excecoes_sem_data_abertura += 1
        else:
            data_abertura = interpretar_data(raw_abertura)
            if data_abertura is None:
                datas_abertura_invalidas += 1
            elif data_abertura > DATA_REFERENCIA:
                datas_abertura_inconsistentes += 1
            else:
                idades_excecao.append((DATA_REFERENCIA - data_abertura).days)

    atrasos_validos = atrasos_entregues + atrasos_abertos
    print(f"Pedidos entregues no prazo ou antecipadamente: {entregues_no_prazo_ou_antecipadas}")
    print(f"Pedidos entregues com atraso: {len(atrasos_entregues)}")
    print(f"Entregas anteriores à data do pedido (inconsistentes): {entregas_anteriores_ao_pedido}")
    print(f"Entregas posteriores à data de referência, contadas separadamente e tratadas como não entregues: {entregas_posteriores_referencia}")
    print(f"Pedidos ainda não entregues com prazo vencido: {len(atrasos_abertos)}")
    print(f"Pedidos ainda não entregues com prazo não vencido: {prazos_abertos_nao_vencidos}")
    print(f"Pedidos sem data_entrega: {entregas_sem_data}")
    print(f"Pedidos sem data_prometida: {promessas_sem_data}")
    print(f"Pedidos com data_entrega inválida: {entregas_com_data_invalida}")
    print(f"Pedidos com data_prometida inválida: {promessas_com_data_invalida}")
    print(f"Pedidos com datas inválidas para prazo: {datas_prazo_invalidas}")
    print(f"Pedidos com datas inconsistentes para prazo: {datas_prazo_inconsistentes}")
    media_atraso_entregues = sum(atrasos_entregues) / len(atrasos_entregues) if atrasos_entregues else None
    media_atraso_abertos = sum(atrasos_abertos) / len(atrasos_abertos) if atrasos_abertos else None
    media_atraso = sum(atrasos_validos) / len(atrasos_validos) if atrasos_validos else None
    print(f"Média de dias úteis de atraso dos pedidos já entregues: {media_atraso_entregues:.2f} (n atrasados={len(atrasos_entregues)})" if media_atraso_entregues is not None else "Média de dias úteis de atraso dos pedidos já entregues: indisponível (n atrasados=0)")
    print(f"Média de dias úteis de atraso dos pedidos ainda não entregues com prazo vencido: {media_atraso_abertos:.2f} (n atrasados={len(atrasos_abertos)})" if media_atraso_abertos is not None else "Média de dias úteis de atraso dos pedidos ainda não entregues com prazo vencido: indisponível (n atrasados=0)")
    print(f"Média geral de dias úteis provisórios de atraso nos dois grupos: {media_atraso:.2f} (n atrasados={len(atrasos_validos)})" if media_atraso is not None else "Média geral de dias úteis provisórios de atraso: indisponível (n atrasados=0)")
    print("Nenhuma probabilidade de cancelamento é consultada com os dias úteis provisórios.")
    print("Idade da exceção, separada do atraso de entrega (dias corridos):")
    print(f"  Exceções com data_abertura_excecao ausente: {excecoes_sem_data_abertura}")
    print(f"  Exceções com data_abertura_excecao inválida: {datas_abertura_invalidas}")
    print(f"  Exceções com data_abertura_excecao posterior à referência: {datas_abertura_inconsistentes}")
    media_idade = sum(idades_excecao) / len(idades_excecao) if idades_excecao else None
    print(f"  Média de idade das exceções em dias corridos: {media_idade:.2f} (n válido={len(idades_excecao)})" if media_idade is not None else "  Média de idade das exceções em dias corridos: indisponível (n válido=0)")
    print("A idade da exceção é descritiva e não se torna automaticamente critério de prioridade.")

    # 1. Perfil por pedido associado e por cliente distinto em cada grupo.
    # Valores ausentes/inválidos são excluídos dos denominadores; zeros válidos
    # são incluídos. A chave de cliente permanece apenas em memória.
    print("\nPERFIL DOS CLIENTES ASSOCIADOS ÀS EXCEÇÕES")
    agregados_cliente = defaultdict(lambda: {
        "pedidos_historicos": [Decimal(0), 0, 0],
        "receita_acumulada": [Decimal(0), 0, 0],
        "contatos_atendimento": [Decimal(0), 0, 0],
        "pedidos_associados": 0,
        "clientes_distintos": {},
    })
    for pedido, cliente in pedidos_com_cliente:
        chave = dimensoes(pedido)
        acumulado = agregados_cliente[chave]
        acumulado["pedidos_associados"] += 1
        chave_cliente = normalizar_chave(valor_campo(cliente, col_c_customer))
        valores_cliente = {}
        for indicador, coluna in (
            ("pedidos_historicos", col_hist),
            ("receita_acumulada", col_receita),
            ("contatos_atendimento", col_contatos),
        ):
            numero = numero_decimal(valor_campo(cliente, coluna))
            valores_cliente[indicador] = numero
            if numero is None:
                acumulado[indicador][2] += 1
            else:
                acumulado[indicador][0] += numero
                acumulado[indicador][1] += 1
        acumulado["clientes_distintos"].setdefault(chave_cliente, valores_cliente)
    if not agregados_cliente:
        print("Sem pedidos com correspondência de cliente.")
    for (tipo, estado), dados in sorted(agregados_cliente.items()):
        clientes_grupo = dados["clientes_distintos"]
        print(f"Tipo de exceção: {tipo} | Status: {estado} | pedidos associados: {dados['pedidos_associados']} | clientes distintos: {len(clientes_grupo)}")
        print("  Médias por pedido associado:")
        imprimir_media("Pedidos históricos", *dados["pedidos_historicos"][:2])
        imprimir_media("Receita acumulada", *dados["receita_acumulada"][:2])
        imprimir_media("Contatos de atendimento", *dados["contatos_atendimento"][:2])
        print("  Médias por cliente distinto:")
        for indicador, rotulo_indicador in (
            ("pedidos_historicos", "Pedidos históricos"),
            ("receita_acumulada", "Receita acumulada"),
            ("contatos_atendimento", "Contatos de atendimento"),
        ):
            valores_validos = [
                valores[indicador] for valores in clientes_grupo.values()
                if valores[indicador] is not None
            ]
            imprimir_media(
                rotulo_indicador,
                sum(valores_validos, Decimal(0)),
                len(valores_validos),
            )
            ausentes_distintos = len(clientes_grupo) - len(valores_validos)
            print(f"    Clientes distintos com valor ausente/inválido: {ausentes_distintos}")
        print("  Ausentes/inválidos por indicador: "
              f"pedidos históricos={dados['pedidos_historicos'][2]}, "
              f"receita acumulada={dados['receita_acumulada'][2]}, "
              f"contatos={dados['contatos_atendimento'][2]}")
    print("Denominador das médias por pedido: pedidos com cliente correspondente e valor válido do indicador; clientes repetidos contam em cada pedido associado.")
    print("Denominador das médias por cliente distinto: clientes únicos do grupo com valor válido do indicador; cada customer_id conta uma vez por grupo.")

    # 2. Transportadoras: pedidos com correspondência única; métricas de frete
    # usam valores válidos, atrasos usam somente datas válidas e entregues.
    print("\nANÁLISE DAS TRANSPORTADORAS POR SLA")
    por_sla = defaultdict(lambda: {
        "pedidos": 0, "fretes": Decimal(0), "fretes_validos": 0,
        "fretes_invalidos": 0, "atrasados": 0, "entregues_validos": 0,
        "dias_atraso": 0, "n_atrasos": 0,
        "atrasados_abertos": 0, "dias_atraso_abertos": 0,
        "prazos_abertos_nao_vencidos": 0, "entregues_antecipados_ou_no_prazo": 0,
        "entregas_anteriores_pedido": 0, "entregas_posteriores_referencia": 0,
        "datas_invalidas": 0,
        "datas_inconsistentes": 0,
        "sem_data_entrega": 0, "sem_data_prometida": 0,
    })
    # Quando o custo médio contratual da referência substitui um custo próprio
    # do pedido, ele é associado a cada pedido daquela transportadora. Assim,
    # a média agregada pondera cada transportadora pela quantidade de pedidos
    # associados; esse indicador não representa necessariamente custo realizado.
    for pedido, transportadora in pedidos_com_transp:
        sla = sla_do(pedido, transportadora)
        dados = por_sla[sla]
        dados["pedidos"] += 1
        raw_frete = valor_campo(pedido, col_frete_pedido)
        if raw_frete is None or not raw_frete.strip():
            raw_frete = valor_campo(transportadora, col_frete_ref)
        frete = numero_decimal(raw_frete)
        if frete is None:
            dados["fretes_invalidos"] += 1
        else:
            dados["fretes"] += frete
            dados["fretes_validos"] += 1

        raw_entrega = valor_campo(pedido, col_data_entrega)
        raw_prometida = valor_campo(pedido, col_data_prometida)
        if raw_entrega is None or not raw_entrega.strip():
            dados["sem_data_entrega"] += 1
        if raw_prometida is None or not raw_prometida.strip():
            dados["sem_data_prometida"] += 1
        if raw_entrega is not None and raw_entrega.strip():
            data_entrega_parseada = interpretar_data(raw_entrega)
            if data_entrega_parseada is not None and data_entrega_parseada > DATA_REFERENCIA:
                dados["entregas_posteriores_referencia"] += 1
        raw_data_pedido = valor_campo(pedido, col_data_pedido)
        situacao_prazo, atraso, entrega_ausente = avaliar_prazo(
            raw_entrega, raw_prometida, raw_data_pedido
        )
        if situacao_prazo == "data_invalida":
            dados["datas_invalidas"] += 1
            continue
        if situacao_prazo == "entrega_anterior_data_pedido":
            dados["datas_inconsistentes"] += 1
            dados["entregas_anteriores_pedido"] += 1
            continue
        if situacao_prazo == "atrasado_em_aberto":
            dados["atrasados_abertos"] += 1
            dados["dias_atraso_abertos"] += atraso
            continue
        if situacao_prazo == "prazo_nao_vencido":
            dados["prazos_abertos_nao_vencidos"] += 1
            continue
        # A taxa de entrega por SLA considera apenas entregas realizadas e
        # datas válidas até a data de referência; antecipadas têm atraso zero.
        if entrega_ausente or situacao_prazo not in (
            "entregue_no_prazo_ou_antecipado", "entregue_com_atraso"
        ):
            continue
        dados["entregues_validos"] += 1
        if situacao_prazo == "entregue_no_prazo_ou_antecipado":
            dados["entregues_antecipados_ou_no_prazo"] += 1
        else:
            dados["atrasados"] += 1
            dados["dias_atraso"] += atraso
            dados["n_atrasos"] += 1

    if not por_sla:
        print("Sem pedidos com correspondência de transportadora.")
    total_com_transp = len(pedidos_com_transp)
    for sla, dados in sorted(por_sla.items(), key=lambda item: (-item[1]["pedidos"], item[0])):
        print(f"SLA: {sla}")
        print(f"  Pedidos associados: {dados['pedidos']} ({dados['pedidos'] / total_com_transp * 100 if total_com_transp else 0:.2f}% do total com transportadora correspondente)")
        frete_medio = dados["fretes"] / dados["fretes_validos"] if dados["fretes_validos"] else None
        print(f"  Custo médio de frete de referência da transportadora associada: {frete_medio:.2f} (n válido={dados['fretes_validos']})" if frete_medio is not None else "  Custo médio de frete de referência da transportadora associada: indisponível (n válido=0)")
        atraso_pct = dados["atrasados"] / dados["entregues_validos"] * 100 if dados["entregues_validos"] else 0.0
        print(f"  Entregas atrasadas: {dados['atrasados']} ({atraso_pct:.2f}% das entregas com datas válidas)")
        media_atraso = dados["dias_atraso"] / dados["n_atrasos"] if dados["n_atrasos"] else None
        print(f"  Média de dias úteis provisórios de atraso entre entregas atrasadas: {media_atraso:.2f} (n atrasos={dados['n_atrasos']})" if media_atraso is not None else "  Média de dias úteis provisórios de atraso entre entregas atrasadas: indisponível (n atrasos=0)")
        media_abertos = dados["dias_atraso_abertos"] / dados["atrasados_abertos"] if dados["atrasados_abertos"] else None
        print(f"  Pedidos abertos com prazo vencido: {dados['atrasados_abertos']}; média de atraso: {media_abertos:.2f} dias úteis provisórios" if media_abertos is not None else f"  Pedidos abertos com prazo vencido: 0; média de atraso: indisponível")
        print(f"  Pedidos abertos com prazo não vencido: {dados['prazos_abertos_nao_vencidos']}")
        print(f"  Entregues no prazo ou antecipadamente: {dados['entregues_antecipados_ou_no_prazo']}")
        print(f"  Entregas anteriores à data do pedido: {dados['entregas_anteriores_pedido']}")
        print(f"  Entregas posteriores à referência, contadas separadamente e tratadas como não entregues: {dados['entregas_posteriores_referencia']}")
        print(f"  Datas inválidas: {dados['datas_invalidas']}; inconsistentes: {dados['datas_inconsistentes']}; sem entrega: {dados['sem_data_entrega']}; sem prometida: {dados['sem_data_prometida']}")
        print(f"  Frete ausente/inválido: {dados['fretes_invalidos']}")
    print("Denominadores: distribuição SLA = pedidos com transportadora correspondente; percentual de atraso = entregas realizadas até a referência com ambas as datas válidas; médias = casos atrasados válidos de cada grupo; custo médio de frete de referência = valores válidos associados aos pedidos.")
    print("Os prazos por SLA usam os mesmos dias úteis provisórios: fins de semana e feriados nacionais informados são excluídos; nenhum feriado estadual ou municipal é presumido.")

    # 3. Financeiro: totais e médias são valores associados aos pedidos com
    # exceção; não representam automaticamente prejuízo ou recuperação.
    print("\nANÁLISE FINANCEIRA")
    print("Valores são montantes associados aos pedidos com exceção; não são classificados como prejuízo ou valor recuperável.")
    financeiro = defaultdict(lambda: {
        "pedidos": 0, "valor_soma": Decimal(0), "valor_n": 0,
        "valor_faltante": 0, "frete_soma": Decimal(0), "frete_n": 0,
        "frete_faltante": 0,
    })
    financeiro_por_tipo = defaultdict(lambda: {
        "pedidos": 0, "valor_soma": Decimal(0), "valor_n": 0,
        "frete_soma": Decimal(0), "frete_n": 0,
    })
    # Se não há custo próprio no pedido, o custo médio contratual da referência
    # é associado a ele. Ao calcular médias por pedido, cada transportadora fica
    # ponderada pela quantidade de pedidos a ela associados.
    for pedido, chave_transp in zip(pedidos, order_transp):
        tipo, estado = dimensoes(pedido)
        dados = financeiro[(tipo, estado)]
        dados_tipo = financeiro_por_tipo[tipo]
        dados["pedidos"] += 1
        dados_tipo["pedidos"] += 1
        valor = numero_decimal(valor_campo(pedido, col_valor))
        if valor is None:
            dados["valor_faltante"] += 1
        else:
            dados["valor_soma"] += valor
            dados["valor_n"] += 1
            dados_tipo["valor_soma"] += valor
            dados_tipo["valor_n"] += 1
        frete_bruto = valor_campo(pedido, col_frete_pedido)
        if frete_bruto is None or not frete_bruto.strip():
            referencia_transp = (
                transportadoras_por_chave.get(chave_transp)
                if chave_transp[0] is not None and chave_transp[1] is not None
                else None
            )
            if referencia_transp is not None:
                frete_bruto = valor_campo(referencia_transp, col_frete_ref)
        frete = numero_decimal(frete_bruto)
        if frete is None:
            dados["frete_faltante"] += 1
        else:
            dados["frete_soma"] += frete
            dados["frete_n"] += 1
            dados_tipo["frete_soma"] += frete
            dados_tipo["frete_n"] += 1

    print("Ticket médio e custo médio de frete de referência da transportadora associada por tipo de exceção:")
    for tipo, dados in sorted(financeiro_por_tipo.items()):
        ticket = dados["valor_soma"] / dados["valor_n"] if dados["valor_n"] else None
        frete_medio = dados["frete_soma"] / dados["frete_n"] if dados["frete_n"] else None
        print(f"Tipo de exceção: {tipo} | pedidos: {dados['pedidos']}")
        print(f"  Ticket médio associado: {ticket:.2f} (n válido={dados['valor_n']})" if ticket is not None else "  Ticket médio associado: indisponível (n válido=0)")
        print(f"  Custo médio de frete de referência da transportadora associada: {frete_medio:.2f} (n válido={dados['frete_n']})" if frete_medio is not None else "  Custo médio de frete de referência da transportadora associada: indisponível (n válido=0)")

    for (tipo, estado), dados in sorted(financeiro.items()):
        valor_medio = dados["valor_soma"] / dados["valor_n"] if dados["valor_n"] else None
        frete_medio = dados["frete_soma"] / dados["frete_n"] if dados["frete_n"] else None
        print(f"Tipo de exceção: {tipo} | Status: {estado} | pedidos: {dados['pedidos']}")
        print(f"  Valor associado total: {dados['valor_soma']:.2f} (n válido={dados['valor_n']}; ausente/inválido={dados['valor_faltante']})")
        print(f"  Ticket médio associado: {valor_medio:.2f} (n válido={dados['valor_n']})" if valor_medio is not None else "  Ticket médio associado: indisponível (n válido=0)")
        print(f"  Custo médio de frete de referência da transportadora associada: {frete_medio:.2f} (n válido={dados['frete_n']}; ausente/inválido={dados['frete_faltante']})" if frete_medio is not None else f"  Custo médio de frete de referência da transportadora associada: indisponível (n válido=0; ausente/inválido={dados['frete_faltante']})")
    print("Denominadores: ticket médio = pedidos do grupo com valor válido; custo médio de frete de referência da transportadora associada = pedidos do grupo com valor de frete válido. Zeros são incluídos e ausências/inválidos excluídos.")

    # 4. Cruzamento agregado tipo/status/SLA. Frequências e percentuais dentro
    # de cada tipo/status mostram concentração descritiva, sem inferência causal.
    print("\nANÁLISE COMBINADA: TIPO DE EXCEÇÃO × STATUS × SLA")
    cruzamento = Counter()
    totais_grupo = Counter()
    for pedido, transportadora in pedidos_com_transp:
        tipo, estado = dimensoes(pedido)
        sla = sla_do(pedido, transportadora)
        cruzamento[(tipo, estado, sla)] += 1
        totais_grupo[(tipo, estado)] += 1
    for (tipo, estado, sla), quantidade in sorted(cruzamento.items()):
        denominador = totais_grupo[(tipo, estado)]
        print(f"Tipo de exceção: {tipo} | Status: {estado} | SLA: {sla} | pedidos: {quantidade} ({quantidade / denominador * 100 if denominador else 0:.2f}% do grupo tipo/status)")
    print("Denominador de concentração: pedidos do mesmo tipo de exceção e status com transportadora correspondente.")
    print("As distribuições são descritivas e não indicam que SLA ou transportadora causou uma exceção ou atraso.")


if __name__ == "__main__":
    auditar()

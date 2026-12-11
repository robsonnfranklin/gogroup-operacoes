"""Interface web local do GoGroup Operações, usando somente a stdlib.

O servidor é limitado a 127.0.0.1. Consultas acessam o serviço local apenas
após solicitação do operador. O adaptador Groq permanece desativado e nenhuma
resposta de IA é simulada.
"""

import json
import os
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

try:
    from . import agente_operacoes, motor_priorizacao, servico_consulta
    from .provedores.groq_provider import GroqProvider
except ImportError:
    import agente_operacoes
    import motor_priorizacao
    import servico_consulta
    from provedores.groq_provider import GroqProvider


HOST_LOCAL = "127.0.0.1"
PORTA_PADRAO = 8765
LIMITE_CORPO_BYTES = 16 * 1024
LIMITE_REFERENCIA_CHARS = 256
LIMITE_SOLICITACAO_CHARS = 2000
GROQ_ENABLED_ENV = "GROQ_ENABLED"
DEMO_ENABLED_ENV = "GOGROUP_DEMO"
DEMO_REFERENCE = "DEMO-001"
MENSAGENS_ERRO_GROQ = {
    "autenticacao": "A autenticação do provedor falhou. Verifique a configuração da credencial.",
    "permissao": "O provedor negou a permissão. Verifique as permissões da conta.",
    "limite_requisicoes": "O limite de requisições foi atingido. Aguarde e tente novamente.",
    "modelo_indisponivel": "O modelo configurado está indisponível ou sem acesso.",
    "timeout": "O tempo de resposta do provedor foi excedido. Tente novamente mais tarde.",
    "falha_conexao": "Não foi possível conectar ao provedor de IA.",
    "desativado": "O provedor de IA está desativado nesta execução.",
    "configuracao": "A configuração do provedor está incompleta no ambiente do servidor.",
    "requisicao_rejeitada": "O provedor rejeitou a solicitação. Verifique a compatibilidade da configuração.",
    "resposta_invalida": "O provedor retornou uma resposta inválida. Tente novamente mais tarde.",
    "resposta_vazia": "O provedor não retornou conteúdo para a análise.",
    "resposta_recusada": "O provedor não pôde concluir esta solicitação.",
    "resposta_incompleta": "O provedor retornou uma análise incompleta. Tente novamente.",
    "indisponivel": "A análise por IA está indisponível no momento.",
}
PASTA_WEB = Path(__file__).resolve().parent / "web"
TIPO_CONTEUDO = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}

def groq_habilitado_por_ambiente():
    return os.environ.get(GROQ_ENABLED_ENV, "").strip().casefold() in {
        "1", "true", "yes", "on",
    }


def criar_agente_operacoes():
    """Cria o agente; Groq só ativa com opt-in explícito no ambiente."""
    return agente_operacoes.AgenteOperacoes(
        GroqProvider(enabled=groq_habilitado_por_ambiente())
    )


# Permite injeção em testes; em operação, a configuração é lida no processo
# a cada solicitação, evitando agente obsoleto em relação ao /api/status.
AGENTE = None


def obter_agente_operacoes():
    return AGENTE if AGENTE is not None else criar_agente_operacoes()


def demo_habilitado_por_ambiente():
    return os.environ.get(DEMO_ENABLED_ENV, "").strip().casefold() in {
        "1", "true", "yes", "on",
    }


def criar_consulta_demo(referencia):
    """Retorna somente um caso fictício fixo; nunca abre arquivos de dados."""
    if referencia != DEMO_REFERENCE:
        return SimpleNamespace(estado="nao_encontrado")
    return SimpleNamespace(
        estado="encontrado",
        status_pedido="aberta",
        tipo_excecao="falha_personalizacao",
        informacoes_operacionais={
            "situacao_temporal": "nao_entregue_prazo_vencido",
            "dias_uteis_atraso": 2,
            "fila_operacional": "fila_tratamento",
            "idade_pendencia_dias": 3,
            "tratamento_indicado": agente_operacoes.TRATAMENTO_REPRODUZIR,
            "maquina": "DEMO-MAQUINA-01",
            "brinde_no_pedido": "informação fictícia de demonstração",
            "campanha_promocional_disponivel": False,
            "transportadora_nome": "Transportadora DEMO",
            "transportadora": {"sla_contratado_dias_uteis": "DEMO"},
        },
        historico_cliente={"pedidos_historicos": 2, "contatos_atendimento": 1},
        justificativas=(
            "Caso totalmente fictício criado apenas para validar a interface.",
            "Tratamento indicado pela regra existente; aprovação humana necessária.",
        ),
        regras_nao_mapeadas=("Dados DEMO não representam um pedido real.",),
        informacoes_indisponiveis=(
            "Dados financeiros e identificadores reais não estão disponíveis no modo DEMO.",
            "Campanha promocional não está informada; não foi inferida pelo brinde.",
        ),
    )


def _priorizacao_demo():
    return {
        "estado": "demo_isolado",
        "modo_demo": True,
        "metodologia": motor_priorizacao.ROTULO_PRIORIZACAO_PROPOSTA,
        "quantidade_candidatos": 0,
        "quantidade_selecionada": 0,
        "quantidade_acima_capacidade": None,
        "capacidade_disponivel": False,
        "selecionados": [],
        "mensagem": "Priorização real desativada no modo DEMO; nenhum dado empresarial foi consultado.",
    }


def processar_priorizacao():
    """Lista somente vagas propostas; referências vão apenas para a UI local."""
    if demo_habilitado_por_ambiente():
        return 200, _priorizacao_demo()
    try:
        resultado = motor_priorizacao.avaliar_pedidos()
        if resultado.falha_validacao or resultado.referencias_duplicadas:
            return 503, {"estado": "priorizacao_indisponivel"}
        capacidade = (
            resultado.capacidade_tratativas_por_dia
            if resultado.parametros_operacionais_apto else None
        )
        priorizacao = motor_priorizacao.priorizar_pedidos(
            resultado.avaliacoes, capacidade
        )
        selecionados = []
        for item in priorizacao.itens:
            if not item.selecionado:
                continue
            avaliacao = item.avaliacao
            referencia = getattr(avaliacao, "referencia_pedido", None)
            if not isinstance(referencia, str) or not referencia.strip():
                return 503, {"estado": "priorizacao_indisponivel"}
            selecionados.append({
                "referencia": referencia,
                "status": _valor_textual(getattr(avaliacao, "status_pedido", None)),
                "tipo_excecao": _valor_textual(getattr(avaliacao, "tipo_excecao", None)),
                "posicao": item.posicao,
                "justificativa": item.justificativa,
                "tratamento_indicado": _valor_textual(avaliacao.tratamento_indicado),
                "aprovacao_humana_necessaria": item.exige_analise_humana,
                "probabilidade_nao_aplicavel_ou_ausente": (
                    item.probabilidade_nao_aplicavel_ou_ausente
                ),
            })
        return 200, {
            "estado": "encontrado",
            "modo_demo": False,
            "metodologia": motor_priorizacao.ROTULO_PRIORIZACAO_PROPOSTA,
            "quantidade_candidatos": priorizacao.quantidade_candidatos,
            "quantidade_selecionada": priorizacao.quantidade_selecionada,
            "quantidade_acima_capacidade": priorizacao.quantidade_acima_capacidade,
            "capacidade_disponivel": priorizacao.capacidade_disponivel,
            "capacidade_diaria": capacidade,
            "fila_tratamento": sum(
                avaliacao.fila_operacional == "fila_tratamento"
                for avaliacao in resultado.avaliacoes
            ),
            "fila_acompanhamento": sum(
                avaliacao.fila_operacional in (
                    "acompanhamento_transportadora", "acompanhamento_cliente"
                ) for avaliacao in resultado.avaliacoes
            ),
            "status_nao_mapeados": sum(
                avaliacao.fila_operacional == "status_nao_mapeado"
                for avaliacao in resultado.avaliacoes
            ),
            "selecionados": selecionados,
        }
    except Exception:
        return 503, {"estado": "priorizacao_indisponivel"}

def estado_provedor_ia():
    """Expõe apenas o estado da configuração, nunca valores de credenciais."""
    if not groq_habilitado_por_ambiente():
        estado = "desativado"
    elif (not os.environ.get("GROQ_API_KEY", "").strip()
            or not os.environ.get("GROQ_MODEL", "").strip()):
        estado = "configuracao_incompleta"
    else:
        estado = "habilitado"
    return {"estado": estado, "modo_demo": demo_habilitado_por_ambiente()}


def _valor_textual(valor, max_chars=500):
    if valor is None:
        return None
    if isinstance(valor, (str, int, float, bool)):
        return str(valor)[:max_chars]
    return None


def preparar_resposta_consulta(resultado):
    """Projeta a resposta do serviço para a UI, sem IDs, histórico ou finanças."""
    estado = getattr(resultado, "estado", "consulta_indisponivel")
    if estado != "encontrado":
        return {"estado": estado, "modo_demo": demo_habilitado_por_ambiente()}

    operacao = getattr(resultado, "informacoes_operacionais", {}) or {}
    temporal = {
        chave: operacao.get(chave)
        for chave in (
            "situacao_temporal", "dias_uteis_atraso", "fila_operacional",
            "idade_pendencia_dias",
        )
        if operacao.get(chave) is not None
    }
    transportadora = operacao.get("transportadora", {}) or {}
    exibicao = {
        "estado": "encontrado",
        "status": _valor_textual(getattr(resultado, "status_pedido", None)),
        "tipo_excecao": _valor_textual(getattr(resultado, "tipo_excecao", None)),
        "temporal": temporal,
        "transportadora": {
            "nome": _valor_textual(operacao.get("transportadora_nome")),
            "sla_contratado_dias_uteis": _valor_textual(
                transportadora.get("sla_contratado_dias_uteis")
            ),
        },
        "tratamento_indicado": _valor_textual(
            operacao.get("tratamento_indicado")
        ),
        "avisos": [],
        "regras_nao_mapeadas": [],
    }

    try:
        contexto_seguro = agente_operacoes.montar_contexto(resultado)
        exibicao["avisos"] = list(contexto_seguro["informacoes_indisponiveis"])
        exibicao["regras_nao_mapeadas"] = list(
            contexto_seguro["regras_nao_mapeadas"]
        )
    except (AttributeError, TypeError, ValueError):
        exibicao["avisos"] = ["Algumas informações da consulta estão indisponíveis."]

    tratamento_reproducao = (
        exibicao["tratamento_indicado"] == agente_operacoes.TRATAMENTO_REPRODUZIR
    )
    if tratamento_reproducao:
        maquina = _valor_textual(operacao.get("maquina"))
        brinde = _valor_textual(operacao.get("brinde_no_pedido"))
        if maquina is not None:
            exibicao["maquina"] = maquina
        if brinde is not None:
            exibicao["brinde_no_pedido"] = brinde
        exibicao["campanha_promocional_disponivel"] = bool(
            operacao.get("campanha_promocional_disponivel", False)
        )
    return exibicao


def processar_consulta(payload):
    if not isinstance(payload, dict):
        return 400, {"estado": "solicitacao_invalida"}
    referencia = payload.get("referencia")
    if (not isinstance(referencia, str) or not referencia.strip()
            or len(referencia) > LIMITE_REFERENCIA_CHARS):
        return 400, {"estado": "referencia_invalida"}
    if demo_habilitado_por_ambiente() or referencia.strip() == DEMO_REFERENCE:
        resultado = criar_consulta_demo(referencia.strip())
    else:
        try:
            resultado = servico_consulta.consultar_pedido(referencia.strip())
        except Exception:
            return 503, {"estado": "consulta_indisponivel"}
    exibicao = preparar_resposta_consulta(resultado)
    status = 200 if exibicao.get("estado") == "encontrado" else 422
    return status, exibicao


def processar_analise(payload):
    if not isinstance(payload, dict):
        return 400, {"estado": "solicitacao_invalida"}
    referencia = payload.get("referencia")
    solicitacao = payload.get("solicitacao")
    if (not isinstance(referencia, str) or not referencia.strip()
            or len(referencia) > LIMITE_REFERENCIA_CHARS
            or not isinstance(solicitacao, str) or not solicitacao.strip()
            or len(solicitacao) > LIMITE_SOLICITACAO_CHARS):
        return 400, {"estado": "solicitacao_invalida"}
    try:
        resultado_consulta = (
            criar_consulta_demo(referencia.strip())
            if (demo_habilitado_por_ambiente()
                    or referencia.strip() == DEMO_REFERENCE)
            else servico_consulta.consultar_pedido(referencia.strip())
        )
        if getattr(resultado_consulta, "estado", None) != "encontrado":
            return 422, {"estado": "consulta_indisponivel"}
        resultado_agente = obter_agente_operacoes().responder(
            resultado_consulta, solicitacao.strip()
        )
    except Exception:
        return 503, {"estado": "analise_indisponivel"}

    if resultado_agente.estado in ("provedor_indisponivel", "resposta_invalida"):
        categoria = (
            "resposta_invalida"
            if resultado_agente.estado == "resposta_invalida"
            else getattr(resultado_agente, "categoria_erro", None)
        )
        if categoria not in MENSAGENS_ERRO_GROQ:
            categoria = "indisponivel"
        return 503, {
            "estado": "ia_indisponivel",
            "categoria": categoria,
            "mensagem": MENSAGENS_ERRO_GROQ[categoria],
        }
    if resultado_agente.estado != "aguardando_aprovacao_humana":
        return 503, {"estado": "analise_indisponivel"}
    fatos = [
        {"campo": campo, "valor": valor}
        for campo, valor in resultado_agente.informacoes_relevantes
    ]
    return 200, {
        "estado": resultado_agente.estado,
        "diagnostico": resultado_agente.diagnostico,
        "informacoes_relevantes": fatos,
        "informacoes_indisponiveis": list(
            resultado_agente.informacoes_indisponiveis
        ),
        "recomendacao": resultado_agente.recomendacao,
        "fundamentacao": list(resultado_agente.fundamentacao),
        "aprovacao_humana_necessaria": True,
    }


class HandlerLocal(BaseHTTPRequestHandler):
    server_version = "GoGroupLocal/1.0"
    sys_version = ""

    def log_message(self, format_string, *args):
        # Evita logs com caminhos, referências ou conteúdo de requisições.
        return

    def _enviar(self, status, conteudo, content_type="application/json; charset=utf-8"):
        if isinstance(conteudo, (dict, list)):
            corpo = json.dumps(conteudo, ensure_ascii=False).encode("utf-8")
        elif isinstance(conteudo, bytes):
            corpo = conteudo
        else:
            corpo = str(conteudo).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        caminho = urlsplit(self.path).path
        if caminho == "/api/status":
            self._enviar(200, estado_provedor_ia())
            return
        if caminho == "/api/priorizacao":
            status, dados = processar_priorizacao()
            self._enviar(status, dados)
            return
        recurso = TIPO_CONTEUDO.get(caminho)
        if recurso is None:
            self._enviar(404, {"estado": "recurso_nao_encontrado"})
            return
        nome, content_type = recurso
        try:
            conteudo = (PASTA_WEB / nome).read_bytes()
        except OSError:
            self._enviar(503, {"estado": "interface_indisponivel"})
            return
        self._enviar(200, conteudo, content_type)

    def do_POST(self):
        caminho = urlsplit(self.path).path
        if caminho not in ("/api/consulta", "/api/analise"):
            self._enviar(404, {"estado": "recurso_nao_encontrado"})
            return
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._enviar(400, {"estado": "solicitacao_invalida"})
            return
        if tamanho <= 0 or tamanho > LIMITE_CORPO_BYTES:
            self._enviar(413, {"estado": "tamanho_de_solicitacao_invalido"})
            return
        try:
            payload = json.loads(self.rfile.read(tamanho).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._enviar(400, {"estado": "solicitacao_invalida"})
            return
        status, resposta = (
            processar_consulta(payload)
            if caminho == "/api/consulta"
            else processar_analise(payload)
        )
        self._enviar(status, resposta)


def criar_servidor(porta=PORTA_PADRAO):
    """Cria servidor exclusivamente no loopback; não aceita host externo."""
    if not isinstance(porta, int) or isinstance(porta, bool) or not 1 <= porta <= 65535:
        raise ValueError("porta_invalida")
    servidor = ThreadingHTTPServer((HOST_LOCAL, porta), HandlerLocal)
    servidor.daemon_threads = True
    return servidor


def main():
    servidor = criar_servidor()
    print(f"GoGroup Operações disponível em http://localhost:{servidor.server_port}")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()


if __name__ == "__main__":
    main()

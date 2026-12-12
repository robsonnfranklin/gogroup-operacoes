"use strict";

const $ = (selector) => document.querySelector(selector);
const lookupForm = $("#lookup-form");
const lookupButton = $("#lookup-button");
const lookupMessage = $("#lookup-message");
const resultPanel = $("#result-panel");
const analysisForm = $("#analysis-form");
const analysisButton = $("#analysis-button");
const analysisMessage = $("#analysis-message");
const analysisResult = $("#analysis-result");
const INVALID_QUESTION_MESSAGE = "Digite uma pergunta válida para iniciar a investigação.";
let currentReference = "";

const viewLabels = {
  dashboard: "Dashboard",
  excecoes: "Central de exceções",
  consulta: "Consulta de pedido",
  assistente: "Assistente operacional",
};
const statusLabels = {
  aberta: "Aberta",
  em_analise: "Em análise",
  aguardando_transportadora: "Aguardando transportadora",
  aguardando_cliente: "Aguardando cliente",
};

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined && value !== null) element.textContent = String(value);
  return element;
}

function setMessage(element, message, kind = "") {
  element.textContent = message;
  element.className = `message${kind ? ` ${kind}` : ""}`;
}

function perguntaValida(value) {
  return typeof value === "string" && /[\p{L}\p{N}]/u.test(value);
}

function atualizarIndicadoresAmbiente(modoPublico) {
  const indicadores = modoPublico
    ? {
        cabecalho: "Demonstração pública",
        lateral: "Ambiente público",
        descricao: "Demonstração com dados exclusivamente fictícios",
        rodape: "Hospedado no Render • Dados DEMO",
      }
    : {
        cabecalho: "Somente localhost",
        lateral: "Ambiente local",
        descricao: "Processamento neste computador",
        rodape: "Área reservada para ativo oficial da marca. Nenhum logotipo foi recriado.",
      };
  $("#environment-header-label").textContent = indicadores.cabecalho;
  $("#environment-sidebar-title").textContent = indicadores.lateral;
  $("#environment-sidebar-description").textContent = indicadores.descricao;
  $("#environment-footer").textContent = indicadores.rodape;
}

function navigate(viewName) {
  if (!viewLabels[viewName]) return;
  document.querySelectorAll(".view").forEach((view) => {
    const selected = view.id === `view-${viewName}`;
    view.hidden = !selected;
    view.classList.toggle("active", selected);
  });
  document.querySelectorAll(".nav-item").forEach((item) => {
    const selected = item.dataset.view === viewName;
    item.classList.toggle("active", selected);
    if (selected) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  $("#breadcrumb-current").textContent = viewLabels[viewName];
}

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.view));
});
document.querySelectorAll("[data-go]").forEach((button) => {
  button.addEventListener("click", () => navigate(button.dataset.go));
});

async function post(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    body: JSON.stringify(body),
  });
  let payload;
  try {
    payload = await response.json();
  } catch (_error) {
    throw new Error("Resposta local inválida.");
  }
  return { response, payload };
}

let cachedPriorities = [];
let demoModeActive = false;

function addTableCell(row, value, className = "") {
  const cell = node("td", className, value === undefined || value === null || value === "" ? "Não indicado" : value);
  row.append(cell);
  return cell;
}

function renderPriorityRows(items, target, withAction) {
  const body = document.getElementById(target);
  body.replaceChildren();
  if (!items.length) {
    const row = node("tr");
    const cell = node("td", "", demoModeActive
      ? "Lista empresarial bloqueada no modo DEMO."
      : "Nenhum pedido selecionado ou lista indisponível.");
    cell.colSpan = withAction ? 7 : 6;
    row.append(cell);
    body.append(row);
    return;
  }
  for (const item of items) {
    const row = node("tr");
    addTableCell(row, item.posicao);
    addTableCell(row, item.referencia, "local-reference");
    addTableCell(row, statusLabels[item.status] || item.status);
    addTableCell(row, item.tipo_excecao);
    addTableCell(row, item.tratamento_indicado || "Análise humana; sem regra de tratamento", "treatment");
    const rationale = addTableCell(row, item.justificativa, "rationale");
    if (item.probabilidade_nao_aplicavel_ou_ausente) {
      rationale.append(node("small", "attention-flag", "Probabilidade oficial não aplicável ou indisponível; não usada como zero."));
    }
    if (withAction) {
      const action = node("td");
      const button = node("button", "button button-primary", "Investigar");
      button.type = "button";
      button.addEventListener("click", () => {
        $("#reference").value = item.referencia;
        navigate("consulta");
        $("#reference").focus();
      });
      action.append(button);
      row.append(action);
    }
    body.append(row);
  }
}

function aplicarFiltroPrioridades() {
  const filtro = $("#priority-filter").value.trim().toLocaleLowerCase("pt-BR");
  const itens = cachedPriorities.filter((item) => {
    const texto = [item.referencia, item.status, item.tipo_excecao, item.tratamento_indicado]
      .filter(Boolean).join(" ").toLocaleLowerCase("pt-BR");
    return texto.includes(filtro);
  });
  renderPriorityRows(itens, "central-priority-body", true);
  if (!demoModeActive) {
    $("#central-priority-message").textContent = `${itens.length} sugestão(ões) visível(is) após o filtro.`;
  }
}

async function carregarPrioridades() {
  const estado = $("#priority-refresh-state");
  try {
    const response = await fetch("/api/priorizacao", { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw new Error("priority_unavailable");
    demoModeActive = data.modo_demo === true;
    if (demoModeActive) {
      cachedPriorities = [];
      estado.textContent = "Modo DEMO isolado";
      $("#priority-banner-title").textContent = "Modo DEMO ativo — lista empresarial bloqueada";
      $("#priority-banner-copy").textContent = "Use a referência fictícia DEMO-001 para validar a investigação. Nenhum CSV ou parâmetro real é consultado neste modo.";
      $("#dashboard-priority-meta").textContent = data.mensagem;
      $("#central-priority-meta").textContent = data.mensagem;
      $("#central-priority-message").textContent = "Consulta de demonstração aceita somente DEMO-001.";
      $("#queue-treatment-count").textContent = "DEMO";
      $("#queue-follow-count").textContent = "—";
      $("#queue-unmapped-count").textContent = "—";
      renderPriorityRows([], "dashboard-priority-body", false);
      renderPriorityRows([], "central-priority-body", true);
      $("#priority-filter").disabled = true;
      return;
    }
    if (data.estado !== "encontrado") throw new Error("priority_unavailable");
    cachedPriorities = Array.isArray(data.selecionados) ? data.selecionados : [];
    estado.textContent = data.capacidade_disponivel
      ? "Avaliação local atualizada"
      : "Capacidade pendente de validação humana";
    $("#queue-treatment-count").textContent = data.fila_tratamento;
    $("#queue-follow-count").textContent = data.fila_acompanhamento;
    $("#queue-unmapped-count").textContent = data.status_nao_mapeados;
    const cap = data.capacidade_diaria ?? "indisponível";
    const excedentes = data.quantidade_acima_capacidade ?? "indisponível";
    const resumo = `${data.quantidade_candidatos} na fila de tratamento · ${data.quantidade_selecionada} sugestões dentro da capacidade (${cap}/dia) · ${excedentes} acima da capacidade.`;
    $("#dashboard-priority-meta").textContent = resumo;
    $("#central-priority-meta").textContent = resumo;
    renderPriorityRows(cachedPriorities.slice(0, 5), "dashboard-priority-body", false);
    aplicarFiltroPrioridades();
  } catch (_error) {
    estado.textContent = "Priorização indisponível";
    $("#dashboard-priority-meta").textContent = "Não foi possível carregar a avaliação local.";
    $("#central-priority-meta").textContent = "Não foi possível carregar a avaliação local.";
    renderPriorityRows([], "dashboard-priority-body", false);
    renderPriorityRows([], "central-priority-body", true);
  }
}
async function atualizarStatusProvedor() {
  const box = $("#ai-provider-status");
  const title = $("#ai-status-title");
  const description = $("#ai-status-description");
  const publicDemoWarning = $("#public-demo-warning");
  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    const status = await response.json();
    if (!response.ok) throw new Error("status_unavailable");
    atualizarIndicadoresAmbiente(status.modo_publico === true);
    publicDemoWarning.hidden = status.modo_publico !== true;
    if (status.modo_publico === true) {
      $("#reference").placeholder = "DEMO-001";
      $("#reference").setAttribute("aria-describedby", "public-demo-warning");
    }
    if (status.estado === "habilitado") {
      title.textContent = "Groq habilitado por configuração local";
      description.textContent = "A chamada ocorre somente após solicitação. Toda recomendação depende de aprovação humana.";
      box.classList.add("available");
    } else if (status.estado === "configuracao_incompleta") {
      title.textContent = "Configuração do Groq incompleta";
      description.textContent = "O provedor não enviará solicitações até que as variáveis necessárias estejam disponíveis no processo.";
    } else {
      title.textContent = "Provedor Groq desativado";
      description.textContent = "A análise por IA não está disponível enquanto GROQ_ENABLED não for ativada explicitamente.";
    }
  } catch (_error) {
    title.textContent = "Status do provedor indisponível";
    description.textContent = "Não foi possível consultar a configuração local. Nenhuma chamada foi iniciada.";
  }
}

function addDetail(list, label, value) {
  if (value === undefined || value === null || value === "") value = "Não informado";
  const wrapper = node("div");
  wrapper.append(node("dt", "", label));
  wrapper.append(node("dd", "", value));
  list.append(wrapper);
}

function addNotice(container, title, entries) {
  const card = node("section", `notice-card${entries.length ? "" : " empty"}`);
  card.append(node("h3", "", title));
  const list = node("ul");
  if (entries.length) {
    for (const entry of entries) list.append(node("li", "", entry));
  } else {
    list.append(node("li", "", "Nenhum aviso registrado."));
  }
  card.append(list);
  container.append(card);
}

const contextLabels = {
  status_pedido: "Status",
  tipo_excecao: "Tipo de exceção",
  "operacao.situacao_temporal": "Situação temporal",
  "operacao.dias_uteis_atraso": "Dias úteis de atraso",
  "operacao.fila_operacional": "Fila operacional",
  "operacao.idade_pendencia_dias": "Idade da pendência em dias",
  "operacao.tratamento_indicado": "Tratamento indicado pelo motor",
  "operacao.maquina": "Máquina",
  "operacao.brinde_no_pedido": "Brinde no pedido",
  "operacao.campanha_promocional_disponivel": "Informação de campanha promocional",
  "transportadora.sla_contratado_dias_uteis": "SLA contratado em dias úteis",
  "historico_cliente.pedidos_historicos": "Pedidos históricos",
  "historico_cliente.contatos_atendimento": "Contatos com atendimento",
};

function appendTextList(container, entries) {
  const list = node("ul");
  for (const entry of entries || []) list.append(node("li", "", entry));
  if (!entries || !entries.length) list.append(node("li", "", "Nenhuma informação registrada."));
  container.append(list);
}

function renderAnalysis(data) {
  analysisResult.replaceChildren();
  analysisResult.hidden = false;

  const heading = node("div", "analysis-result-heading");
  heading.append(node("p", "eyebrow", "INVESTIGAÇÃO · REVISÃO HUMANA"));
  heading.append(node("h3", "", "Análise do pedido"));
  analysisResult.append(heading);

  const diagnosis = node("p", "analysis-diagnosis", data.diagnostico || "Diagnóstico indisponível.");
  analysisResult.append(diagnosis);

  const facts = node("section", "analysis-result-section");
  facts.append(node("h4", "", "Informações relevantes"));
  const factList = node("dl", "analysis-facts");
  for (const item of data.informacoes_relevantes || []) {
    const label = contextLabels[item.campo] || item.campo;
    const wrapper = node("div");
    wrapper.append(node("dt", "", label));
    wrapper.append(node("dd", "", item.valor));
    factList.append(wrapper);
  }
  if (!factList.childElementCount) factList.append(node("p", "muted", "Nenhum campo relevante foi selecionado."));
  facts.append(factList);
  analysisResult.append(facts);

  const recommendation = node("section", "recommendation-box");
  recommendation.append(node("h4", "", "Tratamento"));
  recommendation.append(node("p", "", data.recomendacao || "Nenhum tratamento foi indicado pelo motor; é necessária análise humana."));
  recommendation.append(node("small", "", "Esta indicação não executa uma ação e depende de aprovação humana."));
  analysisResult.append(recommendation);

  const lists = node("div", "analysis-lists");
  const unavailable = node("section", "analysis-result-section");
  unavailable.append(node("h4", "", "Informações indisponíveis"));
  appendTextList(unavailable, data.informacoes_indisponiveis);
  lists.append(unavailable);
  const grounds = node("section", "analysis-result-section");
  grounds.append(node("h4", "", "Regras e justificativas fornecidas pelo serviço"));
  appendTextList(grounds, data.fundamentacao);
  lists.append(grounds);
  analysisResult.append(lists);
  analysisResult.append(node("p", "approval-inline", "Recomendação sujeita à aprovação humana."));
}

function renderResult(data) {
  const details = $("#result-details");
  const warnings = $("#warnings-area");
  const reproduction = $("#reproduction-details");
  const reproductionList = $("#reproduction-list");
  details.replaceChildren();
  warnings.replaceChildren();
  reproductionList.replaceChildren();

  $("#status-chip").textContent = statusLabels[data.status] || data.status || "Status não informado";
  addDetail(details, "Tipo de exceção", data.tipo_excecao);
  addDetail(details, "Situação temporal", data.temporal?.situacao_temporal);
  addDetail(details, "Dias úteis de atraso", data.temporal?.dias_uteis_atraso);
  addDetail(details, "Idade da pendência (dias corridos)", data.temporal?.idade_pendencia_dias);
  addDetail(details, "Fila operacional", data.temporal?.fila_operacional);
  addDetail(details, "Transportadora", data.transportadora?.nome);
  addDetail(details, "SLA contratado (dias úteis)", data.transportadora?.sla_contratado_dias_uteis);
  addDetail(details, "Tratamento indicado", data.tratamento_indicado);

  const isReproduction = data.tratamento_indicado === "produzir o item novamente";
  reproduction.hidden = !isReproduction;
  if (isReproduction) {
    addDetail(reproductionList, "Máquina", data.maquina);
    addDetail(reproductionList, "Brinde no pedido", data.brinde_no_pedido);
    addDetail(
      reproductionList,
      "Informação de campanha promocional",
      data.campanha_promocional_disponivel ? "Disponível" : "Indisponível; não inferida pelo brinde",
    );
  }

  addNotice(warnings, "Informações indisponíveis", data.avisos || []);
  addNotice(warnings, "Regras não mapeadas", data.regras_nao_mapeadas || []);
  resultPanel.hidden = false;
}

lookupForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const reference = $("#reference").value.trim();
  currentReference = "";
  resultPanel.hidden = true;
  analysisMessage.textContent = "";
  lookupButton.disabled = true;
  setMessage(lookupMessage, "Consultando o serviço local...");
  try {
    const { payload } = await post("/api/consulta", { referencia: reference });
    if (payload.estado !== "encontrado") {
      setMessage(lookupMessage, "Não foi possível consultar esse pedido. Verifique a referência ou consulte o suporte local.", "error");
      return;
    }
    currentReference = reference;
    renderResult(payload);
    setMessage(lookupMessage, "Consulta concluída.", "success");
  } catch (_error) {
    setMessage(lookupMessage, "O serviço local não respondeu. Tente novamente.", "error");
  } finally {
    lookupButton.disabled = false;
  }
});

analysisForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const solicitacao = $("#analysis-request").value.trim();
  analysisResult.hidden = true;
  analysisResult.replaceChildren();
  analysisMessage.textContent = "";
  if (!perguntaValida(solicitacao)) {
    setMessage(analysisMessage, INVALID_QUESTION_MESSAGE, "error");
    return;
  }
  if (!currentReference) {
    setMessage(analysisMessage, "Consulte um pedido antes de solicitar uma análise.", "error");
    return;
  }
  analysisButton.disabled = true;
  setMessage(analysisMessage, "Verificando disponibilidade do agente...");
  try {
    const { payload } = await post("/api/analise", {
      referencia: currentReference,
      solicitacao,
    });
    if (payload.estado === "ia_indisponivel") {
      setMessage(analysisMessage, payload.mensagem, "error");
    } else if (payload.estado === "aguardando_aprovacao_humana") {
      renderAnalysis(payload);
      setMessage(analysisMessage, "Investigação concluída para revisão humana.", "success");
    } else {
      setMessage(analysisMessage, "A análise não está disponível. Nenhuma ação foi executada.", "error");
    }
  } catch (_error) {
    setMessage(analysisMessage, "O serviço local não respondeu. Nenhuma ação foi executada.", "error");
  } finally {
    analysisButton.disabled = false;
  }
});

$("#priority-filter").addEventListener("input", aplicarFiltroPrioridades);
atualizarStatusProvedor();
carregarPrioridades();

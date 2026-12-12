# GoGroup Operações

## Apresentação

GoGroup Operações é uma aplicação local de apoio à investigação e ao tratamento de exceções em pedidos. A solução combina regras determinísticas, indicadores operacionais e uma interface web para ajudar a equipe a organizar a fila diária e entender os dados disponíveis.

A priorização implementada é uma **proposta da solução**. Ela não representa uma política oficial da GoGroup e não substitui decisões da equipe.

## Problema operacional

Exceções de pedidos podem exigir investigação de prazos, transportadora, histórico operacional e tratamento aplicável. Sem uma visão consistente, fica mais difícil organizar o trabalho dentro da capacidade diária e identificar informações que ainda precisam de confirmação.

A aplicação consolida essas informações localmente, sugere uma ordem de atenção e mantém decisões e ações operacionais sob controle humano.

## Funcionalidades

- Avaliação local da população definida para o desafio, com regras temporais e calendário documentados.
- Consulta individual pela referência interna do pedido.
- Priorização proposta da fila de tratamento, limitada pela capacidade diária configurada.
- Justificativas determinísticas para a posição sugerida e sinalização de dados ausentes.
- Separação entre prioridade e tratamento indicado pelo motor.
- Apoio opcional de IA para organizar uma investigação em linguagem natural.
- Interface web local com Dashboard, Central de Exceções, consulta e Assistente Operacional.
- Modo DEMO com o pedido fictício `DEMO-001`, separado das fontes reais.
- Testes automatizados com dados fictícios e HTTP simulado.

A interface e o motor não executam reenvios, reembolsos ou cancelamentos.

## Arquitetura

```mermaid
flowchart LR
    UI[Interface web localhost] --> WEB[Servidor web Python]
    WEB --> SERVICE[Serviço local de consulta]
    SERVICE --> MOTOR[Motor determinístico]
    MOTOR --> FILES[Arquivos locais do desafio]
    WEB --> AGENT[Agente operacional]
    AGENT --> FILTER[Contexto permitido e minimizado]
    FILTER --> GROQ[Adaptador Groq opcional]
    AGENT --> HUMAN[Aprovação humana]
```

- **Servidor web**: usa `127.0.0.1:8765` localmente e só aceita bind público com a dupla confirmação do modo DEMO.
- **Serviço de consulta**: associa a referência a uma avaliação atual do motor e rejeita referências ausentes, duplicadas ou inconsistentes.
- **Motor**: aplica regras temporais, operacionais e financeiras documentadas; calcula a proposta de priorização em memória.
- **Agente**: recebe somente os campos operacionais permitidos. Não altera os resultados determinísticos nem escolhe tratamentos.
- **Adaptador Groq**: usa Chat Completions com JSON Schema estrito quando habilitado explicitamente. O provedor permanece desativado por padrão.

## Motor de priorização

A metodologia proposta considera somente a fila de tratamento (`aberta` e `em_analise`) e respeita a capacidade diária identificada localmente. A ordenação utiliza:

1. Exposição esperada a reembolso, quando calculável com valor e probabilidade oficiais.
2. Em empate ou indisponibilidade desse indicador, probabilidade oficial de cancelamento.
3. Dias úteis de atraso.
4. Idade da exceção.

Valores ausentes não são convertidos em zero e são sinalizados. Receita acumulada, probabilidade de recompra e custo unitário de atendimento não determinam a prioridade. A seleção indica uma ordem sugerida de atenção; não é autorização para agir.

O tratamento indicado é uma informação separada. Quando não há regra documentada para o tratamento, o caso continua exigindo análise humana. A regra reconhecida para reprodução permanece independente da posição de prioridade. Toda recomendação requer revisão e aprovação humana.

## Agente de IA e Groq

O agente organiza uma investigação com base no contexto operacional permitido pelo serviço. A resposta do modelo não pode criar tratamentos, alterar prioridades, custos ou probabilidades; o tratamento apresentado vem do motor. A aprovação humana continua obrigatória.

Com o Groq habilitado, a solicitação em linguagem natural e o contexto minimizado são enviados ao provedor externo. Não inclua dados pessoais, referências reais ou informações confidenciais no texto livre da solicitação. Sem configuração e ativação explícitas, a interface informa que a análise por IA está indisponível, sem simular uma resposta.

## Interface e modo DEMO

A execução local padrão fica em `localhost`. O modo DEMO local é ativado com `GOGROUP_DEMO=1` e usa a referência fictícia `DEMO-001`. Na publicação, `GOGROUP_PUBLIC_DEMO=1` exige também `GOGROUP_DEMO=1`; todas as consultas ficam limitadas a `DEMO-001`, não acessam o serviço real, CSVs, parâmetros ou motor empresarial, e a priorização empresarial fica indisponível.

O DEMO pode ser usado com o provedor de IA desativado. Se o Groq for habilitado para demonstrar a integração, somente o contexto fictício fixo do DEMO é obtido pela aplicação; a chamada externa depende de opt-in explícito. A interface avisa para não inserir dados reais no texto livre.

## Tecnologias

- Python e bibliotecas padrão (`http.server`, `csv`, `json`, `decimal`, entre outras).
- HTML, CSS e JavaScript sem framework.
- `unittest` e mocks para testes.
- Groq Chat Completions opcional, por HTTP com a biblioteca padrão.

Não são necessárias instalações adicionais para iniciar o servidor ou executar os testes.

## Instalação e execução no Windows

1. Instale uma versão suportada do Python 3 com o Python Launcher (`py`).
2. Abra o PowerShell na pasta do projeto e confirme a instalação:

   ```powershell
   py --version
   ```

3. Para executar a aplicação com as fontes locais do desafio, deixe `GOGROUP_DEMO` desativado e inicie:

   ```powershell
   Remove-Item Env:GOGROUP_DEMO -ErrorAction SilentlyContinue
   $env:GROQ_ENABLED = "0"
   py -B -m src.web_app
   ```

4. Acesse `http://localhost:8765` no navegador. O servidor escuta somente no loopback. Encerre com `Ctrl+C`.

### Executar em modo DEMO

Em outra sessão do PowerShell, ou após encerrar a aplicação, defina:

```powershell
$env:GOGROUP_DEMO = "1"
$env:GROQ_ENABLED = "0"
py -B -m src.web_app
```

Na tela de consulta, use a referência fictícia `DEMO-001`. O modo DEMO não carrega os dados empresariais.

### Configurar o provedor Groq

O uso do Groq é opcional. Configure as variáveis no processo que iniciará o servidor; não as salve no repositório nem em arquivos versionados.

No PowerShell, a chave pode ser lida sem eco no terminal e mantida somente no ambiente da sessão:

```powershell
$secure = Read-Host "GROQ_API_KEY" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $env:GROQ_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
$env:GROQ_MODEL = "openai/gpt-oss-20b"
$env:GROQ_ENABLED = "1"
py -B -m src.web_app
```

`GROQ_API_KEY` é a credencial da conta, `GROQ_MODEL` escolhe o modelo e `GROQ_ENABLED=1` ativa explicitamente o provedor. Para desativá-lo, use `GROQ_ENABLED=0` ou remova a variável. O servidor precisa ser iniciado novamente para receber alterações feitas no ambiente do Windows.

## Publicação no Render

O serviço web do Render precisa escutar em `0.0.0.0` e na porta de `PORT`; quando a variável não estiver presente, a aplicação usa `10000`. A configuração pública é deliberadamente limitada ao DEMO e o processo falha ao iniciar se `GOGROUP_PUBLIC_DEMO=1` estiver ativo sem `GOGROUP_DEMO=1`. Consulte a [documentação de Web Services do Render](https://render.com/docs/web-services).

No painel do Render, crie um **Web Service** conectado ao repositório e configure:

- **Build Command:** `python -m compileall -q src`
- **Start Command:** `python -B -m src.web_app`
- **Health Check Path:** `/healthz`

Defina as variáveis do serviço no painel do Render:

| Variável | Valor / uso |
| --- | --- |
| `GOGROUP_PUBLIC_DEMO` | `1` para habilitar o bind público seguro |
| `GOGROUP_DEMO` | `1` obrigatório junto com o modo público |
| `PORT` | Fornecida pelo Render; fallback da aplicação: `10000` |
| `GROQ_ENABLED` | `0` por padrão; use somente `1` para habilitar análises por IA |
| `GROQ_API_KEY` | Segredo cadastrado no ambiente do serviço, nunca no repositório |
| `GROQ_MODEL` | Nome do modelo escolhido para a integração |
| `GROQ_MAX_REQUESTS_PER_MINUTE` | Limite inteiro positivo por processo; padrão `10` |

Para publicar sem IA, configure `GROQ_ENABLED=0` e não forneça a chave. Para habilitar o Groq, cadastre `GROQ_API_KEY` como variável secreta e configure também `GROQ_MODEL`; somente `GROQ_ENABLED=1` ativa chamadas. O limite é uma janela móvel em memória por processo e se reinicia quando o serviço reinicia. No modo público, a aplicação só consulta o caso fictício fixo, mantém a priorização empresarial bloqueada e exibe um aviso para não inserir dados reais. Nenhum deploy ou chamada ao Groq é realizado por estas instruções.

## Testes

Os testes usam fixtures fictícias e mocks; não precisam das fontes reais nem fazem chamadas à API:

```powershell
py -B -m unittest discover -s tests -v
py -B -m unittest src.motor_priorizacao -v
```

## Limitações e decisões humanas

- A proposta de priorização não é política oficial da GoGroup e deve ser validada pelo negócio antes de ser adotada como procedimento.
- Casos sem dados, probabilidade, capacidade ou regra de tratamento suficientes exigem análise humana.
- A prioridade não define qual tratamento executar. Não há execução automática de operações.
- O agente não substitui a validação do motor nem a aprovação humana.
- O calendário e os parâmetros dependem das definições fornecidas pelo cenário; não são inferidos pelo sistema.
- A resposta do modelo pode ser indisponível, recusada ou incompatível; nesses casos a aplicação informa uma categoria segura e mantém a revisão humana.
- Os dados originais e parâmetros do desafio são confidenciais e devem permanecer fora da entrega pública.

## Proteção de dados no Git

O `.gitignore` exclui `data/`, `reports/`, arquivos CSV, XLS/XLSX, Parquet e arquivos `.env`/`.env.*`; `.env.example` permanece permitido. O README não contém valores de parâmetros nem dados de pedidos.

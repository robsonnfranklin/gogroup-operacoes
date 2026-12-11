# Critérios de priorização de pedidos com exceção

## Objetivo e princípio de decisão

O modelo organiza os pedidos com exceção para apoiar a seleção diária de casos e a escolha de uma alternativa de resolução. As regras e os parâmetros definidos pelo negócio são o fundamento de todos os cálculos e decisões. As cinco dimensões abaixo fornecem informações para aplicar essas regras; não são critérios independentes somados em uma pontuação.

O modelo não atribui pesos, limites de pontuação, faixas de atraso ou probabilidades próprias. Quando uma regra ou um parâmetro necessário não estiver definido, o caso deve ser sinalizado para análise humana, sem completar a lacuna por suposição.

A saída deve conter, para cada pedido selecionado, uma justificativa compreensível que identifique as condições de negócio aplicadas, os dados usados, a alternativa considerada e eventuais informações ausentes. A justificativa não deve apresentar o valor do pedido como prejuízo.

## Referência temporal e população analisada

- **Data de referência:** 30/09/2026. Essa data é fixa para esta análise; não se utiliza a data atual do computador.
- **População:** exceções abertas de pedidos realizados entre 01/08/2026 e 27/09/2026, inclusive.
- **Campo de delimitação do período:** `data_pedido`. A inclusão no intervalo deve ser verificada por essa data.
- `data_abertura_excecao` representa quando a exceção foi aberta. Esse campo é distinto de `data_pedido` e não substitui o campo usado para delimitar a população.

Para pedidos entregues, comparar `data_prometida` com `data_entrega` e calcular o atraso em dias úteis, conforme as regras aplicáveis. A confirmação de quais feriados devem ser excluídos da contagem de dias úteis está pendente; nenhum calendário de feriados é presumido.

Para pedidos ainda não entregues, usar 30/09/2026 como data de referência para verificar se o prazo prometido já venceu. Enquanto o prazo não tiver vencido, o pedido não deve ser classificado como atrasado. Se a comparação não permitir determinar o vencimento com os dados ou regras disponíveis, sinalizar para análise humana.

Datas ausentes ou inválidas devem ser sinalizadas; não se deve presumir uma data nem completar valores ausentes.

## Base comum: regras e parâmetros do negócio

Antes da classificação, o processo deve carregar e validar as regras aplicáveis, incluindo as categorias de parâmetros de:

- tratamento de datas prometidas, situação do pedido e dias de atraso;
- taxas de cancelamento conforme os dias de atraso;
- custos de reenvio e de reembolso;
- capacidade diária de atendimento ou resolução.

Esses parâmetros governam a interpretação das cinco dimensões e a seleção final. O modelo deve registrar qual regra foi aplicada e preservar a distinção entre dado informado, cálculo derivado e decisão orientada pelo negócio.

Se um parâmetro obrigatório estiver ausente, inválido ou não aplicável ao caso, não se deve substituí-lo por um valor presumido. O pedido fica marcado para revisão humana.

## 1. Urgência operacional

A urgência descreve a situação temporal e operacional do pedido. A avaliação considera:

- data prometida;
- situação atual do pedido;
- dias de atraso, calculados conforme a regra de tratamento de datas definida pelo negócio;
- regras de tratamento aplicáveis à situação do pedido, inclusive a interpretação de datas ausentes ou inválidas.

A classificação temporal deve respeitar o estado do pedido. Um pedido sem data de entrega não é automaticamente considerado atrasado; um pedido com data ausente, inválida ou incompatível com sua situação deve ser sinalizado segundo a regra de negócio ou encaminhado para análise humana.

A urgência operacional não representa, por si só, o impacto financeiro da resolução. As regras de urgência e os dados que as sustentam devem aparecer na justificativa individual.

## 2. Risco de cancelamento

O risco de cancelamento usa exclusivamente as taxas de cancelamento fornecidas pelo negócio para os dias de atraso correspondentes. O modelo consulta a taxa aplicável ao atraso calculado conforme as regras de tratamento de datas.

Não se criam probabilidades, faixas, interpolação ou extrapolação. Se não houver taxa definida para a situação ou quantidade de dias do pedido, o risco é classificado como não determinado e requer análise humana.

A taxa informa o risco conforme a regra do negócio; ela não estabelece causalidade nem determina sozinha a prioridade. A decisão deve considerar também as demais dimensões e os critérios de negócio aplicáveis.

## 3. Impacto financeiro

A avaliação financeira considera, conforme os dados e parâmetros disponíveis:

- valor do pedido;
- custo de reenvio;
- custo de reembolso.

O valor do pedido representa o montante associado à venda. Não deve ser chamado automaticamente de prejuízo, perda evitável ou valor recuperável.

Quando houver alternativas de resolução, os custos informados para cada alternativa são comparados de acordo com as regras do negócio. A comparação deve identificar os componentes usados e a alternativa avaliada, sem presumir recuperação financeira ou atribuir custos que não estejam definidos.

A urgência do pedido e o impacto financeiro da resolução permanecem dimensões distintas. Um pedido urgente não é necessariamente o de maior impacto financeiro, e o maior valor de pedido não implica prioridade financeira ou prejuízo sem uma regra que sustente essa interpretação.

Se faltar um valor ou custo necessário para comparar alternativas, o impacto correspondente fica incompleto e o caso é encaminhado para análise humana.

## 4. Perfil do cliente

O histórico do cliente é informação complementar para contextualizar a decisão:

- histórico de compras;
- receita acumulada;
- contatos anteriores com atendimento.

Essas informações não recebem pesos próprios e não alteram automaticamente as taxas de cancelamento ou a urgência. Seu uso na classificação final depende de regra de negócio explícita. Na ausência dessa regra, são apresentadas como contexto para apoiar a análise humana, sem produzir vantagem ou desvantagem automática.

Dados ausentes ou inválidos devem ser identificados como indisponíveis, nunca convertidos em zero por conveniência.

## 5. Capacidade operacional

A seleção diária respeita a capacidade definida pelo negócio. O conjunto de pedidos encaminhados para tratamento em cada dia não pode exceder esse limite.

A capacidade não muda o risco, a urgência ou o impacto financeiro de um pedido. Ela restringe quantos casos podem ser selecionados depois de aplicadas as regras de classificação. Se houver mais pedidos elegíveis do que vagas, a ordem de seleção deve seguir os critérios de desempate estabelecidos pelo negócio.

Se o negócio não tiver definido como resolver um empate ou como selecionar entre casos igualmente elegíveis, o modelo deve apresentar os casos empatados para decisão humana, sem criar um desempate arbitrário.

## Como as dimensões determinam a classificação final

A classificação final segue esta sequência:

1. Validar os dados necessários e os parâmetros de negócio aplicáveis.
2. Aplicar as regras de situação, data prometida e atraso para determinar a condição operacional.
3. Consultar a taxa de cancelamento do negócio correspondente aos dias de atraso, quando houver taxa aplicável.
4. Avaliar os custos das alternativas de resolução com os valores disponíveis, mantendo essa avaliação separada da urgência.
5. Exibir o perfil do cliente como contexto complementar, aplicando-o à decisão automática somente se houver regra explícita.
6. Aplicar as regras de elegibilidade e seleção do negócio e respeitar a capacidade diária.
7. Encaminhar para análise humana os casos sem informação, parâmetro, regra de desempate ou alternativa suficiente para uma decisão fundamentada.

Não há soma ponderada das cinco dimensões. A ordem e o resultado da classificação decorrem das regras de negócio aplicáveis. Quando essas regras não definirem como comparar dois casos, o modelo não inventa uma ordem.

## Justificativa por pedido

Para cada pedido priorizado, apresentar uma explicação agregável e verificável que indique:

- situação operacional e data prometida consideradas;
- dias de atraso e regra de tratamento aplicada;
- taxa de cancelamento do negócio utilizada, ou indicação de que não há taxa aplicável;
- valores e custos considerados na comparação de alternativas, sem tratar o valor do pedido como prejuízo;
- informação de perfil do cliente utilizada como contexto e a regra que autoriza seu uso decisório;
- regra de elegibilidade, capacidade e eventual critério de desempate aplicados;
- dados ausentes, inválidos ou decisões que exigem análise humana.

Não exibir identificadores ou dados pessoais na justificativa destinada a relatórios agregados. A apresentação individual, quando necessária à operação, deve seguir os controles de acesso e de privacidade aplicáveis.

## Encaminhamento para análise humana

O pedido deve ser sinalizado para revisão humana quando, entre outros casos previstos pelas regras do negócio:

- datas necessárias estiverem ausentes, inválidas ou incompatíveis com a situação do pedido;
- não houver taxa de cancelamento aplicável aos dias de atraso;
- faltarem valor ou custos necessários para comparar alternativas;
- o uso do perfil do cliente puder afetar a decisão, mas não houver regra de negócio que autorize esse uso;
- houver empate sem regra de desempate;
- a decisão exigir exceção ou interpretação não documentada.

O sinalizador deve descrever qual dado, regra ou parâmetro precisa de validação, sem fabricar uma classificação para preencher a lacuna.

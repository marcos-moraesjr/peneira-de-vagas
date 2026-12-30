# Peneira de Vagas — Arquitetura

Fonte de verdade de fluxo, contratos, módulos, config e convenções. Stack e exclusões:
[`TECH_STACK.md`](TECH_STACK.md). Telas: [`DESIGN_BRIEF.md`](DESIGN_BRIEF.md). Escopo, regras de negócio, riscos e o que
ainda falta validar: seções **Regras de negócio**, **Fora de escopo**, **Riscos** e **Validação manual pendente** abaixo.
Endpoint da Gupy e seletores do LinkedIn/Indeed seguem a exploração em DOM real de 14/10/2026 registrada em
[`SCANNERS.md`](SCANNERS.md) (§Plataformas).

## Visão geral

App **local** com front end (React) e API (FastAPI). O front dispara a busca; a API executa, em segundo
plano, as tarefas de cada fonte (LinkedIn e Indeed via navegador real/CDP; Gupy via API JSON), filtra,
deduplica no SQLite e expõe os resultados, que o front exibe. Um usuário, nada sai da máquina além das
requisições às três fontes.

**Pergunta que o produto responde:** *saiu alguma vaga relevante desde a última vez que olhei?*

Premissas: um único usuário na própria máquina (sem login nem nuvem), desktop, pt-BR, vagas no Brasil; a API escuta só em `127.0.0.1`.

Dois riscos centrais guiam as decisões de escopo:

1. **Bloqueio das fontes.** LinkedIn e Indeed detectam automação. A estratégia é o Chrome dedicado do usuário (via CDP) em
   ritmo humano e **falhar explicitamente** quando algo bloquear (CAPTCHA, login, Cloudflare), nunca contornar.
2. **Ruído.** Lista cheia de vaga irrelevante é ignorada. Toda decisão de escopo é julgada por: *isso reduz vaga irrelevante
   ou evita perder vaga relevante?* Se não, fica fora. Consequências: o filtro (palavras-chave, ranking, exclusões, pesos) é a
   peça mais importante; a tela mostra o que é **novo** logo de cara; falha de fonte aparece com destaque, para o silêncio
   nunca ser confundido com "sem vagas".

## Fluxo

```
Front (React/Vite) ──fetch + tipos OpenAPI──▶ API (FastAPI) ──sqlite3──▶ SQLite (.db)
        ▲                                         │
        │  polling do andamento (TanStack Query)  ▼
        └───────────────────────────── serviço de execução (thread)
                                                  │
                  para cada fonte (LinkedIn → Indeed → Gupy), isolada
                  (em sequência; com `[navegador] abas_paralelas = true`, todas ao mesmo tempo, uma aba e uma conexão de banco por fonte):
                  sources/<fonte> ─▶ vagas (formato único) ─▶ filters ─▶ db (dedup)
                         └── falha explícita (SourceError) ─▶ run_sources
```

1. `POST /api/runs` cria a execução (`status=executando`) e dispara o serviço em segundo plano; devolve `202` com o id. Se já há execução em andamento: `409`.
2. O serviço percorre as fontes. Cada uma roda em `try/except` próprio: a falha de uma grava `run_sources` com `status=falha` e motivo, e **segue para a próxima**.
3. A fonte aplica a busca (palavra-chave + últimas 24h), lê a lista e devolve vagas no formato único.
4. **Triagem pela lista** (título e trecho do card): só exclusões, localidade e modalidade descartam. A pontuação **não** corta aqui.
5. Navegador: a página de **detalhe** é aberta para todas as vagas que passaram na triagem e ainda são desconhecidas `(fonte, id_da_vaga)`.
6. `filters` pontua com o detalhe (exclusões, `busca` + `ranking`, limiar) e `db` insere as aprovadas; essas são as **novas** (`visto=0`). Vaga reprovada só no detalhe não é gravada, mas a descrição lida fica em `lidas_detalhe`: nas execuções e nos conjuntos seguintes ela é reavaliada sem reabrir a página (antes: a página era aberta de novo a cada execução).
7. Ao fim, `run_sources` recebe lidas/aprovadas/novas e `runs` vira `concluida`.
8. O front consulta `GET /api/runs/ativa` e o histórico em polling enquanto há busca ativa; ao concluir, recarrega as vagas. Andamento, verificação e Interromper usam a ativa, não a execução de maior id.
9. Cada execução grava a versão do scanner de cada fonte (`scanners.toml`); ao fim, se algum scanner atingiu o limite de falhas de quebra, registra aviso `refazer` no log (a tela mostra o alerta; ver `SCANNERS.md`).
10. **Retomada:** a cada página concluída (detalhes lidos e vagas gravadas) a fonte avisa a **próxima posição** (índice do termo, página) e o serviço a grava em `run_sources.termo_pos`/`pagina_pos`. `POST /api/runs` com `retomar_run_id` reabre **a mesma execução**: as fontes que falharam voltam a `aguardando` (sem o motivo), mantêm `lidas`/`aprovadas`/`novas` e recomeçam dessa posição, com os parâmetros da busca gravados na execução; as fontes `ok` não são tocadas. A retomada busca os termos gravados na execução (`runs.termos`), não as palavras atuais; antes, a posição indexava a lista atual. Termo pulado por erro transitório fica em `run_sources.termos_pulados` com a página, e é refeito antes dos demais, sem mover a posição; antes, a retomada não o refazia. Fonte que terminou `ok` não é retomada, mesmo com termo pulado. Conjunto excluído: `422`. Antes, "Retomar" disparava uma execução nova que reabria todos os termos e páginas desde o início.
11. Ao abrir (`lifespan`): cria/atualiza o esquema (cópia do `.db` antes de mudanças) e marca como `concluida` com falha `interrompida` qualquer execução que ficou `executando` (processo caiu).
12. **Interromper:** o botão envia `POST /api/runs/{id}/cancel`, que acende o evento da execução (`sources/parada.py`) e libera o portão de verificação. As fontes checam entre termos, páginas e vagas; a pausa humana espera no evento, com a mesma duração.
    A fonte interrompida grava `falha`/`interrompida`, com contadores e posição (retomável); as que faltam recebem o mesmo motivo e a sequência para. Aba que não parar em `[navegador] espera_interrupcao_s` é fechada por `/json/close/{targetId}`; o Chrome continua aberto e logado.
    A sequência também para em `cdp_indisponivel`, além de `captcha`, `login` e `http_erro`.
13. **Sequência retomada:** cada execução guarda em `runs.sequencia_pendente` os conjuntos ainda não buscados, limpos quando a seguinte é aberta. A retomada refaz as fontes que falharam e, sem novo bloqueio ou pedido de parada, segue os pendentes, um por execução, com todas as plataformas da execução retomada.
    Conjunto pendente já excluído é ignorado. Antes, a retomada refazia só a execução e os demais conjuntos se perdiam. Com o Chrome fechado, o Retomar do aviso de falha e o dos chips ficam desabilitados.

Navegador: o Chrome dedicado é aberto **pelo usuário** (script de atalho), logado manualmente. A API só
conecta (`connect_over_cdp`); se a porta não responde, a fonte falha com `cdp_indisponivel`. Playwright usa
a API síncrona dentro da thread da execução.

## API

Tudo sob `/api`, JSON, só em `127.0.0.1`. Erros: `422` (entrada inválida), `404`, `409` (execução em andamento).

| Rota | Efeito |
| --- | --- |
| `GET /api/health` | `{status, db}` |
| `POST /api/runs` | inicia a busca; corpo opcional `{fontes, modalidade, janela_dias, conjunto_ids}` (`fontes` nulo/ausente = todas; modalidade e a janela em dias são selecionadas no card de busca da página Vagas; **o estado não vem do corpo**: cada conjunto da sequência busca no próprio estado (`conjuntos.estado`) e, sem estado, usa a config; antes: `localidade` no corpo, um estado único para toda a sequência; `janela_dias` ≥ 1; lista = só essas fontes); `conjunto_ids` = **sequência de buscas**: lista ordenada de conjuntos, uma execução por conjunto (cada uma com a própria linha no histórico), rodadas uma após a outra por uma única thread; ausente/vazia = só o conjunto ativo, que a sequência **não troca**; devolve o id da primeira; as palavras de cada conjunto são lidas quando a sua vez chega; a sequência **para** (sem disparar os conjuntos restantes) se alguma fonte terminar com falha de motivo `captcha`, `login`, `http_erro` ou `cdp_indisponivel` (`MOTIVOS_QUE_ENCERRAM_A_SEQUENCIA` em `run_service`); outras falhas não a interrompem. Entre uma execução e a seguinte a busca continua ocupada: outra largada ou retomada recebe `409`; **`retomar_run_id`** (único campo que vale; só `fontes` pode restringir quais retomar): continua, na mesma execução, as fontes que falharam, da página gravada e com localidade, modalidade, janela e conjunto da execução original (o botão **Retomar de onde parou** envia só isso); devolve o mesmo id; `404` se a execução não existe, `422` se nenhuma fonte pedida falhou ou o conjunto da execução foi excluído; `202 {id}`; `409` se há outra em andamento; `404` se um conjunto não existe; `422` se a lista for vazia, tiver fonte inexistente, filtro inválido, conjunto repetido ou conjunto sem palavra-chave `busca` (validado antes de iniciar) |
| `GET /api/runs?limit=` | histórico (mais recentes primeiro), cada um com o `conjunto` (nome do conjunto ativo na largada; `""` em execuções anteriores ao esquema v13) e suas `fontes`; cada fonte traz `termo_atual`, `total_termos`, `termo` e `progresso` (% = termos concluídos + páginas do termo atual / `max_paginas_por_termo`; `ok` = 100; `null` sem termos gravados), também em `/runs/{id}` e `/runs/ativa` |
| `DELETE /api/runs/{id}` | exclui uma execução (botão **Excluir** da linha, com confirmação) e seus `run_sources`; `200 {removidas: 1}`; `404` se não existe; `409` se ela está em andamento. As vagas são mantidas (`run_id` nulo) |
| `DELETE /api/runs` | limpa o histórico: apaga **todas** as execuções (e seus `run_sources`); `200 {removidas}`; `409` se há execução em andamento. As vagas nunca são apagadas: ficam com `run_id` nulo (antes, execuções que originaram vagas eram preservadas e a limpeza não removia nada se todas tinham originado) |
| `GET /api/runs/ativa` | a busca em andamento (mesmo formato de `/runs/{id}`), qualquer que seja o id, ou `null`; entre um conjunto e outro devolve a execução recém-encerrada como `executando` |
| `GET /api/runs/{id}` | andamento: `status` e, por fonte, `status`, `motivo`, `lidas`, `aprovadas`, `novas` |
| `POST /api/runs/{id}/cancel` | interrompe a busca ativa; `202`; `404` se não existe; `409` se não está em andamento |
| `GET /api/jobs?conjunto_id=&todos_conjuntos=&excluidas=&candidatadas=&visto=&fonte=&q=&local=&modalidade=&max_dias=&min_pontos=&ordenar=&direcao=&limit=&offset=` | vagas **de um conjunto**: `conjunto_id` escolhe o conjunto (inexistente → `404`); omitido, vale o conjunto ativo; `excluidas=true` lista só as excluídas (padrão: só as não excluídas); `candidatadas=true` lista só as candidaturas (a lista comum e as excluídas não as trazem), da mais recente para a mais antiga (`candidatada_em`) quando não há `ordenar`; `todos_conjuntos=true` tira o filtro de conjunto (lista as vagas de todos; prevalece sobre `conjunto_id`); o filtro **Conjunto** da tela Vagas abre em **Todos** (antes abria no conjunto ativo). Cada vaga (cada uma com `localidade`, `cidade`, `estado`, `modalidade`, `palavra_chave` e `publicada_em`; `cidade` e `estado` (sigla UF) são derivados do texto livre da `localidade` por `split_localidade` em `services/localizacao.py`, não são colunas do banco; vazio quando a fonte não informa). `local`: um texto só para cidade, estado ou modalidade; filtra as já encontradas se contiver na cidade, na sigla da UF ou na modalidade (sem acento nem maiúscula); o nome de um estado ("Pernambuco") casa a UF dele; antes eram os parâmetros `cidade` e `estado`; `modalidade` ∈ `remoto`, `hibrido`, `presencial` (outro valor → `422` com valor e esperado); vazio = sem filtro. `POST /api/jobs/mark-seen` aceita os mesmos (`local` e `modalidade`). Sem `ordenar`: ordem padrão (execução mais recente, pontos, id). `ordenar` ∈ `titulo`, `empresa`, `localidade`, `cidade`, `estado`, `modalidade`, `palavra_chave`, `publicada_em`, `encontrada_em`, `fonte`, `pontos`, `candidatada_em`, `excluida_em` (data e hora com minuto; a tela as mostra como `dd/mm/aaaa hh:mm` e ordena pelo cabeçalho nas abas Candidaturas e Excluídas; antes só a data, sem ordenação) e `direcao` ∈ `asc` (padrão) / `desc`; texto compara sem acento nem maiúscula; vagas sem `publicada_em` ficam no fim nas duas direções; desempate por `id` decrescente; valor fora da lista → `422` com valor e esperado. A ordenação é no servidor porque a lista pagina; `visto=false` = novas. `max_dias=N` (inteiro ≥ 1, senão `422`) descarta da listagem as vagas com `publicada_em` anterior a *hoje − N dias* (comparação pela data, com o "agora" da API); **vagas sem `publicada_em` (LinkedIn, Indeed) nunca são descartadas** por esse filtro. `min_pontos=N` (inteiro ≥ 0, senão `422`) lista só as vagas com `pontos >= N`; vazio ou 0 = sem filtro. É filtro de exibição: nada é apagado |
| `PATCH /api/jobs/{id}` | `{visto?: bool, excluida?: bool, candidatada?: bool}` (ao menos um; `422` se nenhum): `excluida` é exclusão **lógica** (botão da linha; a vaga fica no banco, some da lista e de "marcar como vistas", e a deduplicação continua a reconhecendo, então não volta como nova). `candidatada` marca que o usuário se candidatou (botão **✓** da linha): a vaga sai da lista comum e ganha a aba **Candidaturas**, com as mesmas garantias (fica no banco, fora de "marcar como vistas", não volta como nova). `excluida_em` guarda a data/hora (relógio da API) da exclusão (coluna **Exclusão** da aba Excluídas; restaurar ou candidatar a limpa; `null` nas excluídas antes do esquema v16). `candidatada_em` guarda a data/hora (relógio da API) em que a candidatura foi marcada; desfazer a limpa. `excluida` e `candidatada` são excludentes: marcar uma desmarca a outra. `404` se não existe |
| `DELETE /api/jobs?conjunto_id=` | apaga todas as vagas **do conjunto** e o cemitério dele (padrão: o ativo; vistas e novas, sem filtro); `200 {removidas}`; `409` se há execução em andamento. Vaga excluída que reaparecer numa busca volta como nova (a deduplicação consulta a tabela `jobs`); "Limpar execuções" apaga o histórico independentemente das vagas |
| `GET /api/estatisticas?run_id=&conjunto_id=` | contadores por fonte e `total`: de uma execução (`404` se não existe) ou, sem `run_id`, somados de todas (de um conjunto, se `conjunto_id`); contador `null` = execução anterior ao v18; traz `duplicadas`, `execucoes`, `execucoes_sem_dados` |
| `GET /api/descartadas?conjunto_id=&termo=&limit=&offset=` | cemitério (todos os conjuntos se omitido), maior pontuação primeiro: `{items, total, termos}`; `termo` casa uma palavra de exclusão inteira. Aceita `fonte`, `q`, `local`, `max_dias` e `min_pontos` como `GET /api/jobs`, e `ordenar` (`titulo`, `empresa`, `conjunto`, `termos_exclusao`, `descartada_em`, `fonte`, `pontos`) com `direcao` |
| `POST /api/descartadas/{id}/resgatar` | move a vaga para `jobs` como nova (`resgatada=1`) e devolve-a; `GET /api/jobs?resgatadas=true` e `mark-seen` (`resgatadas`) filtram essas vagas (aba **Do cemitério**, fundo laranja nas novas); `404` se não existe; `409` com execução em andamento |
| `POST /api/jobs/mark-seen` | marca como vistas todas as que casam com os filtros do corpo (`fonte`, `q`, `local`, `modalidade`, `max_dias`, `min_pontos`) **no conjunto** de `conjunto_id` (padrão: o ativo), ou em todos com `todos_conjuntos: true` |
| `POST /api/config/restaurar-padroes` | regrava no `config.toml` os valores editáveis do `config.default.toml` (os mesmos de `GET /api/config`; `geoid_linkedin_por_estado`, comentários e demais chaves intactos), passa a valer na hora e devolve o formato do `GET`; durante uma execução → `409`. Palavras-chave, conjuntos e vagas não mudam |
| `POST /api/jobs/recalcular` | reescreve `pontos` das vagas de **todos os conjuntos**, cada um com as palavras (busca + ranking + exclusões) do próprio conjunto e os pesos atuais (antes: só o conjunto ativo), sobre `titulo` e `trecho` gravados (sem rede nem navegador). Só muda a pontuação: nenhuma vaga é apagada nem reprovada pelo `min_score` (excluída por palavra de exclusão fica com 0). Devolve `{atualizadas, total}` (`atualizadas` = quantas tiveram o valor alterado); durante uma execução → `409` |
| `GET /api/keywords?tipo=` | lista palavras-chave da busca (`busca`, viram queries), de ranking (`ranking`, só pontuam) exclusões (`exclusao`) e/ou empresas excluídas (`empresa`) **do conjunto ativo** |
| `POST /api/keywords` | `{termo, tipo}` → `201` (grava no conjunto ativo); `422` se vazio, maior que `keyword_max_length`, acima de `max_termos_busca` (só `busca`; `ranking` não tem teto) ou duplicado **no mesmo grupo do conjunto** (sem acento/caixa; o mesmo termo pode estar em `busca` e em `ranking`) |
| `DELETE /api/keywords/{id}` | remove; `404` se não existe |
| `GET /api/conjuntos` | conjuntos de palavras-chave `[{id, nome, ativo}]`; exatamente um está ativo |
| `GET /api/conjuntos/sequencia` · `PUT /api/conjuntos/sequencia` | ordem **salva** da sequência de buscas: `{conjunto_ids}`; o `PUT` substitui a lista inteira (vazia limpa); `404` se um conjunto não existe, `422` se repetido (nada é gravado); apagar um conjunto o tira da sequência. O front grava a cada mudança (otimista) e a usa como `conjunto_ids` do `POST /api/runs`. Na tela Vagas, clicar no nome de um conjunto da sequência abre o status de cada fonte da execução dele (a mesma `GET /api/runs`; "Ainda não buscado nesta sequência." se não houve execução); cada fonte que falhou ali traz o botão **Retomar de onde parou**, que envia `{retomar_run_id, fontes: [fonte]}` — retoma só ela, na execução daquele conjunto, e fica desabilitado com busca em andamento ou, no LinkedIn/Indeed, com o Chrome dedicado fechado); clicar de novo, ou em outro conjunto, fecha/troca |
| `POST /api/conjuntos` | `{nome}` → `201`; cria um conjunto **vazio e já o ativa**; `422` se vazio, maior que `keyword_max_length` ou duplicado (sem acento/caixa) |
| `PATCH /api/conjuntos/{id}` | `{nome}` → `200` com `{id, nome, ativo}`; troca o nome mantendo palavras e estado ativo; `404` se não existe; `422` se vazio, maior que `keyword_max_length` ou igual (sem acento/caixa) ao nome de **outro** conjunto (mudar só a caixa/acento do próprio nome é permitido) |
| `POST /api/conjuntos/{id}/copiar` | `{nome}` → `201` com `{id, nome, ativo}`; cria um conjunto com **todas as palavras** do original (`busca`, `ranking`, `exclusao` e `empresa`) e já o ativa; o original não muda; `404` se o original não existe; `422` nas mesmas condições de `POST /api/conjuntos` (nome vazio, longo ou repetido) |
| `PUT /api/conjuntos/{id}/estado` | `{estado}` → `200` com `{id, nome, ativo, estado}`; define o estado em que o conjunto busca (um dos 27 da lista oficial; `""` remove a definição); `404` se não existe; `422` se o estado não é da lista. Com estado, a execução do conjunto refaz config e fontes com `[busca] localidades = [estado]` (LinkedIn `location`/`geoId`, Indeed `l` e filtro local); sem estado, vale a config. `GET /api/conjuntos` e as respostas de criar, copiar e renomear trazem `estado` (`""` = sem definição); copiar leva o estado do original |
| `POST /api/conjuntos/{id}/ativar` | torna esse o conjunto ativo → `204`; `404` se não existe |
| `DELETE /api/conjuntos/{id}` | apaga o conjunto e suas palavras → `204`; se era o ativo, ativa o primeiro que sobrar; `404` se não existe; `422` se for o último |
| `GET /api/verificacao` | `{fontes}`: fontes de navegador paradas num bloqueio (CAPTCHA/Cloudflare/login), esperando o usuário concluir a verificação à mão |
| `POST /api/verificacao/{fonte}/confirmar` | botão **Já concluí a verificação**: libera a fonte, que reabre a página que bloqueou e segue a busca de onde parou; `204`; `409` se a fonte não está esperando. |
| `GET /api/browser` · `POST /api/browser/open` | se o Chrome dedicado está aberto (sonda CDP) · abre-o com perfil próprio e porta só local (`ja_aberto` se já estava); 422 se o Chrome não for achado em `chrome_paths` |
| `GET /api/atualizacao` | `{estado, instalada, disponivel, comando}`: há Release mais nova no GitHub? `estado` ∈ `disponivel` (traz as três versões e o `comando`, `peneira atualizar`), `atualizado`, `desenvolvimento` (sem `versao.txt`: nunca consulta), `desligado` (`[atualizacao] verificar = false`: nunca consulta) e `indisponivel` (sem rede, limite de taxa, resposta inesperada: a tela só não mostra o aviso, sem erro). A tela chama uma vez por sessão |
| `GET /api/estatisticas/tempos?run_id=` | tempos por fonte de uma execução (`404` se não existe; sem `run_id`, a última com tempos): mediana, p90, metas, categorias, etapas, vaga a vaga e as 10 mais lentas |
| `GET /api/logs?execucao_id=` | `{arquivo, linhas}`: as últimas `[api] logs_linhas` linhas de `logs/peneira-de-vagas.log` ou, com `execucao_id`, de `logs/execucoes/execucao-<id>.log` (mais recentes por último; `linhas` vazia se o arquivo não existe). A aba **Logs** a chama ao abrir, ao trocar o seletor **Log de** (geral ou uma execução) e no botão **Atualizar** |
| `DELETE /api/logs` | botão **Limpar logs** (com confirmação): esvazia o log geral e apaga os logs de todas as execuções; `{execucoes_removidas}` |
| `GET /api/scanners` | versão e estado (`ok`/`atencao`/`refazer`) de cada scanner; em `refazer`, traz a `instrucao` pronta para o Claude (`SCANNERS.md`) |
| `GET /api/config` | config em vigor: seções `busca` (sem o teto fixo de termos), `filtro`, `limites` (`max_paginas_por_termo`), `ritmo`, `navegador` (só `abas_paralelas`, `max_tentativas_painel` e `intervalo_tentativa_painel_s`), `api` (caminhos, `cdp_url`, `chrome_paths` e URLs das fontes ficam de fora) |
| `PUT /api/config` | corpo = o mesmo formato do `GET` (completo); valida, regrava só esses valores no `config.toml` (comentários e demais chaves intactos) e passa a valer na hora; `422` se inválido (arquivo intacto), `409` se há execução em andamento |

Motivos de falha de fonte (enum): `captcha`, `login`, `cloudflare`, `seletor_nao_encontrado`,
`zero_resultados`, `cdp_indisponivel`, `http_erro`, `interrompida`, `erro_interno`. Status por fonte durante
a execução: `aguardando`, `buscando`, `ok`, `falha` (a resposta também traz `detalhe`, texto técnico do erro).
Os `keywords` são semeados com `[padrao]` **uma única vez** (flag `seeded` na tabela `meta`): apagar tudo
depois não ressemeia.

## Estrutura e saídas

Ajustar aqui ao criar cada diretório.

| Caminho | Conteúdo |
| --- | --- |
| `backend/app/main.py` | `create_app()`: rotas sob `/api`, lifespan, tradução de erros, build estático em `/`; caminho de aba sem arquivo (`/como-usar`, `/busca`, `/vagas`, `/execucoes`, `/config`) devolve o `index.html`, para a URL da aba funcionar ao recarregar; `/api/*` e arquivo com extensão inexistente seguem 404 |
| `backend/app/routes/` | rotas finas: `health`, `runs`, `jobs`, `estatisticas` (inclui o cemitério), `keywords`, `conjuntos`, `config`, `logs` (com `services/logs.py`: `ultimas_linhas`, `ARQUIVO_LOG`) |
| `backend/app/services/` | `run_service` (orquestra uma execução, trava de execução única), `ocupacao` (busca ativa em memória), `jobs` (consulta, marcação e recálculo de pontuação), `keywords` (CRUD no conjunto ativo, normalização, seed), `conjuntos` (criar, copiar, renomear, ativar, remover), `filters` (normalização, pontuação, exclusões), `triagem` (aprovadas e descartes por motivo), `coleta` (grava e conta por fonte; a Gupy não conta páginas abertas), `cemiterio`, `estatisticas`, `tempos` (grava e resume os tempos por etapa), `cache_detalhe` (`lidas_detalhe`) |
| `backend/app/services/runs.py` | consulta de execuções e resultado por fonte |
| `backend/app/sources/` | `verification.py` (`VerificationGate`: espera/confirmação da verificação manual), `gupy.py` (httpx), `browser.py` (`BrowserSource`: fluxo, ritmo, bloqueio), `navigator.py` (`PlaywrightNavigator`, `playwright_session`: CDP e tradução de erros do Playwright), `linkedin.py` e `indeed.py` (adaptadores de site), `registry.py` (`build_sources`: LinkedIn → Indeed → Gupy), `types.py` (`Job`), `errors.py` (`SourceBlocked`, `SourceLayoutChanged`, `SourceEmpty`, `SourceUnavailable`, `BrowserClosed`, `PageReadError`) |
| `backend/app/schemas.py` | contratos Pydantic de toda a API |
| `backend/app/errors.py` | `DomainError` (422), `NotFound` (404), `Conflict` (409) |
| `backend/app/db.py` | `sqlite3`: conexão, esquema versionado (`schema_version`), inserção com dedup, consultas |
| `backend/app/config.py` | carrega e valida `config.toml` em objeto tipado; `load_settings(path, root, app_root, defaults)`: com `defaults` (o `config.toml` que vem com o app), seções e chaves que o arquivo do usuário não tem são completadas em memória (o arquivo dele não é reescrito), para que uma versão nova do app com chaves novas não quebre o config copiado na instalação; limite: `PUT /api/config` só grava chaves que já existem no arquivo. Caminhos: caminhos de dados partem de `root` (padrão: raiz do projeto) e `frontend_dist` de `app_root` (padrão: `root`) |
| `backend/app/launcher.py` | comando `peneira` (distribuição para o usuário comum): `default_home` (`%LOCALAPPDATA%\PeneiraDeVagas`), `prepare_home` (copia o `config.toml` padrão só se faltar, nunca sobrescreve), `run` (sobe a API em `127.0.0.1` na porta de `[geral] porta` e abre o navegador depois que o servidor responde; se a porta já está em uso, só abre o navegador na instância existente). Banco, logs, backups, config e perfil do Chrome ficam na pasta do usuário, fora do app, e sobrevivem a atualizações. Em desenvolvimento nada muda (`uvicorn` com a raiz do projeto) |
| `backend/app/deps.py` | dependências injetáveis: `get_settings`, `get_connection`, `get_now` |
| `backend/config.toml` | parâmetros de busca, filtro, limites e pausas (sem segredos) |
| `backend/config.default.toml` | padrões iniciais que vêm com o app (mesmas seções e chaves do `config.toml`, garantido por teste); é a fonte de `POST /api/config/restaurar-padroes`. Ao mudar um padrão do `config.toml` que deva valer para todos, mude aqui também |
| `backend/scanners.toml` | manifesto de versões dos scanners (versão, data da exploração, autor, referência); regras em `SCANNERS.md` |
| `backend/app/services/atualizacao.py` · `routes/atualizacao.py` | `app_version` (lê `versao.txt`, gravado pelo build; ausente em desenvolvimento), `fetch_latest_tag` (`GET https://api.github.com/repos/<repositorio>/releases/latest`, só a tag; sem cookies, token nem dado do usuário) e `check` (compara numericamente `X.Y.Z`; erro de rede/HTTP/JSON vira `indisponivel`). **Única chamada a terceiro além das três fontes**, aprovada pelo usuário em 2026-10-15; desligável por `[atualizacao] verificar` |
| `backend/app/services/scanners.py` · `routes/scanners.py` | `load_manifest`, `evaluate` (estado de cada scanner) e a rota `/api/scanners` |
| `backend/scripts/export_openapi.py` | grava o OpenAPI em `frontend/src/api/openapi.json`; `npm run gen:api` gera `schema.d.ts` |
| `scripts/chrome-dedicado.ps1` | alternativa manual ao botão: abre o Chrome dedicado (porta 9222 só em localhost, perfil `data/chrome-profile/`) |
| `scripts/build-release.ps1 -Versao X.Y.Z` | gera `release/peneira.zip` (não versionado) com `versao.txt` (a versão que o app compara com a última Release): Python embutido (mesma versão do `.venv`, de python.org) + dependências sem `pytest` em `lib/` + `backend/` sem testes + `frontend/dist`. O `python*._pth` lista `..` e `..\lib` (no Python embutido o `sys.path` vem só dele) |
| `scripts/release/` | `peneira.cmd` (comando do usuário: `peneira` sobe a interface; `peneira atualizar` roda o `install.ps1` da `main` (troca só o app; falha com aviso se o programa está aberto); `peneira desinstalar` remove o app) e `uninstall.ps1` (tira o app e o PATH; **nunca apaga os dados**). Vão para a raiz do zip |
| `scripts/install.ps1` | `irm …/scripts/install.ps1 \| iex`: baixa `releases/latest/download/peneira.zip` do repositório `marcos-moraesjr/peneira-de-vagas`, extrai em `%LOCALAPPDATA%\PeneiraDeVagas\app` (substitui só o app) e põe essa pasta no PATH do usuário (registro direto, sem expandir `%VAR%`; sem administrador). Variáveis só para teste: `PENEIRA_ZIP` (zip local), `PENEIRA_NO_PATH=1`. Layout instalado: `app/` (python, lib, backend, frontend/dist, peneira.cmd) e, ao lado, os dados: `config.toml`, `data/`, `logs/`, `backups/` |
| `backend/app/services/chrome.py` · `routes/browser.py` | `is_open`, `find_chrome`, `open_chrome`: sonda, descoberta e abertura do Chrome dedicado; `cdp_url` só aceita 127.0.0.1/localhost (validado na config) |
| `backend/tests/` | pytest, um `test_<módulo>.py` por módulo; `conftest.py`: SQLite temporário, `Settings` e "agora" injetados; `samples/` (JSON/HTML salvos, sem dados pessoais) |
| `frontend/src/api/` | `client.ts` (`apiGet` tipado + `apiSend`), `hooks.ts`; `schema.d.ts` e `openapi.json` gerados e versionados |
| `frontend/src/features/` | `vagas` (controles de execução, plataformas, estado, Chrome, lista paginada por números de página (`Pagination`: `limit` e `offset` da API), filtros e sequência de conjuntos em card quadrado à direita do card de busca (ordem salva no servidor; seletor **Adicionar à sequência**, lista ordenada em que cada item se **arrasta** para reordenar (HTML5 nativo, sem biblioteca), com subir, descer e remover como alternativa por botão; vazia busca só o ativo), seletor de conjuntos (com a opção **Todos**, que tira o filtro de conjunto; nela "Excluir todas as vagas" fica desabilitado); durante a execução, o status por fonte (`RunStatus`) aparece em uma faixa com borda alinhada ao grupo dos botões de marcar/excluir vagas, usando cores semânticas por estado), `configuracoes` (parâmetros ajustáveis; salvamento automático: ao sair do campo, ao marcar a opção e ao soltar o controle deslizante), `estatisticas` (indicadores, gráficos de barras em CSS e tabela por fonte), `cemiterio` (aba própria, tabela no padrão de Buscar vagas), `execucoes` (histórico em tabela ordenável pelo cabeçalho, detalhe por fonte em card ao clicar, botão de excluir na linha, e config), `como-usar` (aba Como usar, passos e tabela de problemas gerados de `lib/failures.ts`), `logs` (aba Logs: fim do log da aplicação, erros e avisos em destaque, botão Atualizar), `vagas/BuscaPage` (aba Parâmetros de busca, com palavras-chave e exclusões) |
| `frontend/src/components/` | componentes comuns (`Tabs`, `ErrorBox`, `SourceBadge`, `ConjuntosPanel` com tabela para ativar, editar e excluir conjuntos, botões de uso uniformes e exclusão no padrão vermelho `buttonDanger`, e formulário para criar vazio ou copiar um conjunto existente, `ui.ts` com classes Tailwind compartilhadas) |
| `frontend/public/`, `frontend/src/index.css` | ícone da marca Peneira de Vagas e tokens de identidade (variáveis `--pn-*`, temas claro e escuro via `data-theme`, escolhido pelo botão da barra (`ThemeToggle`, salvo em `localStorage` `peneira-de-vagas-tema`, com leitura do nome legado) ou, sem escolha, pelo `prefers-color-scheme` em `index.html`; mapeadas no `@theme` do Tailwind; fonte única Noto Sans empacotada (`@fontsource/noto-sans`, pesos 400–700; a do Indeed), com a pilha do sistema como reserva) |
| `frontend/dist/` | build estático (gerado, não versionado) |
| `scripts/chrome-dedicado.*` | abre o Chrome dedicado (perfil e porta CDP) |
| `data/chrome-profile/` | perfil do Chrome dedicado (não versionado) |
| `data/peneira-de-vagas.db` | banco SQLite (não versionado; na primeira abertura, uma instalação existente é copiada de `data/jobscanner.db`) |
| `logs/` | log da aplicação (`peneira-de-vagas.log`) e, em `logs/execucoes/`, um log por execução (`execucao-<id>.log`, sincronizado com o histórico: some ao excluir a execução, limpar o histórico ou limpar os logs); não versionado |

Durante a execucao, `RunStatus` fica na mesma linha do grupo de acoes de marcar e excluir vagas, com borda propria e cores semanticas por estado.

## Contrato das fontes

Cada `sources/<fonte>.py` expõe `fetch(config, ...) -> list[Job]`. `Job`:

| Campo | Tipo | Observação |
| --- | --- | --- |
| `id` | `str` | identificador estável da vaga **na fonte** |
| `titulo` | `str` | |
| `empresa` | `str` | vazio permitido |
| `link` | `str` | URL canônica, sem parâmetros de rastreio |
| `trecho` | `str` | descrição ou resumo disponível (lista; detalhe, se aberto) |
| `fonte` | `str` | `linkedin`, `indeed` ou `gupy` |
| `palavra_chave` | `str` | primeira palavra-chave do conjunto ativo cuja busca devolveu a vaga (`BrowserSource`/`GupySource` a gravam ao juntar os termos; vaga achada por vários termos fica com o primeiro); `""` em vagas gravadas antes do esquema v7 |
| `localidade` | `str` | vazio permitido. Gupy: `city, state`; LinkedIn: legenda do card (local e modalidade); Indeed: `[data-testid="text-location"]` |
| `publicada_em` | `str \| None` | data de publicação em ISO 8601. Gupy: `publishedDate`. **LinkedIn: lida no painel de detalhe** (`p:has(> span > strong)`, texto relativo "há 8 horas" convertido para ISO por `parse_relative_date`; mês = 30 dias, ano = 365). Sem data em nenhum seletor, `find_published_line` procura no texto da página uma linha (separada por quebra de linha, "·" ou "|") que seja inteira a data, sem depender de classe CSS. **Indeed: sempre `None`**; a resposta do painel da lista capturada em 15/10/2026 traz `datePublished: null`, e o scanner não abre `/viewjob` somente para obter `datePosted`. |

Cada fonte expõe também `name` e `enrich(jobs) -> list[Job]` (abre o detalhe; na Gupy é identidade).
Falhas são exceções de `sources/errors.py` (com `motivo` e `detalhe`), nunca lista vazia disfarçada. **Zero
resultados** é decidido pelo serviço de execução (`SourceEmpty`, regra de negócio 8); a fonte de navegador devolve `[]`
quando a página traz o aviso de "nenhum resultado" e levanta `SourceLayoutChanged` quando não há cards **nem**
o aviso. Exceção inesperada vira `erro_interno` sem derrubar as demais fontes.

O `PlaywrightNavigator` traduz os erros do Playwright: leitura que falha vira `PageReadError` (pula a vaga no
detalhe; pula o termo na busca) e aba ou Chrome fechado vira `BrowserClosed` (`cdp_indisponivel`, encerra a fonte).
Erro fora do laço das fontes encerra a execução, com as fontes pendentes em `erro_interno`. Os contadores são
gravados a cada página concluída e em qualquer saída da fonte.

LinkedIn e Indeed compartilham `sources/browser.py` (`BrowserSource`: paginação, rolagem, pausas, detecção de
bloqueio, detalhe), extraído porque há dois casos reais; cada site fornece um adaptador (`LinkedInSite`,
`IndeedSite`: URL de busca, `classify`, JS de extração, seletores de detalhe, `to_job`). O navegador real é
isolado em `PlaywrightNavigator`, o que permite testar o fluxo com um navegador simulado.

**Tempos por etapa:** cada fonte tem um `Cronometro` (`sources/cronometro.py`). `services/run_service.py` mede
`filtrar_gravar` e grava (`services/tempos.py`) a cada vaga, a cada página e ao fim da fonte. Etapas:
`conexao`, `abrir_busca`, `pausa_pagina`, `ler_cards`, `abrir_painel` (painel ou link), `pausa_ritmo`,
`espera_retentativa`, `ler_descricao`, `ler_data`, `filtrar_gravar`; na Gupy, `requisicao`. A espera da
verificação manual não é medida.

**Resumo dos tempos** (`services/tempos.py`):
- Vaga aberta é a que tem etapa além de `filtrar_gravar`; o tempo dela soma todas as suas etapas.
- O p90 usa o posto mais próximo.
- Categorias: espera do site (`conexao`, `abrir_busca`, `abrir_painel`, `requisicao`), pausa de ritmo
  (`pausa_pagina`, `pausa_ritmo`), processamento (`ler_*`, `filtrar_gravar`) e falha.
- Conta como falha a `espera_retentativa` e toda etapa com resultado diferente de `ok`.
- A duração da fonte soma os trechos; o tempo parado antes de uma retomada não conta.
- A tela **Estatísticas** tem as sub-abas **Geral** e **Execução**. A segunda exibe este resumo, sem recalcular, uma fonte por vez (seletor **Fonte**).

### Gupy

- `GET https://portal.gupy.io/api/job-search/jobs?jobName=&limit=&offset=` (+ `workplaceType` se a modalidade
  estiver na config), observado ao paginar o portal; **não documentado**, tratado como instável. `limit=50`
  funcionou (máximo não testado).
- Resposta: `data[]` (`id`, `name`, `description`, `careerPageName`, `city`, `state`, `workplaceType`,
  `publishedDate`, `jobUrl`…) e `pagination.total`. Campo ausente → `SourceLayoutChanged`; HTTP ≠ 200
  (inclusive 403) → `SourceUnavailable`/`http_erro`, **sem cabeçalhos para disfarçar o cliente**.
- A API devolve tudo que casa com o termo, inclusive vagas antigas (2022…). O adaptador aplica localmente
  `[busca] janela_dias` sobre `publishedDate` antes da deduplicação: vagas anteriores a *agora − janela* saem;
  as sem data continuam, pois o campo pode ser omitido pela API.
- `jobUrl` leva um token em base64: usado como link, sem interpretar (a query string é removida).

### LinkedIn e Indeed

- URL de busca montada da config: `keywords`/`q`, recência (`f_TPR=r86400` / `fromage=1`) e `start` para paginar.
  **Localidade e modalidade não vão na busca** (nem `location`/`l`, nem `f_WT`, nem `workplaceType` da Gupy): as
  plataformas as tratam de formas diferentes (ou nem filtram). Uma busca por palavra-chave; o limite `max_paginas_por_termo` vale
  para **cada palavra-chave** em cada fonte: abre no máximo N páginas de resultados (a quantidade de vagas por página é a do site; a paginação também para antes se a página vier vazia ou só repetir vagas que o próprio termo já viu; vaga achada por dois termos fica com o primeiro). Antes: teto de vagas (`max_vagas_lista`, da fonte inteira; depois `max_vagas_por_termo`, por termo), substituído por páginas. Antes ainda: uma busca por palavra-chave **e por localidade**, `f_WT` no LinkedIn e uma busca por modalidade na Gupy.
- **Filtro local de localidade e modalidade** (`services/localizacao.py`, igual para todas as fontes, aplicado na lista e de
  novo após o detalhe): `Job.localidade` e `Job.modalidade` (`remoto`/`hibrido`/`presencial`, ou `""`) vêm do card: LinkedIn
  da legenda ("(Presencial)"), Indeed da localidade e dos itens do card, Gupy de `workplaceType`. Localidade: a vaga passa se
  casar com alguma entrada de `[busca] localidades`: entrada de cidade (`"Campinas, SP"`) casa a cidade (e a UF, se a vaga a
  informar); entrada só de estado (`"Minas Gerais"` ou `"MG"`) casa pela UF da vaga (nome do estado ou sigla). Modalidade:
  precisa estar em `[busca] modalidade`. **Desconhecido** (localidade vazia, só "Brasil", vaga remota, vaga de estado sem UF
  no texto, modalidade não informada) segue `[filtro] aceitar_desconhecido`. Limitações: o texto da localidade é livre
  (cidade chamada como o estado, como "São Paulo", casa também o estado) e a modalidade do Indeed é só por palavras do card.
- **LinkedIn lê card a card** (`lazy_cards`): o `div[componentkey^="job-card-component-ref-"]` já traz o ID, mas título e empresa
  só aparecem depois de rolar até ele (7–11 cards renderizados ao carregar, de 25). Card sem título é
  descartado e **nunca gravado**, para a vaga não deixar de ser avaliada depois. Indeed lê tudo de uma vez.
- **Busca e detalhe são intercalados por página**: após ler e triar uma página, LinkedIn e Indeed abrem os detalhes
  elegíveis imediatamente na mesma aba antes de buscar a próxima página. Assim a execução não passa toda a janela
  inicial apenas rolando resultados; o detalhe continua limitado às vagas novas que passaram na triagem local.
- Seletores observados: LinkedIn `a[href*="/jobs/view/"] strong` (título), `.artdeco-entity-lockup__subtitle`
  (empresa), `.artdeco-entity-lockup__caption` (local); Indeed `a[data-jk]` (ID e título em
  `span[title]`), `[data-testid="company-name"]`, `[data-testid="text-location"]` (local), itens `li` do card (trecho). Classes com hash não são usadas.
- "Anunciada novamente há N horas" no LinkedIn = vaga repostada; quem decide se é nova é o SQLite.
- O banner de cookies do Indeed não bloqueia a leitura; escolha uma opção uma vez, à mão, no Chrome dedicado.
- Pausas variáveis entre ações (e curtas ao rolar); uma aba por vez. Antes de fechar a última aba do Chrome dedicado a fonte abre outra, para o Chrome não encerrar entre um conjunto e o seguinte. Entre cliques em vagas vale um intervalo sorteado, que já conta o carregamento do painel (antes: a pausa começava com o painel pronto). Cada vaga e cada página registram o tempo gasto no log.
- Tela de login, CAPTCHA/verificação, página Cloudflare ou seletor ausente → exceção da fonte; **sem retentativa de contorno**. Um `goto` abortado pelo navegador (`ERR_ABORTED`) é repetido até `[navegador] max_tentativas_abertura` (padrão 3). A abertura do painel da vaga é repetida até `[navegador] max_tentativas_painel` (padrão 3), com as pausas humanas configuradas; ao atingir o limite, falha como `seletor_nao_encontrado` (fonte sem reserva, Indeed) ou abre a URL da vaga (LinkedIn). Depois de abrir uma URL, a aba saiu da lista: as vagas seguintes da mesma página vão direto à URL, sem tentar o painel (antes: cada uma esgotava as tentativas e os intervalos). A retomada manual executa apenas as fontes que falharam; ao reler a listagem, a deduplicação não reabre os detalhes das vagas já gravadas. `ERR_HTTP_RESPONSE_CODE_FAILURE` é encerrado de imediato e o detalhe registra o status HTTP recebido, quando o Chromium o expõe. **Tolerância por termo**: timeout, 5xx e `ERR_ABORTED` esgotado em um termo pulam só esse termo (refeito se a fonte for retomada) e a busca segue com o próximo; `[navegador] max_falhas_termo_seguidas` falhas seguidas, ou nenhuma vaga achada com termo pulado, encerram a fonte. HTTP 401/403/429 (`SourceRateLimited`) encerra a fonte na hora, sem repetir e sem pular para outro termo (regra do AI_GUIDELINES §5). Em qualquer falha, `lidas`/`aprovadas`/`novas` do que já foi gravado ficam na linha da fonte. Antes: o primeiro erro de abertura encerrava a fonte e zerava os contadores. **Tolerância por vaga**: se o painel/detalhe de uma vaga não abre (após `max_tentativas_painel`), só ela é pulada (não é gravada e volta na próxima execução); `[navegador] max_falhas_detalhe_seguidas` falhas seguidas, ou nenhuma vaga detalhada, falham a fonte como `seletor_nao_encontrado`. Antes: uma vaga isolada encerrava a fonte. No LinkedIn, a página pública deslogada (linhas "Cadastre-se agora"/"Join now", sem redirecionar) também é `login` (antes: caía em `seletor_nao_encontrado`).
- Falhas de abertura registram no detalhe da fonte a plataforma, a etapa (`busca`/`detalhe`), a URL, o número de tentativas e o erro original do Playwright; o front exibe esse detalhe no botão **Ver detalhes**.
- **Bloqueio: a fonte espera o usuário** (`VerificationGate`, `[navegador] espera_verificacao_s`). A aba fica aberta, a tela mostra o aviso com o botão **Já concluí a verificação** e, ao confirmar, a fonte reabre a página que bloqueou e segue de onde parou (o que já foi lido é mantido). Se a reabertura falhar (o site ainda redireciona após a verificação e o `goto` é abortado), aplica `[navegador] max_tentativas_abertura` após as pausas; atingido o limite, `http_erro`. Antes: a primeira falha na reabertura encerrava a fonte. Se o bloqueio persistir, volta a esperar; sem confirmação no prazo, ou sem portão, vale o comportamento abaixo. Antes: o bloqueio encerrava a fonte na hora. Nada é resolvido ou contornado pelo programa.
- **Bloqueio (`SourceBlocked`) sem confirmação mantém a aba aberta** no Chrome dedicado, para o usuário concluir a verificação à
  mão; a próxima execução abre uma aba nova (antes: a aba era sempre fechada). Outros erros e o sucesso continuam
  fechando a aba. A aba deixada aberta é responsabilidade do usuário fechar.

## Filtro

Palavras-chave e exclusões vêm da tabela `keywords`, **só do conjunto ativo** (tabela `conjuntos`; antes eram uma lista única global), lidas **no início de cada execução** (edição vale na
busca seguinte). Há três grupos: `busca` (query), `ranking` (só pontua; não gera consulta) e `exclusao`. Cada palavra-chave `busca` gera uma consulta por fonte (mais termos = mais páginas lidas,
limitadas por `max_paginas_por_termo` em cada termo); só os primeiros `max_termos_busca` termos do conjunto vão às fontes (conjunto maior que o teto é cortado na execução); o filtro local pontua com `busca` **+** `ranking` (um termo nos dois grupos conta uma vez). Antes: uma lista só (`busca`) servia à query e à pontuação.

1. **Normalização**: minúsculas, sem acento (`unicodedata`), espaços colapsados.
2. **Exclusões**: a vaga é descartada (vai para o cemitério, regra 12) se título ou trecho têm ao menos `min_palavras_exclusao` termos excluídos diferentes. Com `pontos_resgate > 0`, ela é considerada mesmo assim ao atingir esses pontos; a exclusão só é decidida no detalhe, então essas vagas também são abertas. Antes: um termo sempre descartava. **Empresas excluídas** (`empresa`): o nome casa por palavras inteiras e seguidas; a vaga vai para o cemitério (`empresa: <nome>`) já no card e `pontos_resgate` não a salva. Antes: não havia filtro por empresa. **Recalcular pontuação** move para Excluídas (`excluida=1`, restaurável) as vagas já gravadas dessas empresas, menos as candidaturas; a resposta traz `excluidas`. Antes: só mudava pontos.
3. **Pontuação**: `peso_titulo` por palavra-chave no título + `peso_descricao` no trecho (cada termo conta uma vez).
4. **Limiar**: aprovada se `pontos >= min_score`.

Casamento: um termo casa quando **todas as suas palavras** aparecem no texto, **em qualquer ordem e ignorando plural/gênero** (`engenheira`/`engenheiros` ≡ `engenheiro`, sem stemming além disso: `engenharia` não casa `engenheiro`)
(assim "Engenheiro Mecânico" casa "Engenheira Mecânica" e "Mecânico — Engenheiro de Projetos").
Qualquer exclusão (mesmo critério) em título **ou** trecho descarta.
Fluxo no serviço (`services/coleta.py` e `services/triagem.py`): descarta primeiro as já conhecidas (antes: vinham depois da triagem); tria a lista (localidade, modalidade e exclusões, nessa ordem; sem pontuação; antes a pontuação também cortava aqui, e palavras só presentes na descrição eram perdidas) → abre o detalhe de **todas** as novas triadas, avalia com a pontuação completa e grava só as aprovadas; `aprovadas` em `run_sources` = já gravadas + aprovadas no detalhe (sem teto; o limite é `max_paginas_por_termo` por palavra-chave e por fonte. Antes: até `max_paginas_detalhe` = 15, e as demais ficavam sem descrição e sem data)
→ **reavalia com a descrição completa** (uma exclusão que só aparece no detalhe descarta a vaga) → grava.

## Dados

### Modelo

SQLite via `sqlite3`, `PRAGMA foreign_keys=ON`; esquema versionado em `schema_version`. Cópia do `.db`
antes de qualquer mudança de esquema.

| Tabela | Colunas | Restrições |
| --- | --- | --- |
| `jobs` | `id` PK, `fonte`, `id_da_vaga`, `titulo`, `empresa`, `link`, `trecho`, `pontos`, `run_id` FK (anulável, `ON DELETE SET NULL`; esquema v5), `encontrada_em`, `localidade` (`''` se a fonte não informa), `publicada_em` (NULL se não informa), `modalidade` (`remoto`/`hibrido`/`presencial` ou `''` se a fonte não informa; esquema v6), `palavra_chave` (`''` se desconhecida; esquema v7), `visto` (0/1), `resgatada` (0/1; esquema v18: veio do cemitério, pelo botão Resgatar ou por `pontos_resgate` na busca; pontua ignorando exclusões), `excluida` (0/1, `DEFAULT 0`; esquema v10: exclusão lógica pelo botão da linha), `excluida_em` (texto, nulo; esquema v16: data/hora da exclusão), `candidatada` (0/1, `DEFAULT 0`; esquema v11: candidatura marcada pelo botão ✓ da linha), `candidatada_em` (texto ISO, NULL se não candidatada; esquema v12: data da candidatura), `conjunto_id` FK (`ON DELETE CASCADE`; esquema v9) | `UNIQUE(conjunto_id, fonte, id_da_vaga)` (antes `UNIQUE(fonte, id_da_vaga)`): **uma linha por conjunto**, com pontuação e `visto` próprios; a migração 9 atrela as vagas existentes ao primeiro conjunto; excluir o conjunto exclui as vagas dele |
| `conjuntos` (esquema v4) | `id` PK, `nome`, `nome_normalizado` (único), `ativo` (0/1), `criada_em`, `estado` (`''` = sem estado; esquema v17) | índice único parcial: no máximo um `ativo=1`; a migração cria o conjunto `Padrão` (ativo) |
| `keywords` | `id` PK, `termo`, `termo_normalizado`, `tipo` (`busca`/`ranking`/`exclusao`/`empresa`; `empresa` desde o esquema v23), `criada_em`, `conjunto_id` FK (`ON DELETE CASCADE`) | `UNIQUE(conjunto_id, termo_normalizado, tipo)` (antes `UNIQUE(termo_normalizado, tipo)`); a migração 4 move as palavras existentes para o `Padrão`; a migração 8 adiciona `ranking` e **apaga as palavras `busca` existentes** (exclusões e vagas ficam; cópia do `.db` em `backups/` antes) |
| `sequencia_conjuntos` (esquema v14) | `posicao` PK, `conjunto_id` FK único (`ON DELETE CASCADE`) | ordem salva da sequência de buscas |
| `runs` | `id` PK, `inicio`, `fim`, `status` (`executando`/`concluida`), `conjunto` (nome do conjunto ativo ao iniciar, cópia que sobrevive a renomear/apagar; `""` nas antigas; esquema v13), `conjunto_id`, `localidade` (estado do conjunto na largada; NULL = sem estado), `modalidade`, `janela_dias` (parâmetros da busca, para a retomada; NULL = valor da config / execuções antigas; esquema v15), `duplicadas` (marcadas ao fim; NULL nas antigas; v18), `sequencia_pendente` (lista JSON de ids de conjuntos; NULL = nada a seguir; v19), `termos` (lista JSON dos termos buscados; NULL nas antigas: a retomada usa as palavras atuais; v20) | |
| `run_sources` | `run_id` FK, `fonte`, `status` (`aguardando`/`buscando`/`ok`/`falha`), `motivo`, `detalhe`, `lidas`, `aprovadas`, `novas`, `scanner_versao` (versão do scanner usada; esquema v2), `termo_pos`/`pagina_pos` (próxima posição a abrir, base 0, `DEFAULT 0`; esquema v15), `termos_pulados` (JSON `[[índice, página]]`, refeitos na retomada; v20), `abertas`, `ja_conhecidas`, `excluidas_palavra`, `excluidas_local`, `excluidas_modalidade`, `abaixo_pontos` (NULL nas antigas; v18) | `PRIMARY KEY(run_id, fonte)` |
| `lidas_detalhe` (esquema v21) | `fonte`, `id_da_vaga`, `trecho`, `publicada_em`, `lida_em` | `PRIMARY KEY(fonte, id_da_vaga)`; sem conjunto; só descrições lidas na página; apagadas após `dias_cache_descricao` |
| `tempos_execucao` (esquema v22) | `run_id` FK (`CASCADE`), `fonte`, `id_da_vaga` (NULL fora de uma vaga), `etapa`, `inicio_ms` (desde o começo da execução ou da retomada), `duracao_ms`, `resultado` (`ok`/`nova_tentativa`/`falha`) | índice `(run_id, fonte)` |
| `descartadas` (esquema v18) | dados da vaga, `termos_exclusao`, `pontos`, `parcial` (1 = só título e trecho do card), `conjunto_id` FK (`CASCADE`), `run_id` FK (`SET NULL`), `descartada_em` | `UNIQUE(conjunto_id, fonte, id_da_vaga)` |

Datas em ISO 8601 (UTC); o front formata em pt-BR com `Intl`. "Agora" é injetado, não lido no meio da regra.

## Configuração

Todo valor que ajusta comportamento mora aqui, nunca como literal (`CODE_QUALITY.md` §5). `config.toml` lido
por `backend/app/config.py` (`tomllib`) e editável pela aba Configurações **só** nas seções `busca`, `filtro`, `limites`,
`ritmo`, `api` e, de `navegador`, apenas `abas_paralelas`, `max_tentativas_painel` e `intervalo_tentativa_painel_s` (`PUT /api/config`; escrita em `services/config_edit.py`, sem biblioteca: troca só o valor da linha; chave que o `config.toml` do usuário ainda não tem é acrescentada ao fim da seção).
Antes: `janela_dias`, `trecho_max_chars`, pesos e `poll_interval_ms` não tinham limite; agora exigem `> 0` (pesos, `min_score` e pausas, `>= 0`); caminhos relativos partem da raiz do projeto. Host e porta são
argumentos do `uvicorn` (`127.0.0.1` por padrão; abrir para a rede é decisão registrada no TECH_STACK).

| Parâmetro | Default | Efeito |
| --- | --- | --- |
| `[geral] db_path` | `data/peneira-de-vagas.db` | arquivo SQLite (a pasta é criada se faltar; o banco com nome anterior é copiado automaticamente uma única vez) |
| `[geral] frontend_dist` | `frontend/dist` | build estático servido pela API em `/` |
| `[geral] log_dir` | `logs` | pasta do log |
| `[geral] porta` | `8100` | porta da interface/API usada pelo comando `peneira` (sempre `127.0.0.1`); em desenvolvimento a porta segue sendo a do comando `uvicorn`. Chave obrigatória: um `config.toml` antigo sem ela falha com "sem as chaves ['porta']" (adicione a linha) |
| `[padrao] palavras_chave` | `["Engenheiro Mecânico"]` | seed da tabela `keywords` (tipo `busca`, conjunto ativo), aplicado **uma única vez** (flag `seeded`); depois disso, a lista vive no SQLite e é editada pelo front |
| `[padrao] exclusoes` | `[]` | seed das exclusões, mesma regra |
| `[busca] keyword_max_length` | `80` | proteção técnica fixa para o tamanho máximo de um termo; não é exposta nem alterável pela API de configuração |
| `[busca] max_termos_busca` | `6` | máximo fixo de palavras-chave `busca` por conjunto (cada termo gera uma consulta por fonte; consultas demais levam a bloqueio); `422` ao exceder, exclusões não contam. Não é exposto nem alterável pela API de configuração; a aba **Parâmetros de busca** informa o teto. |
| `[busca] localidades` / `modalidade` | `[]` / `[]` | configuração legada de cidades/estados e modalidades. O estado vem do **conjunto** (tela Parâmetros de busca) e a modalidade da barra da página **Vagas**, por execução; `services/search_query.py` traduz o estado para `location` (LinkedIn) e `l` (Indeed), e a modalidade para `f_WT` no LinkedIn e `workplaceType` na Gupy. O Indeed não recebe parâmetro de modalidade observado; o filtro local comum continua como fallback. A Gupy não possui parâmetro de localidade observado. |
| `[filtro] aceitar_desconhecido` | `true` | vaga sem localidade/modalidade informada (ou só "Brasil", ou remota) passa pelo filtro de local e modalidade; `false` descarta. Só no `config.toml` (não aparece na tela) |
| `[busca] janela_dias` | `3` | filtro de recência da própria busca. A aba **Buscar vagas** permite definir a janela (em dias) para cada execução; o valor da config é o padrão inicial |
| `[busca] ordenar_por_data` | `true` | `true` = LinkedIn (`sortBy=DD`) e Indeed (`sort=date`) listam as mais recentes primeiro, para o corte de `max_paginas_por_termo` não perder vagas novas; `false` = relevância (padrão das plataformas). Antes: sempre relevância |
| `[busca] localidade_padrao_linkedin` | `"Brasil"` | enviada como `location` ao LinkedIn quando nenhuma localidade é escolhida. Antes: sem `location`, o LinkedIn buscava na cidade do perfil/IP (ex.: Campinas) |
| `[busca] geoid_padrao_linkedin` | `"106057199"` | `geoId` do Brasil, enviado junto quando nenhuma localidade é escolhida. `/jobs/search/` redireciona para `/jobs/search-results/`, que descarta `location` e `sortBy` e só mantém `geoId` |
| `[busca.geoid_linkedin_por_estado]` | 27 estados | `geoId` enviado ao LinkedIn quando um estado é escolhido. Estado sem código usa `geoid_padrao_linkedin` e gera aviso no log. Antes: o estado ia só como `location`, descartado pelo site |
| `[filtro] peso_titulo` / `peso_descricao` | `3` / `1` | pontos por termo no título e no trecho |
| `[filtro] min_score` | `5` | pontuação mínima para aprovar |
| `[filtro] min_palavras_exclusao` | `1` | termos excluídos diferentes para rejeitar |
| `[filtro] pontos_resgate` | `0` | pontos que salvam vaga excluída; `0` = desligado |
| `[limites] max_paginas_por_termo` | `3` | páginas de resultados abertas por palavra-chave e por fonte (LinkedIn 25 vagas/página, Indeed 10, Gupy 50; máximo de páginas por fonte = `max_termos_busca` × este valor); editável na tela Configurações (controle deslizante, 1–10). Antes: `max_vagas_lista` (teto de vagas da fonte inteira, 300) |
| `[filtro] trecho_max_chars` | `5000` | tamanho máximo do trecho/descrição guardado |
| `[ritmo] rolagem_min_s` / `rolagem_max_s` | `0.25` / `0.7` | pausa ao rolar a lista card a card (LinkedIn) |
| `[ritmo] pausa_min_s` / `pausa_max_s` | `2.5` / `5.0` | pausa aleatória entre ações no navegador |
| `[limites] dias_cache_descricao` | `30` | dias em que a descrição já lida é reavaliada sem reabrir a página; só no `config.toml`; `> 0` |
| `[ritmo] pausa_detalhe_min_s` / `pausa_detalhe_max_s` | `1.0` / `1.5` | intervalo entre um clique em vaga e o próximo (LinkedIn/Indeed), descontados o carregamento do painel, a leitura e a gravação; a espera fica antes do próximo clique ou página (antes, logo após o painel abrir). Só no `config.toml` (não aparece na tela Configurações); `min <= max` e `min >= 0` |
| `[geral] backup_dir` | `backups` | cópia do `.db` antes de migrar o esquema |
| `[linkedin]` / `[indeed]` `base_url`, `page_size` | URL de busca e passo de paginação (`start`) | |
| `[navegador] cdp_url` | `http://127.0.0.1:9222` | endereço do Chrome dedicado (só `localhost`) |
| `[navegador] timeout_s` | `30` | espera máxima por página/elemento |
| `[navegador] espera_verificacao_s` | `600` | tempo que a fonte espera o usuário concluir a verificação e confirmar; esgotado (ou sem confirmar), falha como antes. Antes: o bloqueio encerrava a fonte na hora |
| `[navegador] espera_interrupcao_s` | `10` | após Interromper, tempo para a fonte parar sozinha; esgotado, só a aba do projeto é fechada |
| `[navegador] max_tentativas_abertura` | `3` | número de tentativas de abertura para `ERR_ABORTED`; atingido o limite, registra `http_erro` na fonte e a execução continua com as demais |
| `[navegador] max_tentativas_painel` | `3` | número de tentativas de clique no painel de detalhe (no LinkedIn, até o painel ser o da vaga clicada, cada uma limitada por `timeout_s`) antes de usar o link da vaga ou registrar `seletor_nao_encontrado`; editável na tela Configurações |
| `[navegador] intervalo_tentativa_painel_s` | `15` | espera, em segundos, entre uma tentativa e outra de abrir o painel da vaga (só entre tentativas, não depois da última); `>= 0`. Editável na tela Configurações junto de `max_tentativas_painel`. Antes: a espera era a pausa de rolagem (0,25–0,7 s) |
| `[navegador] max_falhas_detalhe_seguidas` | `3` | vagas seguidas cujo painel pode não abrir (a vaga é pulada) antes de a fonte falhar como `seletor_nao_encontrado` |
| `[navegador] max_falhas_termo_seguidas` | `2` | termos seguidos que podem falhar por erro transitório (timeout, 5xx, abertura abortada) sendo pulados; ao atingir o limite a fonte falha com `http_erro`. Não vale para 401/403/429 |
| `[navegador] abas_paralelas` | `true` | `true`: as fontes rodam ao mesmo tempo, uma aba por plataforma, cada uma em janela própria (aba em segundo plano quase para); cada aba mantém as próprias pausas. O Chrome dedicado abre com `--disable-backgrounding-occluded-windows`. Janela minimizada continua lenta. Antes: abas na mesma janela |
| `[navegador] probe_timeout_s` / `chrome_paths` | `1.5` / caminhos do Chrome (Windows, Linux, macOS) | espera ao sondar o CDP; onde procurar o Chrome para o botão "Abrir Chrome dedicado" (o primeiro que existir) |
| `[geral] chrome_profile_dir` | `data/chrome-profile` | perfil do Chrome dedicado (nunca o pessoal) |
| `[api] jobs_page_size` | `20` | tamanho padrão da página de vagas |
| `[api] runs_history_limit` | `30` | execuções devolvidas por padrão no histórico |
| `[api] poll_interval_ms` | `100` | intervalo do polling do front (exposto em `GET /api/config`) |
| `[api] meta_mediana_s` / `meta_p90_s` | `5` / `7` | meta de tempo por vaga aberta (`> 0`); só no `config.toml` |
| `[api] logs_linhas` | `500` | quantas linhas finais do log a aba **Logs** recebe (`> 0`); só no `config.toml` (não aparece na tela Configurações) |
| `[atualizacao] verificar` / `repositorio` / `timeout_s` | `true` / `marcos-moraesjr/peneira-de-vagas` / `5` | consulta da última Release (aviso na tela Vagas); `repositorio` precisa ser `dono/nome`; `false` desliga a consulta |
| `[versionamento] falhas_consecutivas` / `max_idade_dias` | `2` / `90` | falhas de quebra seguidas (na versão atual) que mandam refazer o scanner; idade que pede atenção |
| `[versionamento] motivos_de_quebra` | `seletor_nao_encontrado`, `zero_resultados`, `http_erro` | motivos que contam como scanner quebrado (bloqueios não contam) |
| `[gupy] base_url`, `page_size`, `timeout_s` | `portal.gupy.io/api/job-search/jobs`, `50`, `20` | endpoint (parâmetros `jobName`, `limit`, `offset`, `workplaceType`), página e timeout. A Gupy não tem filtro remoto de recência nem de localidade; o adaptador filtra localmente por `publishedDate` e `[busca] janela_dias` |

Os valores `(a definir)` dependem das decisões em aberto de `TECH_STACK.md` (Pendências de decisão). Parâmetro novo é registrado aqui
na mesma sessão.

## Regras de negócio

1. **Vaga nova = ausente do SQLite no conjunto**, não "publicada nas últimas X horas". Execução perdida é compensada na seguinte.
2. **Vista × não vista:** a vaga nasce `visto=0` ("nova" na tela) e só muda por ação do usuário (vista, excluída, candidatada).
3. **Formato único das fontes:** o filtro e o banco não conhecem a origem (ver **Contrato das fontes**).
4. **Filtro em duas passadas:** primeiro a própria busca da fonte (palavra-chave e janela de recência); depois o filtro local sobre título e trecho.
5. **Pontuação:** acerto no título pesa mais que na descrição; qualquer exclusão descarta a vaga, mesmo com pontuação alta. Pesos e limiar ficam na config.
6. **Só vagas aprovadas são gravadas** em `jobs`; as descartadas só contam em `run_sources` e, se barradas por palavra, vão para o cemitério (regra 12).
7. **Detalhe só se passar:** a página ou o painel da vaga só é aberto quando título/trecho passa no filtro; a leitura é limitada por `[limites] max_paginas_por_termo`.
8. **Falha explícita por fonte:** CAPTCHA, login inesperado, seletor quebrado, **zero resultados** ou Chrome inacessível encerram *aquela fonte*, ficam registrados em `runs` e não interrompem as demais.
9. **Uma execução por vez:** pedir outra durante uma em andamento é rejeitado (`409`).
10. **Sem contorno de bloqueio e ritmo humano:** pausas variáveis, uma aba por plataforma (paralelismo só com `[navegador] abas_paralelas`).
11. **Duplicadas ao fim da execução** (`services/duplicadas.py`): vagas com título e empresa iguais (normalizados) são a mesma vaga, em qualquer fonte e em **qualquer conjunto**. A primeira gravada fica; as do conjunto da execução que repetem uma já exibida (em espera, excluída ou candidatada) recebem `excluida=1` (aba **Excluídas**, restauráveis). Antes: só dentro do conjunto da execução; vaga já analisada em outro conjunto voltava como nova.
12. **Cemitério** (`services/cemiterio.py`): vaga desconhecida que passa em localidade e modalidade e cai só por palavra de exclusão é guardada em `descartadas`, fora de `jobs`. A descartada na lista é pontuada só com título e trecho (`parcial`), sem abrir página. Resgatada volta como nova, mantém os pontos no recálculo e não retorna ao cemitério; a regra 11 continua valendo para ela. Antes: descartadas não eram gravadas. Vaga salva por `pontos_resgate` é gravada com `resgatada=1` (antes `0`; as já gravadas continuam `0`).

Alterar uma delas: registrar aqui o **antes e o depois** e abrir entrada em `LESSONS.md`
se for mudança de comportamento.

## Fora de escopo

Fora, explicitamente: notificação externa (Telegram etc.), login e multiusuário, candidatura automática, resolução de CAPTCHA,
proxies, classificação por IA/embeddings, outras fontes (Catho, InfoJobs, Glassdoor…), APIs de agregadores, leitura de alertas
por e-mail, execução em nuvem/Docker e gráficos.

Ideias para depois, **ordenadas pelo que o uso real indicar** (hipótese, não compromisso):

1. Agendamento automático da busca (agendador interno ou do SO chamando `POST /api/runs`; exige aprovação de stack; ver `TECH_STACK.md`, Pendências de decisão).
2. Ajuste fino do filtro (sinônimos, pesos por campo); fuzzy/embeddings só com falso positivo **medido**.
3. Notificação (por exemplo, Telegram ou do sistema), se o agendamento entrar.
4. Execução em VPS (avaliar bloqueio por IP de datacenter).

## Riscos

| Risco | Impacto | Mitigação |
| --- | --- | --- |
| Restrição da conta no LinkedIn por automação | Alto | Risco aceito conscientemente; ritmo humano, volume baixo, perfil dedicado, parar ao primeiro aviso. |
| Cloudflare/CAPTCHA no Indeed | Médio | Falha da fonte, visível no front; sem contorno. |
| Mudança de seletor ou de endpoint (Gupy não documentada) | Alto | Falha explícita; amostras salvas nos testes para localizar a quebra; scanner versionado (`SCANNERS.md`). |
| Chrome dedicado fechado na hora da busca | Médio | Falha `cdp_indisponivel` com instrução na tela. |
| Filtro gera falso positivo/negativo | Médio | Ajuste de palavras-chave/exclusões na tela e dos pesos no `config.toml`; registrar casos reais em `LESSONS.md`. |
| Sem agendamento, o usuário esquece de buscar | Médio | Medir no uso real; agendar é a primeira ideia da lista acima. |
| API exposta na rede sem autenticação | Médio | Escutar só em `127.0.0.1`; abrir exige decisão registrada. |

## Validação manual pendente

Só o usuário pode confirmar (execução real, fora dos testes automatizados):

- **Sequência de conjuntos**: com só as abas da busca abertas, o Chrome dedicado continua aberto na troca de conjunto.
- **Interromper**: parar no meio de uma sequência, inclusive na espera de verificação; o Chrome continua aberto e logado, sem execução presa. O fechamento de aba travada via CDP só foi testado com dublês.
- **Retomar um conjunto antigo** no meio de uma sequência: o andamento aparece e os conjuntos restantes são buscados.
- **Estatísticas e cemitério** (`frontend/src/features/estatisticas/` e `cemiterio/`; conferir também o visual nos dois temas): contadores de uma busca real conferem com o log, o cemitério recebe as barradas por palavra e **Resgatar** devolve a vaga à lista.
- **Estatísticas > Execução** (nos dois temas): cartões, barras, pontos e mais lentas de uma busca real conferem com o log; a aba atualiza durante a busca.
- **Indeed, login na 2ª página**: numa medição real, sem login feito à mão, a fonte falhou com `login` em `start=10`.

- Uma execução real nas três fontes retorna vagas, com o Chrome dedicado logado.
- **Retomar de onde parou** numa falha real do LinkedIn/Indeed: a fonte reabre a página em que parou (log da execução mostra a primeira URL aberta) e os contadores somam. Só o usuário executa o navegador real.
- A Gupy responder a `httpx` fora do navegador (se der 403, parar e reavaliar), o efeito real de `fromage=1` no Indeed, a paginação por `start=` nos dois sites, o comportamento em perfil sem login e a falha provocada (Chrome fechado).
- `ordenar_por_data`: numa busca real, o LinkedIn (`sortBy=DD`) e o Indeed (`sort=date`) mostram "Ordenar por: data" e as vagas mais novas primeiro.
- Indeed (scanner 1.13.1): numa busca real, a descrição salva não começa com CSS (`@layer htmlContent`); com a janela do Chrome dedicado estreita (≤ ~700 px), as vagas seguem sem "Não abriu o painel" (cada vaga custa um `/viewjob`, risco de Cloudflare: manter a janela larga).
- Painel do LinkedIn (scanner 1.12.1): numa busca real, no máximo um bloco "nova tentativa" por página no log.
- `localidade_padrao_linkedin` e `geoid_padrao_linkedin`: busca real sem estado escolhido mostra "Brasil" no LinkedIn, não a cidade do perfil, inclusive nas páginas seguintes.
- `geoid_linkedin_por_estado`: busca real com estado escolhido mostra o estado no LinkedIn, não a cidade do perfil.
- Distribuição: o `irm … | iex` com o PATH real e `peneira` num terminal novo; `peneira atualizar` e o aviso de versão nova; `peneira desinstalar`; antivírus/SmartScreen em outra máquina.

**Critério de sucesso do produto:** usar por **14 dias seguidos**, buscando ao menos uma vez por dia útil, com nenhuma vaga
duplicada, nenhuma falha silenciosa e vagas relevantes aparecendo antes de o usuário as achar sozinho. Durante o uso, registrar
cada atrito (vaga irrelevante, vaga relevante perdida, falha recorrente de fonte, esquecer de buscar), ajustar palavras-chave e
`config.toml` e registrar em `LESSONS.md` o que for erro real. O resultado decide o que entra depois (incluindo o agendamento).

## Desvios do plano original

- Porta **8100** na API e no README (a 8000 estava em uso por outro app); `Python 3.14` no ambiente de desenvolvimento.
- Tailwind 4.1.11 no lugar da 4.0.0 (falha de build); `threading` no lugar de `BackgroundTasks`.
- A Gupy não tem filtro remoto de localidade nem de recência; o adaptador filtra localmente.
- Fonte **Google** criada e depois removida a pedido do usuário (ver `LESSONS.md`).
- Extras pedidos pelo usuário fora do plano inicial (conjuntos de palavras-chave, versionamento dos scanners, abas em paralelo, identidade visual, exclusão e candidatura por vaga, distribuição pelo comando `peneira`) estão descritos nas seções de API, configuração e fluxo, em `SCANNERS.md` e no `README.md`.

## Uso programático

Comandos de execução e testes: [README](../README.md).

## Convenções

- **Identidade da vaga**: sempre o par `(fonte, id_da_vaga)`; link nunca é chave.
- **Datas**: ISO 8601 em UTC no banco e na API; "agora" injetado, nunca lido no meio da regra.
- **Texto**: normalização só no `filters`; fontes devolvem o texto original.
- **Logging**: módulo `logging` da stdlib; sem cookies nem conteúdo de página nas mensagens.
- **Erros**: exceção própria por causa (`sources/errors.py`); a mensagem traz valor ofensor e esperado.
- **Camadas**: rota → serviço → fonte/banco (`CODE_QUALITY.md` §4); rota não contém regra; serviço não conhece HTTP.
- **Frontend** não repete regra de negócio: exibe e envia. Tipos gerados do OpenAPI. Estado do servidor no TanStack Query; UI local em `useState`.
- **Segurança**: API e porta CDP só em `127.0.0.1`; perfil do Chrome dedicado.

Testes e dependências: [CODE_QUALITY.md](CODE_QUALITY.md) §1 e [TECH_STACK.md](TECH_STACK.md).

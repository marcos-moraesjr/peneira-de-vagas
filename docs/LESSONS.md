# LESSONS.md — Erros e Lições

Registro de erros reais, armadilhas e remoções de feature. Começa vazio: cada entrada nasce de algo que
aconteceu no projeto. Não registre refactors nem ajustes sem impacto lógico.

## Quando registrar

- Vaga duplicada, vaga relevante perdida ou vagas irrelevantes em massa.
- Mudança de comportamento de regra (filtro, pontuação, deduplicação, falha explícita).
- Mudança de seletor, de endpoint ou de resposta de uma fonte (LinkedIn, Indeed, Gupy).
- Bloqueio, CAPTCHA, restrição de conta ou limitação de taxa — o que disparou e o que mudou.
- Falha de dados: banco, migração, perda de histórico de execuções.
- Falha estrutural ou erro relevante de integração (CDP, execução em segundo plano, front × API).
- **Remoção de feature** — sempre.

## Formato

Uma entrada por problema, em ordem cronológica dentro de cada seção, com data (AAAA-MM-DD):

```
### <título curto> (AAAA-MM-DD)
- **Contexto**: onde e quando apareceu.
- **Causa raiz**: o que de fato estava errado.
- **Impacto**: o que quebrou ou distorceu (com números quando houver).
- **Correção**: o que foi feito (commit/versão).
- **Risco futuro**: como o erro pode voltar e o que checar.
```

**Remoção de feature** — use este formato no lugar:

```
### Remoção: <feature> (AAAA-MM-DD)
- **Como funcionava**: lógica suficiente para recriá-la.
- **Parâmetros removidos**: chaves de config, colunas, módulos.
- **Motivo**: por que saiu.
```

## Seções

Crie conforme a necessidade; sugestão inicial:

1. Filtro e deduplicação
2. Fontes (seletores, endpoints, bloqueios)
3. Dados e migrações
4. Remoções de feature
5. Armadilhas técnicas (CDP, execução em segundo plano, polling)

## Regras

- Se a entrada alterar o comportamento do sistema, atualize o `ARCHITECTURE.md` na mesma sessão.
- Se uma regra de prevenção ficar clara, ela vai para o `CODE_QUALITY.md`; aqui fica só o caso real que a
  originou.
- Não duplique o que o `ARCHITECTURE.md` já descreve: registre o erro, não o mecanismo atual.
- Nunca cole cookies ou dados pessoais em uma entrada.

---

## Entradas

### Janela nova não achada no modo paralelo (2026-12-28)
- **Contexto**: LinkedIn e Indeed falhavam com `Timeout 30000ms exceeded while waiting for event "page"`.
- **Causa raiz** (inferida do código, reproduzida com falso): o evento chegava durante a consulta das outras abas, fora da lista já copiada.
- **Impacto**: as duas fontes sem nenhuma vaga.
- **Correção**: `_pagina_do_alvo` relê `context.pages` e só espera o evento sem aba por consultar.
- **Risco futuro**: evento do Playwright síncrono pode chegar em qualquer chamada; conferir o estado antes de esperar.

### Fontes paralelas quase paravam na aba de segundo plano (2026-12-27)
- **Contexto**: com `abas_paralelas`, LinkedIn levou 98 s para abrir e 79 s nos cards (normal: ~5 s e ~1 s); Indeed, 71 s.
- **Causa raiz** (inferida do log): as abas dividiam uma janela, e o Chrome não renderiza aba oculta.
- **Impacto**: busca paralela parecia travada.
- **Correção**: uma janela por fonte e Chrome com `--disable-backgrounding-occluded-windows`.
- **Risco futuro**: janela minimizada ainda para de renderizar; confirmar os tempos numa execução real.

### Chrome dedicado encerrava na troca de conjunto (2026-12-27)
- **Contexto**: em sequência de conjuntos, o segundo falhava com `ECONNREFUSED 127.0.0.1:9222`.
- **Causa raiz** (inferida do log e do código): cada fonte fechava a própria aba; fechar a última encerra o Chrome.
- **Impacto**: conjuntos seguintes sem LinkedIn e Indeed, e sequência encerrada.
- **Correção**: `keep_chrome_open` abre outra aba antes de fechar a última, sob trava entre as fontes paralelas.
- **Risco futuro**: todo fechamento de aba passa por `keep_chrome_open`.

### Paginação do termo parava em vagas de outro termo (2026-12-27)
- **Contexto**: o usuário notou que o Indeed encerrava rápido; na execução das 20:52, termos pararam antes do limite de páginas.
- **Causa raiz**: a parada contava como repetida a vaga já achada por outro termo, contra a regra do ARCHITECTURE.md.
- **Impacto**: com termos parecidos, páginas seguintes com vagas novas podiam não ser lidas (LinkedIn e Indeed). Sem número: o log não registrava cards nem motivo.
- **Correção**: só vagas do próprio termo encerram a paginação; log por página e motivo da parada; scanners `linkedin` 1.18.0 e `indeed` 1.20.0.
- **Risco futuro**: mais páginas abertas, até `max_paginas_por_termo`; observar 429 e o `motivo=` no log.

### LinkedIn: HTTP 429 na página 2 após rajada de cliques de detalhe (2026-10-15)
- **Contexto**: três execuções seguidas (14:18, 14:30, 15:20) falharam ao abrir `start=25` do termo "Engenheiro Mecânico" com HTTP 429, sempre depois de a página 1 abrir normalmente.
- **Causa raiz** (inferida do código e dos logs): depois de abrir cada painel de vaga a fonte esperava só a pausa de rolagem (0,25–0,7 s). Cada clique gera requisições internas do site; até 25 cliques em poucos segundos precediam a navegação da página 2, que recebia o 429.
- **Impacto**: a fonte encerrava com `http_erro` e os demais termos não rodavam.
- **Correção**: pausa própria `[ritmo] pausa_detalhe_min_s`/`pausa_detalhe_max_s` (3–6 s) depois de cada painel aberto; scanners `linkedin` 1.9.2 e `indeed` 1.11.2.
- **Risco futuro**: o limite do LinkedIn não é público; se o 429 persistir, aumentar essa pausa ou reduzir `max_paginas_por_termo`. Esperar e repetir após o 429 continua proibido.

### Indeed: cards-isca invisíveis quebravam a abertura do painel (2026-10-15)
- **Contexto**: execução real do Indeed falhou com "Não abriu o painel da vaga … após 3 tentativa(s)" (`seletor_nao_encontrado`), em vagas que existiam na listagem.
- **Causa raiz**: a listagem traz `div.job_seen_beacon` falsos (caixa 0×0, `data-jk` inventado, link `/viewjob`, título copiado de outra vaga; mudam a cada carga). O extrator os coletava; o clique neles navegava para `/viewjob`, os cards reais saíam do DOM e o painel da vaga seguinte nunca abria. Efeito colateral: abrir `/viewjob` é o que já havia gerado bloqueio Cloudflare. Além disso, `#jobDescriptionText` já não existe no painel (a descrição está em `.simple-job-description-html`).
- **Impacto**: a fonte encerrava a execução na primeira vaga depois de uma isca; a descrição completa não era lida.
- **Correção**: scanner `indeed` 1.10.2: só cards com área visível; `.simple-job-description-html` primeiro nos seletores do detalhe. Validado numa carga real (15 vagas abertas, 1 isca excluída). Lição: a contagem "16 no DOM, 15 no texto" da exploração já indicava a isca; divergência assim deve ser explicada antes de seguir.
- **Risco futuro**: o Indeed pode trocar a técnica da isca (por exemplo, posicionar fora da tela em vez de 0×0) ou renomear o contêiner da descrição; a falha explícita continua pedindo nova exploração.

### Indeed: descrição no painel, sem abrir a vaga individual (2026-10-15)
- **Antes:** o scanner abria `/viewjob?jk=…` para cada vaga nova, para ler a descrição e o JSON-LD `datePosted`.
- **Depois:** clica no título do card pelo `data-jk` e lê a descrição completa no painel `DESKTOP_EMBEDDED` da listagem. Se o painel não abrir, falha como mudança de seletor; não há fallback para a URL individual.
- **Motivo:** a captura real da listagem confirmou `autoOpenTwoPaneViewjobResponse.sanitizedJobDescription`. A resposta do painel tem `datePublished: null`, então `publicada_em` deixa de ser coletada; a recência permanece sob `fromage` e deduplicação.
- **Risco futuro:** o Indeed pode mudar o comportamento do título ou os seletores do painel; o teste cobre o clique por `data-jk`, e a falha explícita pede nova exploração em vez de navegar silenciosamente.

### `ERR_HTTP_RESPONSE_CODE_FAILURE` na paginação do LinkedIn (2026-10-15)
- **Contexto**: depois da primeira página, a abertura de `start=25` falhou com `net::ERR_HTTP_RESPONSE_CODE_FAILURE` e a fonte encerrou após uma única tentativa.
- **Causa raiz**: `ERR_HTTP_RESPONSE_CODE_FAILURE` é a forma como o Chromium informa que a navegação recebeu uma resposta HTTP malsucedida; o código anterior descartava o status (por exemplo, 403, 429 ou 5xx), que é a causa acionável.
- **Impacto**: o detalhe mostrava apenas um erro genérico e levava à tentativa equivocada de tratar qualquer resposta HTTP como transitória.
- **Correção**: a abertura captura o status da resposta principal e o inclui no detalhe da falha. A fonte não repete `ERR_HTTP_RESPONSE_CODE_FAILURE`, pois 4xx/429 podem ser login, bloqueio ou limitação de taxa; só `ERR_ABORTED` mantém as tentativas configuradas.
- **Risco futuro**: se o Chromium não emitir a resposta antes de falhar, o status continuará ausente; nesse caso o detalhe preserva o erro original e a execução real do usuário é necessária para diagnosticar a infraestrutura da plataforma.

### Primeiro erro de abertura encerrava a fonte inteira (2026-10-15)
- **Contexto**: no LinkedIn, a abertura de `start=25` do termo "Engenheiro Mecânico" recebeu HTTP 429 e a fonte falhou, perdendo os demais termos e os contadores do que já havia sido gravado.
- **Causa raiz**: qualquer `SourceUnavailable` subia direto até a execução, sem distinguir erro transitório de limitação de taxa; o parcial lido não era contado.
- **Impacto**: um timeout isolado cancelava os termos restantes; a linha da fonte mostrava 0 vagas mesmo com vagas já gravadas.
- **Correção**: erro transitório pula só o termo (até `max_falhas_termo_seguidas` seguidas); 401/403/429 vira `SourceRateLimited` e encerra a fonte sem retentativa, conforme a regra de não contornar limitação de taxa; os contadores parciais são gravados na falha.
- **Risco futuro**: o 429 em si só diminui com ritmo mais lento (`pausa_*`, `max_paginas_por_termo`), decisão do usuário; esperar e repetir seria insistir numa fonte que pediu para parar.

### Uma vaga com painel que não abre derrubava o Indeed inteiro (2026-10-15)
- **Contexto**: "Não abriu o painel da vaga 5d2a882098ab92fc em indeed após 3 tentativa(s)" encerrou a fonte, apesar de as demais vagas abrirem.
- **Causa raiz**: `SourceLayoutChanged` de uma única vaga subia direto; não havia distinção entre seletor quebrado (todas falham) e vaga isolada (removida, lenta, isca).
- **Correção**: a vaga é pulada e a próxima segue; `max_falhas_detalhe_seguidas` falhas seguidas, ou zero vagas detalhadas, mantêm a falha de seletor.
- **Risco futuro**: pular esconde vagas persistentemente problemáticas; o aviso fica no log e a vaga volta na próxima execução.

### `ERR_ABORTED` sem contexto suficiente no Indeed (2026-10-15)
- **Contexto**: a abertura de uma vaga do Indeed falhou em `page.goto` com `net::ERR_ABORTED`; a tela mostrava apenas uma mensagem técnica curta.
- **Causa raiz**: o Playwright interrompeu a navegação durante a espera por `domcontentloaded`; o erro original não trazia a etapa nem o limite de tentativas no detalhe apresentado ao usuário.
- **Impacto**: ficou difícil distinguir falha na busca de falha no detalhe e diagnosticar se o limite de tentativas havia sido atingido.
- **Correção**: o detalhe agora informa fonte, etapa, URL, tentativas realizadas/limite e erro original; o botão **Ver detalhes** continua exibindo a mensagem completa sem expor dados da sessão.
- **Risco futuro**: `ERR_ABORTED` pode continuar sendo causado por redirecionamento, login ou bloqueio externo; verificar o detalhe e o log antes de alterar seletores.

### Indeed: painel "não abriu" por link ausente, não por lentidão (2026-10-15)
- **Contexto**: o erro "Não abriu o painel da vaga … após 3 tentativa(s)" voltava de forma intermitente no Indeed, que no mais funcionava.
- **Causa raiz** (hipótese inferida do código, não confirmada em log): o script de abertura só devolve `false` quando o `a[data-jk]` da vaga não está no DOM; as 3 tentativas ficavam separadas só pela pausa de rolagem (0,25–0,7 s), curta demais se a lista é redesenhada pelo site.
- **Correção**: espera de `[navegador] intervalo_tentativa_painel_s` (15 s) entre tentativas; tentativas e intervalo editáveis na tela Configurações; scanners `linkedin` 1.9.3 e `indeed` 1.11.3.
- **Risco futuro**: se o erro persistir mesmo com 15 s, a causa não é timing (ids trocados, bloqueio, layout); olhar o log "vaga … pulada" antes de aumentar tentativas.

### Detalhes só depois de toda a paginação (2026-10-15)
- **Contexto**: execução real do LinkedIn e do Indeed; o navegador passava vários minutos rolando resultados sem abrir uma vaga.
- **Causa raiz**: `BrowserSource.search` precisava concluir todas as palavras-chave e páginas antes de o serviço chamar `enrich`.
- **Impacto**: a descrição completa só começava a ser coletada depois de toda a rolagem; execuções longas pareciam travadas e podiam ser interrompidas antes do detalhe.
- **Correção**: scanners LinkedIn `1.8.2` e Indeed `1.9.2` intercalam triagem, detalhe e paginação, mantendo uma aba por fonte e sem abrir detalhes rejeitados.
- **Risco futuro**: se o fluxo voltar a separar `search` e `enrich`, o sintoma reaparece; manter teste que verifica a ordem página → detalhe → próxima página.

### LinkedIn: cada vaga esgotava as tentativas do painel após o fallback (2026-12-02)
- **Contexto**: execução real de 02/12; o log mostra "Painel da vaga X não abriu; nova tentativa 2/3 e 3/3" para toda vaga do LinkedIn (262 avisos).
- **Causa raiz** (inferida do código e do log): esgotado o painel, o fallback faz `goto` na URL da vaga e a aba sai da lista; nas vagas seguintes o card não existe mais.
- **Impacto**: ~27 s por vaga, dos quais ~20 s em intervalos entre tentativas inúteis.
- **Correção**: scanner `linkedin` 1.12.1: depois de navegar para uma vaga, as seguintes do lote vão direto ao link, sem tentar o painel.
- **Risco futuro**: a primeira falha do painel em cada página continua sem causa conhecida; investigar só com execução real autorizada.

### Remoção: refazer a documentação das plataformas (2026-10-16)
- **Como funcionava**: painel na aba Execuções (select "Plataforma" + botão "Gerar instrução para refazer a documentação") que chamava
  `GET /api/scanners/instrucao?fonte=`; o backend montava um texto para colar no Claude Code pedindo para repetir a busca com as
  palavras-chave cadastradas, registrar URL, seletores, paginação, filtro de data e formato da resposta em `docs/SCANNERS.md`
  (verificado × não verificado), listar divergências com os adaptadores sem alterar código, e repetia as regras de segurança. Há botão para copiar.
- **Parâmetros removidos**: rota `/api/scanners/instrucao`, `scanners.documentation_instruction` e `DOC_INSTRUCTION`, schema `InstructionOut`,
  componente `DocumentationPanel`, hook `useDocumentationInstruction`. A `instrucao` por scanner em `GET /api/scanners` (estado "refazer") continua.
- **Motivo**: decisão do usuário; o recurso era pouco útil. A documentação segue sendo refeita pelo fluxo normal de scanner quebrado.

### Remoção: card "Configuração em vigor" da aba Execuções (2026-10-16)
- **Como funcionava**: a aba Execuções exibia, somente leitura, localidades, modalidade, janela padrão, pesos título/descrição,
  pontuação mínima, páginas por palavra-chave e pausa entre ações (lidos de `GET /api/config`), com a nota "Para alterar,
  edite config.toml".
- **Parâmetros removidos**: componente `ConfigView` e o uso de `useConfig` em `ExecucoesPage`; a rota `GET /api/config`
  continua (usada por outras telas).
- **Motivo**: decisão do usuário; o card repetia valores do `config.toml` sem ação possível e ocupava a tela.

### Remoção: copiar perfil do Chrome pessoal (2026-10-14)
- **Como funcionava**: botão "Copiar perfil" na aba Vagas (`GET /api/browser/profiles`, `POST /api/browser/profile/copy`).
  `chrome_profile.py` lia o `Local State` do Chrome pessoal, copiava a pasta do perfil escolhido (ignorando caches) para
  `chrome-profile.tmp`, trocava pelo `chrome-profile/` no fim (o antigo ia para `backups/`) e gravava o marcador
  `peneira-de-vagas-profile.json`; o Chrome dedicado abria com `--profile-directory=<pasta copiada>`. A tela mostrava um alerta
  enquanto nenhum perfil fora copiado.
- **Parâmetros removidos**: `[navegador] chrome_user_data_dirs` e `copy_ignore`; módulo `services/chrome_profile.py`;
  schemas `ProfileOut`, `ProfilesOut`, `CopyProfileIn`, `CopyProfileOut`; componente `ProfileCopy`, hooks `useProfiles`
  e `useCopyProfile`.
- **Motivo**: decisão do usuário, ao pensar em tornar o projeto comercial. A cópia podia não manter o login (cookies presos
  à instalação do Chrome) e levava cookies e sessões do perfil pessoal para outra pasta. O Chrome dedicado agora sempre
  nasce vazio e o login é à mão.

### "Limpar execuções" não removia nada (2026-10-14)
- **Contexto**: aba Execuções. O botão não tinha efeito visível.
- **Causa raiz**: `jobs.run_id` era `NOT NULL` com FK, então a limpeza preservava toda execução que originou vagas; com todas as execuções tendo originado vagas, `removidas=0`.
- **Impacto**: histórico impossível de limpar enquanto as vagas existissem (6 execuções no caso real).
- **Correção**: esquema v5 (`jobs.run_id` anulável, `ON DELETE SET NULL`, cópia do `.db` antes da migração); a limpeza apaga todas as execuções e as vagas ficam sem execução de origem. Regra anterior registrada no ARCHITECTURE.
- **Risco futuro**: vaga com `run_id` nulo perde o critério de ordenação por execução (`run_id DESC`); a ordem padrão cai para pontos e id.

### Regra alterada: bloqueio espera o usuário (2026-10-14)

- **Antes:** CAPTCHA/Cloudflare/login encerravam a fonte na hora (`SourceBlocked`) e a verificação só podia ser feita para a execução seguinte, recomeçando a busca.
- **Depois:** a fonte pausa com a aba aberta; o botão **Já concluí a verificação** (`POST /api/verificacao/{fonte}/confirmar`) a retoma na página que bloqueou. Prazo `[navegador] espera_verificacao_s`; esgotado, falha como antes. Decisão do usuário; a verificação continua sendo feita só à mão, sem resolver CAPTCHA nem disfarçar a automação.

### Regra alterada: abas em paralelo (2026-10-14)

- **Antes:** "sem abas em paralelo" — as fontes rodavam sempre em sequência.
- **Depois:** com `[navegador] abas_paralelas = true` (padrão `false`) as fontes rodam ao mesmo tempo, uma aba por plataforma, cada uma com as próprias pausas. Decisão do usuário; continua proibido abrir várias abas na mesma plataforma e rodar mais de uma execução por vez. Ligar/desligar pela aba Configurações (grupo Navegador, `PUT /api/config`); vale a partir da próxima busca.

### Remoção: consultas booleanas prontas do Google (2026-10-14)
- **Como funcionava**: `[google] consultas` guardava consultas completas (`site:… intitle:(…) -"US only" …`), enviadas inteiras em `q`; `GoogleSource` ignorava as palavras-chave, localidades e modalidade da tela e tinha `local_filter = False` (vagas com `pontos = 0`, sem exclusões).
- **Parâmetros removidos**: `[google] consultas`; `GoogleSource.local_filter`/`search`/`_localidades`. Entra `[google] modalidade_termos`. Uma versão intermediária restringia a `[google] sites` (lever, greenhouse…); removida a pedido do usuário, a consulta não restringe o site.
- **Motivo**: o exemplo de desenvolvimento da config era buscado de verdade, ignorando o que o usuário cadastrou; além disso passava de 32 palavras (limite do Google) e usava `intitle:(…)`, que o Google não agrupa, e voltava "não encontrou nenhum documento". Hoje a consulta nasce da tela.

### Remoção: fonte Google (2026-10-15)
- **Como funcionava**: quarta fonte (`GoogleSite` + `GoogleSource`, `sources/google.py`): uma busca em `google.com/search` por palavra-chave e localidade, com os termos da modalidade, lendo o resultado (título e trecho) sem abrir a página da vaga. Seletores nunca observados no DOM real; a fonte falhava com `zero_resultados` e pedia CAPTCHA.
- **Parâmetros removidos**: seção `[google]` (`base_url`, `page_size`, `modalidade_termos`) e a validação em `config.py`; scanner `google` do `scanners.toml`; `GoogleSource`/`GoogleSite`, amostras e testes; fonte no registro, na tela Vagas (checkbox), na cor do selo e nos rótulos. A exceção de verificação manual do Google pelo agente saiu do `AI_GUIDELINES.md`.
- **Motivo**: decisão do usuário. A fonte não trazia vagas úteis (zero resultados, bloqueio) e mantê-la custava um adaptador sem seletores verificados.

### Regra alterada: detalhe de todas as vagas novas, sem teto (2026-10-15)
- **Antes:** `[limites] max_paginas_detalhe = 15`: só as 15 primeiras vagas novas de cada fonte tinham o detalhe aberto; as demais entravam sem descrição (filtradas só por título e card) e sem data de publicação.
- **Depois:** o detalhe é aberto para **todas** as vagas novas aprovadas na lista; o limite passa a ser só `[limites] max_vagas_lista` (100 por fonte). Parâmetro `max_paginas_detalhe` removido (config, schema da API, tela Configurações e Execuções). As pausas variáveis e uma aba por plataforma continuam.
- **Motivo**: pedido explícito do usuário (ler a descrição completa de todas as vagas). **Risco registrado**: mais páginas por execução aumentam a chance de bloqueio (o Indeed já devolveu Cloudflare em `/viewjob`); o bloqueio continua encerrando a fonte, sem contorno.

### Regra alterada: localidade e modalidade filtradas nas vagas listadas, não na busca (2026-10-15)
- **Antes:** localidade e modalidade da config iam na busca de cada plataforma (`location`/`l`, `f_WT` no LinkedIn, `workplaceType` na Gupy), com uma busca por localidade (e, na Gupy, por modalidade). O Indeed não filtrava modalidade e a Gupy não filtrava localidade; o resultado dependia de como cada plataforma interpreta o filtro (o LinkedIn casa por região, o `l` do Indeed por área).
- **Depois:** a busca leva só palavra-chave, recência e página. `Job` ganha `modalidade` e um filtro local único (`services/localizacao.py`) decide sobre as vagas listadas, igual para todas as fontes. Vaga com dado desconhecido segue `[filtro] aceitar_desconhecido` (padrão `true`: passa).
- **Motivo:** decisão do usuário: os filtros de busca das plataformas não são padronizados. **Custo:** a lista traz vagas de qualquer lugar (mais cards lidos, e os detalhes só são abertos para as aprovadas). Limitação conhecida: a localidade é texto livre; "São Paulo" (cidade) casa também o estado.
- **Tela:** a aba Configurações deixou de editar localidades e modalidade (pedido do usuário); os valores ficam só no `config.toml`, e a tela preserva `busca.localidades`/`modalidade` ao salvar as demais opções. (A aba Execuções exibia os valores em vigor até 2026-10-16; card removido.)

### Indeed: data de publicação procurada no lugar errado (2026-10-15)
- **Contexto**: execução real do Indeed; log "33 de 33 vagas abertas no detalhe ficaram sem data de publicação" mesmo após as versões 1.4.0 e 1.5.0.
- **Causa raiz**: as duas versões procuravam "Publicada há N dias" no texto do `body` sem nunca terem visto o HTML real. A página de detalhe não tem esse texto; a data exata está no JSON-LD (`<script type="application/ld+json">`, `JobPosting.datePosted`).
- **Impacto**: todas as vagas do Indeed ficavam sem `publicada_em` (coluna "Publicada" vazia; `max_dias` nunca as descartava).
- **Correção**: scanner `indeed` 1.7.0 lê `datePosted`; o texto do `body` ficou como reserva. Lição: seletor de fonte só entra com HTML real salvo como amostra de teste.

### LinkedIn: "Compartilhada há N" sem data (2026-12-27)
- **Contexto**: 138 de 236 vagas abertas no detalhe ficaram sem `publicada_em`.
- **Causa raiz**: o painel mostra "Compartilhada há 1 dia" e `find_published_line` não aceitava o prefixo.
- **Correção**: scanner `linkedin` 1.17.1 aceita o prefixo. Lição: ler a linha real do painel antes de supor que o site omite a data.

### Remoção: filtro único `localidade` da listagem (2026-10-15)
- **Como funcionava**: `GET /api/jobs?localidade=` e o corpo de `POST /api/jobs/mark-seen` filtravam pelo texto livre da localidade (contém, sem acento); a tela tinha um campo "Localidade".
- **Parâmetros removidos**: `localidade` na listagem e em marcar como vistas, e o campo da tela. A ordenação `ordenar=localidade` continua.
- **Motivo**: pedido do usuário. O filtro virou dois, `cidade` e `estado` (derivados do texto por `split_localidade`), mais o filtro `modalidade`, agora gravada na coluna `jobs.modalidade` (migração v6, não destrutiva).

### Remoção: filtros `cidade` e `estado` da listagem, unificados em `local` (2026-10-15)
- **Como funcionava**: `GET /api/jobs?cidade=&estado=` e o corpo de `POST /api/jobs/mark-seen` filtravam cidade e UF em campos separados; a tela tinha dois campos e uma lista de modalidade.
- **Parâmetros removidos**: `cidade` e `estado` na listagem e em marcar como vistas, e os campos "Cidade", "Estado" e o seletor "Modalidade" da tela. `modalidade` segue aceito pela API (a tela não o envia mais).
- **Motivo**: pedido do usuário. Um campo só (`local`) casa cidade, UF ou modalidade; o backend decide, o front só envia o texto.

### Remoção: botão Interromper e cancelamento da execução (2026-10-15)
- **Como funcionava**: `POST /api/runs/{id}/cancel` acendia um `threading.Event` por execução (`app.state.cancel`) e o `VerificationGate.cancel()`; `run_service` e `BrowserSource` checavam o evento entre etapas, páginas e vagas e levantavam `SourceInterrupted`; o front tinha o botão **Interromper** (`useCancelRun`).
- **Parâmetros removidos**: a rota `cancel`, `app.state.cancel`, o argumento `cancel` de `execute_run`/`start_run`, `SourceInterrupted`, `VerificationGate.cancel/check/reset`, `runs.ensure_running`. O motivo `interrompida` continua: é o que `db.close_stale_runs` grava quando o processo cai no meio de uma execução.
- **Motivo**: pedido do usuário. Agora a execução só termina sozinha (ou ao fechar o app); a espera de verificação manual acaba ao confirmar ou no prazo de `espera_verificacao_s`.
- **Revertida (2026-12-27)**: pedido do usuário. Sem o botão, a saída era fechar o Chrome ou reiniciar o backend, o que deixava execuções a excluir. O Interromper atual está em `ARCHITECTURE.md`, fluxo item 12.

### Regra alterada: limite de páginas por palavra-chave e de termos de busca (2026-10-15)
- **Antes:** `[limites] max_vagas_lista = 300` valia para a fonte inteira: os primeiros termos podiam consumir o teto e os últimos nem eram pesquisados. `[busca] max_termos_busca = 10` só barrava a criação de termos novos; um conjunto já maior era buscado inteiro.
- **Depois:** `[limites] max_paginas_por_termo = 3` vale para cada palavra-chave em cada fonte: abre no máximo 3 páginas de resultados (o teto de vagas, antes `max_vagas_lista` e depois `max_vagas_por_termo`, foi trocado por páginas a pedido do usuário). `[busca] max_termos_busca = 6` também vale na execução: só os 6 primeiros termos do conjunto vão às fontes (o filtro local continua pontuando com todos). Os dois são controles deslizantes na tela Configurações. Parâmetro `max_vagas_lista` removido; entra `max_paginas_por_termo` (1–10 na tela).
- **Motivo**: pedido do usuário. **Risco registrado**: o máximo de páginas abertas por fonte passa a ser 6 × 3 = 18 (vagas lidas dependem do tamanho da página do site: LinkedIn 25, Indeed 10, Gupy 50), com mais chance de bloqueio quanto maior o valor; o bloqueio continua encerrando a fonte, sem contorno.

### Regra alterada: palavras-chave separadas em busca (query) e ranking (pontuação) (2026-10-15)
- **Antes:** uma lista de palavras `busca` por conjunto servia à query (uma busca por palavra, por fonte) e à pontuação das vagas.
- **Depois:** três grupos por conjunto: `busca` (só gera queries, limitada por `max_termos_busca`), `ranking` (só pontua, sem teto) e `exclusao`. A pontuação soma `busca` + `ranking` (termo nos dois grupos conta uma vez); `min_score` corta pelo total. Migração 8 do banco: `keywords.tipo` aceita `ranking` e **as palavras `busca` existentes foram apagadas** (a pedido do usuário, para recriar do zero); exclusões, conjuntos e vagas ficam, e o `.db` é copiado para `backups/` antes de migrar.
- **Motivo**: pedido do usuário. Palavras amplas servem para pontuar mas encareceriam a busca (cada palavra da query abre páginas em cada plataforma).

### Regra alterada: pontuação só depois do detalhe da vaga (2026-10-15)
- **Antes:** a lista (título e trecho do card) era avaliada por completo, inclusive a pontuação mínima; só as aprovadas tinham o detalhe aberto. No LinkedIn o card traz quase só título e legenda, então vagas cujas palavras estavam só na descrição (inclusive as palavras de ranking) eram descartadas sem nunca serem lidas.
- **Depois:** a lista só descarta por exclusão, localidade e modalidade. O detalhe é aberto para todas as vagas triadas e ainda desconhecidas; a pontuação (busca + ranking) e o limiar valem sobre o detalhe, e só as aprovadas são gravadas.
- **Motivo**: pedido do usuário (opção "pontuar depois do detalhe"). **Risco registrado**: mais páginas de detalhe por execução (limitadas por `max_paginas_por_termo`) e, como a vaga reprovada no detalhe não é gravada, a página dela é aberta de novo nas execuções seguintes enquanto estiver na janela de recência.

### Regra alterada: vagas pertencem a um conjunto (2026-10-15)
- **Antes:** as vagas eram globais: a mesma vaga (`fonte`, `id_da_vaga`) existia uma vez, a lista misturava as buscas de todos os conjuntos e a deduplicação ignorava qual conjunto a achou.
- **Depois:** cada vaga fica atrelada ao conjunto que estava **ativo quando a execução começou** (`jobs.conjunto_id`); a mesma vaga achada por dois conjuntos vira uma linha em cada, com pontuação e `visto` próprios, e a deduplicação (vaga já conhecida, sem reabrir o detalhe) vale por conjunto. A lista, "Marcar todas como vistas" e "Excluir todas as vagas" valem para o conjunto ativo ou o escolhido no seletor da página Vagas (`conjunto_id`). Excluir um conjunto exclui as vagas dele junto. Migração 9: as vagas já existentes foram atreladas ao primeiro conjunto (a informação de origem não existia) e o `.db` é copiado para `backups/` antes.
- **Motivo**: pedido do usuário. **Consequência**: trocar o conjunto ativo troca a lista de vagas, e uma vaga em dois conjuntos aparece (e é lida) duas vezes.

### Remoção: botão Copiar por linha nos conjuntos (2026-10-15)
- **Como funcionava**: cada linha da tabela tinha um botão **Copiar**, que abria a edição contextual para informar o nome da cópia.
- **Depois**: o botão foi removido das linhas. O formulário **Novo conjunto** ganhou a lista **Copiar palavras de**, com a opção **Começar vazio** e os conjuntos existentes; ao escolher uma origem, o nome digitado cria a cópia com todas as palavras.
- **Motivo**: pedido do usuário. A tabela fica focada em selecionar, editar e excluir, enquanto criação e cópia ficam reunidas no mesmo fluxo.

### Remoção: botões Salvar e Descartar da tela Configurações (2026-10-15)
- **Como funcionava**: a tela mantinha um rascunho e só enviava `PUT /api/config` ao clicar em **Salvar**; **Descartar** voltava aos valores em vigor.
- **Depois**: os botões foram removidos. O rascunho é enviado automaticamente quando o campo perde o foco (ou Enter), ao marcar/desmarcar uma opção e ao soltar ou usar o teclado num controle deslizante; nada é enviado se o valor não mudou. A tela mostra "Salvando…" e "Configuração salva. Vale a partir da próxima busca."; erro do backend (422) continua exibido, mantendo o que foi digitado.
- **Motivo**: pedido do usuário. Não há debounce por tempo (evitaria um parâmetro novo no `config.toml`); sem o botão Descartar, um valor errado já salvo é corrigido editando de novo.

### Regra alterada: vaga pode ser excluída da lista sem apagar o registro (2026-10-15)
- **Antes:** a única exclusão era "Excluir todas as vagas" (apaga do banco; a vaga que reaparecesse numa busca voltava como nova). Não havia como tirar uma vaga só da lista.
- **Depois:** cada linha tem o botão **✕**, que marca `jobs.excluida=1` (migração 10, só `ADD COLUMN`; cópia do `.db` em `backups/` antes). A vaga some da lista, de "marcar como vistas" e não volta como nova numa busca (a deduplicação consulta a tabela `jobs`); a aba **Excluídas** lista só elas e o botão **↩** as restaura. "Excluir todas as vagas" continua apagando do banco, **inclusive as excluídas**.
- **Motivo**: pedido do usuário. **Consequência**: a deduplicação passa a funcionar como "lista de ignoradas" até alguém usar "Excluir todas as vagas".

### Regra alterada: vaga pode ser marcada como candidatada, em categoria própria (2026-10-15)
- **Antes:** a lista só tinha ✕ (excluir) e as abas Todas, Não lidas e Excluídas; não havia como separar as vagas a que o usuário já se candidatou.
- **Depois:** cada linha tem o botão **✓**, ao lado do ✕, que marca `jobs.candidatada=1` (migração 11, só `ADD COLUMN`; cópia do `.db` em `backups/` antes). A vaga some da lista comum e de "marcar como vistas", não volta como nova numa busca e aparece na aba **Candidaturas**, onde o ✓ vira **↩** (desfaz). `candidatada` e `excluida` são excludentes (marcar uma desmarca a outra); na aba Candidaturas não há ✕. A migração 12 adiciona `candidatada_em` (data/hora da marcação, limpa ao desfazer), exibida na coluna **Candidatura** dessa aba, que ordena da mais recente para a mais antiga. "Excluir todas as vagas" apaga também as candidaturas do conjunto.
- **Motivo**: pedido do usuário. **Consequência**: apagar todas as vagas do conjunto perde o registro das candidaturas.

### Regra alterada: "Retomar de onde parou" continua da página que falhou (2026-10-19)
- **Antes:** o botão disparava uma execução nova das fontes que falharam. Nada guardava a posição, então a fonte reabria todos os termos e páginas desde o início (só o detalhe das vagas já gravadas era evitado), com as pausas humanas e o risco extra de bloqueio. Os parâmetros da busca (estado, modalidade, janela) vinham da barra atual.
- **Depois:** a cada página concluída a fonte avisa a próxima posição (termo, página) e o serviço a grava em `run_sources.termo_pos`/`pagina_pos` (migração 15, só `ADD COLUMN`; cópia do `.db` em `backups/` antes). O botão envia `retomar_run_id`: a **mesma execução** é reaberta, a fonte recomeça da posição gravada e soma aos contadores já gravados; `runs` passa a guardar conjunto e parâmetros da busca (também migração 15), e a retomada usa os originais. Execuções anteriores à migração não têm posição (recomeçam do início).
- **Motivo**: pedido do usuário. **Consequência**: a página que estava aberta quando a falha ocorreu é lida de novo (a posição aponta para a próxima página não concluída); a deduplicação evita reabrir os detalhes já gravados.

### Regra alterada: duplicadas com IDs diferentes saem ao fim da execução (2026-12-02)
- **Antes:** só `(fonte, id_da_vaga)` deduplicava; a mesma vaga achada por termos diferentes com outro ID (repostagem) aparecia repetida.
- **Depois:** ao fim da execução, `duplicadas.excluir_duplicadas` agrupa por título + empresa normalizados no conjunto, em qualquer fonte (antes: só na mesma fonte); a primeira gravada fica, as demais recebem `excluida=1` com `excluida_em`.
- **Motivo**: pedido do usuário. **Consequência**: vagas distintas com título e empresa iguais (ex.: duas cidades) viram uma só; a outra pode ser restaurada na aba Excluídas.

### LinkedIn deslogado aparecia como "layout mudou" (2026-11-11)
- **Contexto**: a tela mostrava "LinkedIn: o layout do site mudou" (`seletor_nao_encontrado`).
- **Causa raiz**: o perfil do Chrome dedicado estava sem sessão; o LinkedIn serve a busca pública em `/jobs/search/` sem redirecionar a `/login`/`/authwall`, então `classify` (só por URL) não detectou e a ausência de `li[data-occludable-job-id]` virou erro de seletor.
- **Correção**: `LinkedInSite.classify` também reconhece as linhas "Cadastre-se agora"/"Join now" da página pública e devolve `login`; scanner `linkedin` 1.10.1. O usuário só precisa logar no Chrome dedicado.
- **Risco futuro**: se o LinkedIn mudar esses textos, volta o falso "layout mudou"; conferir o login primeiro.

## LinkedIn trocou o layout da busca e o scanner parou de achar cards

- **Sintoma**: a fonte falhava com `seletor_nao_encontrado` mesmo logada.
- **Causa raiz**: o DOM de 15/11/2026 não tem mais `li[data-occludable-job-id]`, `a[href*="/jobs/view/"]` nem `.artdeco-entity-lockup__*`; o card virou `div[componentkey="job-card-component-ref-<id>"]` com classes de hash.
- **Correção**: seletores por `componentkey` e estrutura (`docs/SCANNERS.md §LinkedIn`); amostra `linkedin_list.html` refeita; scanner `linkedin` 1.11.0. Salvar o HTML da página (Ctrl+S) basta para refazer o scanner.

### Regra alterada: vaga já exibida em outro conjunto não volta (2026-12-03)
- **Antes:** `excluir_duplicadas` comparava título + empresa só no conjunto da execução; vaga já descartada ou candidatada em outro conjunto reaparecia como nova.
- **Depois:** a comparação vale para todos os conjuntos; a repetida no conjunto da execução recebe `excluida=1`. A vaga mais antiga, em qualquer conjunto, não muda.
- **Motivo:** pedido do usuário (buscas repetidas no mesmo dia readicionavam vagas já analisadas).

### Indeed: CSS na descrição e lista perdida em janela estreita (2026-12-09)
- **Contexto**: erros repetidos "Não abriu o painel da vaga … após 3 tentativa(s)" no Indeed; inspeção autorizada do DOM real.
- **Causa raiz**: (1) o painel embute um `<style>` de ~2,2 mil caracteres dentro de `.simple-job-description-html`, lido por `text_content`; (2) com a janela ≤ ~700 px o clique no card navega para `/viewjob` e a lista some, então as vagas seguintes ficam sem `a[data-jk]`.
- **Impacto**: 44% do `trecho_max_chars` (5000) gasto com CSS, descrição cortada e filtro de palavras sobre ruído; na janela estreita, 3 vagas seguidas falhando encerravam a fonte (3 × 3 tentativas × 15 s).
- **Correção**: `first_text` remove `<style>`/`<script>`; `open_detail` faz `go_back` quando a aba ficou em `/viewjob`; scanner `indeed` 1.13.1. Em janela larga (1098 px) a listagem e o painel seguem como documentados.
- **Risco futuro**: cada vaga em janela estreita custa um `/viewjob` (Cloudflare já apareceu nele); manter a janela do Chrome dedicado larga. Não reproduzi a falha "Nenhum card encontrado" de 2026-10; se voltar, nova inspeção.

### "Restaurar padrões" corrompia o config.toml e a API não subia (2026-12-14)
- **Sintoma**: tela "Não foi possível carregar as execuções"; `TOMLDecodeError` na subida do backend.
- **Causa raiz**: `geoid_linkedin_por_estado` (tabela) entrava nos valores restaurados e era gravado como `repr` de dict numa linha.
- **Correção**: a tabela fica fora de `_editable_values`; o teste recarrega o arquivo após restaurar. Array multilinha (`chrome_paths`) tinha só o `[` trocado; agora é substituído por inteiro.
- **Risco futuro**: `write_values` só grava escalar e lista; chave nova do tipo tabela precisa ficar fora.

### Regra alterada: descartadas por palavra passam a ser gravadas (2026-12-27)

- Antes: vaga descartada só contava em `lidas`; uma vaga boa barrada por uma única palavra sumia sem rastro.
- Depois: vai para o cemitério (`descartadas`) e pode ser resgatada; a deduplicação por vaga já gravada acontece antes da triagem.

### LinkedIn: descrição de outra vaga gravada no painel (2026-12-27)

- **Contexto**: vaga barrada por `eletrico` sem a palavra na página; o texto gravado era de outra empresa.
- **Causa raiz**: após o clique a fonte esperava só a pausa de detalhe; o painel anterior seguia na tela (reproduzido no DOM real).
- **Correção**: scanner `linkedin` 1.12.2: espera o ID da vaga no painel antes de ler.
- **Risco futuro**: descrições gravadas antes podem estar trocadas. No Indeed (`indeed` 1.17.0) a descrição na tela é marcada antes do clique e só a trocada é lida.

### Retomada rodava invisível e perdia a sequência (2026-12-27)

- **Contexto**: **Retomar** num conjunto que não era a execução de maior id.
- **Causa raiz**: a tela só olhava `runs[0]`; a retomada chamava só `execute_run`; entre um conjunto e outro nada constava como `executando`.
- **Impacto**: sem andamento nem Interromper, `409` em nova busca e conjuntos restantes perdidos.
- **Correção**: `GET /api/runs/ativa`, `runs.sequencia_pendente` (v19) e `services/ocupacao.py`.
- **Risco futuro**: tela nova que deduza o andamento por `runs[0]` repete o erro.

### Regra alterada: retomada usa os termos da execução e refaz os pulados (2026-12-27)
- **Antes**: a posição era o índice na lista atual de palavras-chave, e passava por cima do termo pulado.
- **Agora**: a execução grava os termos (`runs.termos`) e cada fonte os pulados (`run_sources.termos_pulados`).
- **Por quê**: editar palavras entre a falha e a retomada pulava o termo errado, e o pulado nunca era refeito.

### LinkedIn e Indeed: `cdp_indisponivel` com o Chrome dedicado aberto (2026-12-27)

- **Contexto**: a tela mostrava o Chrome aberto e as duas fontes falhavam após cerca de 30 s; a sonda `/json/version` respondia.
- **Causa**: não confirmada. A exceção de `connect_over_cdp` era descartada; a falha não se reproduziu depois.
- **Correção**: a causa vai para o detalhe da fonte e para o log.
- **Risco futuro**: se repetir, ler o detalhe; fechar e reabrir o Chrome dedicado.

### Regra alterada: intervalo entre cliques e descrição lida reaproveitada (2026-12-27)

- **Antes:** pausa de 2 a 3,5 s depois do painel pronto; vaga reprovada no detalhe era reaberta a cada execução.
- **Depois:** 1 a 1,5 s entre um clique e o próximo, com carregamento, leitura e gravação dentro dele; descrição lida fica em `lidas_detalhe`. `pausa_max_s` do usuário caiu de 5 para 3 s.
- **Motivo:** meta de mediana 5 s e p90 7 s por vaga; pedido do usuário. Medido: LinkedIn 1,30/1,60 s em 236 vagas, sem HTTP 429 nesta amostra.
- **Risco futuro:** intervalo menor aumenta o risco de HTTP 429 (ver a entrada de 2026-10-15); se voltar, subir `pausa_detalhe_*` e `pausa_max_s`.

# ThinkLab — plano de ações (2026-10-20)

Base: reavaliação do que foi feito, do que falta e das duas inspirações do projeto (Homelable e Netdata). O desenho (hexagonal, só registrar, julgar na leitura, escritas guardadas e atômicas) se sustentou; o que muda é **parar de copiar e consolidar antes de crescer**.

**Tamanhos:** P = menos de um dia · M = alguns dias · G = uma semana ou mais. **Quem:** *Você* = ação sua · *Eu* = ação minha · *Decisão* = precisa de resposta sua.

**Definição de pronto de qualquer item:** testes com 100% de linhas e ramos; prova ao vivo (smoke ou Postman); para correção de defeito, um teste que **falha no código antigo**; ADR ou README atualizado; guia e blueprint atualizados; um PR por passo, com a ordem de merge dita no PR.

---

## Fase 0 — Estabilizar (antes de qualquer coisa nova)

| # | Ação | Quem | Tam. | Pronto quando |
|---|---|---|---|---|
| 0.1 | Mergear o platform #29 (smoke de alerting sem corrida) | Você | P | e2e da master verde |
| 0.2 | Abrir Recovery, Cloud inventory e Procurement num navegador real, com a stack no ar, e anotar o que estranhar | Você | P | lista de ajustes enviada |
| 0.3 | ~~Rodar os `.ps1` num Windows real~~ — **dispensado** (smokes só em bash, ver 1.4). O `start-local-stack.ps1` continua sendo o único script de subida local sem Docker | — | — | — |
| 0.4 | Remedir a memória das edições (Enterprise tem 38 serviços agora) | Eu | P | tabela do README atualizada. **Feito (2026-11-17):** Homelab 2,3 GiB (13 containers), Team 5,7 GiB (29), Enterprise 8,4 GiB (39), ociosas, sem reinício; tetos do `footprint` subidos para 2816, 7168 e 10240 MiB. Cada serviço fica perto de 215 MiB mesmo com heap de 160 a 256 MiB (o resto é metaspace e código), então cada serviço novo custa cerca de 0,2 GiB |
| 0.5 | **Auditoria de corridas:** procurar nos adaptadores ordenação por relógio tirado antes da escrita, "olhar e depois escrever" sem apoio do banco e leituras limitadas a "os mais novos" usadas para achar "os mais antigos" | Eu | M | achados listados; cada um corrigido com teste que falha no código antigo. **Feito (2026-11-17):** 12 serviços corrigidos, um PR cada; ver `docs/race-audit.md` |
| 0.6 | **e2e determinístico:** listar os smokes que dependem de tempo (`sleep`, agendadores, relógio) e trocá-los por "avaliar e esperar o estado"; meta de 5 execuções seguidas verdes na master | Eu | M | 5 verdes seguidas**Feito (2026-11-20):** os 8 últimos e2e concluídos da master, de 2026-11-19 a 2026-11-20, deram sucesso, um depois do outro, inclusive os que vieram depois do ADR-039 por tenant (plataforma #57 a #61). |
| 0.7 | Documentos: o guia e o blueprint deixam de ser diários; viram mapas que apontam para ADRs e READMEs de cada serviço | Eu | M | guia com menos de 1/3 do tamanho, sem perda de ADR**Feito (2026-11-17):** blueprint v55 em 32% do tamanho da v54 (83 KB contra 258 KB), nenhuma ADR citada se perdeu; o diário virou linha do tempo e cada serviço é um cartão com ADRs e link do repositório. Cópias v51 e v54 guardadas ao lado do arquivo; artifact novo (o v51 publicado continua no ar). |
| 0.8 | **Isolamento de tenant e faixas de aprovação: o que ficou aberto** (ADR-036 do procurement, ADR-036 e ADR-037 do workflow-approval, 2026-11-11). Fechar, um item por commit, nesta ordem: (a) aviso de `THINKLAB_PO_POLICY_ID` na subida do procurement; (b) validar o id da política ao criar uma faixa; (c) auditoria de rotas por id sem tenant nos 35 serviços, só relatório; (d) política CAB/ECAB **por tenant** no change-management (desenho e ADR antes do código), para a chave `THINKLAB_APPROVAL_POLICY_TENANT_SCOPED` poder ser ligada por padrão; (e) causa das travadas do Docker Desktop local (diagnóstico com método) | Eu | G | cada subitem com testes a 100%, prova ao vivo e PR mergeado com o seu aval; chave de isolamento ligada por padrão e e2e verde; relatório da auditoria entregue **Feito (2026-11-20):** (c) a auditoria dos 35 serviços, os grupos A, B e C escopados por tenant e a sonda `tenant-probe.sh` sem vazamentos (`LEAKY` vazio, `docs/TENANT-AUDIT-2026-11.md`; desde 2026-12-30 no lugar dela está a suíte comum, ADR-002, em toda rota com id); (d) CAB/ECAB por tenant no change-management (ADR-039 dele e ADR-039 do workflow-approval), par compartilhado e as duas chaves removidos, e2e verde com os serviços novos (plataforma #57, #58, #59). (a) o procurement avisa na subida quando `THINKLAB_PO_POLICY_ID` ainda está definida (procurement #6); (b) a faixa só é criada com uma política que o workflow-approval conhece (procurement #7), ambos mergeados em 2026-11-17. **Em aberto neste item:** (e), a **causa** das travadas do Docker Desktop local: o diagnóstico e o que fazer quando acontece estão em `docs/docker-desktop-local.md`, mas a causa não foi encontrada. |

## Fase 1 — Refatorar (o que mais reduz custo dali em diante)

**1.1 Contrato único de promessas** (maior retorno)
- Cada registro expõe `GET /<domínio>/v1/promises/retrieve?changedWithinDays=&verdict=&limit=` com: id, nome, veredito (`KEPT`, `BROKEN`, `NOT_JUDGED`), código fixo, status e quando mudou. Nenhum texto livre.
- O alerting passa a ter uma fonte = uma entrada de configuração (nome, URL, classe padrão). Sem cliente nem mapeamento por registro.
- Migração **estrangulada**, um registro por PR (P cada): backup, patch, capacidade, fornecedores, licenças, DR, inventário, compras. As fontes antigas continuam funcionando até o último migrar; só então saem os adaptadores específicos.
- **Pronto quando:** registrar uma fonte nova de alerta não exige uma linha de código no alerting; o smoke de promessas passa sem mudança; a regra "ler também o que se recuperou" (`changedWithinDays`) vale para todas de uma vez.
- Tam.: G no total (ADR + contrato no kit M; alerting genérico M; 8 migrações P).
- **Feito (2026-10-20):** os oito registros respondem à rota do contrato (`docs/adr/001-the-promises-contract.md`), o alerting lê todos por um adaptador só e os oito clientes específicos saíram (ADR-044 do alerting). `promises-contract-smoke.sh` e `promises-alerting-smoke.sh` rodam no e2e, verdes em 2026-12-29. Dois pontos ficaram diferentes do que está acima: uma fonte nova pede a entrada de configuração **e uma linha** na lista de fontes do domínio (`AlertRule.Source`), por ser vocabulário da API; e o contrato não está no kit, cada registro implementa a própria rota.

**1.2 Extrair o boilerplate para o kit**
- Hoje há 10 cópias dos mesmos 5 arquivos (`GlobalExceptionHandler`, `ValidationExceptionHandler`, `HashServiceAdapter`, `BusinessException`, `ClockConfig`) e cada registro é um fork de cerca de 2.300 linhas + 1.800 de teste.
- Mover para o `micronaut-thinklab-service-kit` (com 100% de cobertura lá), atualizar o gerador de serviços, migrar os serviços um por PR (mecânico). Tam.: G.
- **Pronto quando:** um registro novo nasce do gerador com só o domínio, e uma correção transversal é feita num lugar só.
- **Feito (2026-12-29):** os cinco arquivos vivem no kit 0.7.0 (ADR-006 do kit), com 100% de linhas e ramos, e os 36 serviços usam o kit, um PR cada; nenhum tem mais cópia própria. O CI da master dos 36 e o e2e da plataforma ficaram verdes depois do último merge. Na mesma versão, o erro 500 deixou de mostrar o que falhou por dentro e toda resposta de erro do kit traz `trace_id`, que leva à causa no log.
- **O gerador (2026-12-29, ADR-017 do kit):** `scripts/new-service.sh` do kit cria o serviço a partir de `service-template/`, com um cadastro de exemplo completo e os testes, e faz a ligação no compose, nos scripts, no e2e, no gateway e no login. O CI do kit cria e testa um serviço a cada PR; um serviço gerado subiu com os outros 36 e passou no e2e, também com a segurança ligada. O domínio é escrito trocando o exemplo. `scripts/raise-kit.sh` sobe a versão do kit nos serviços que existem. Os dois foram testados no Linux, não no Windows.
- **Fora deste item, ainda repetido:** 30 serviços criam os índices do MongoDB com código próprio, em vez do que o kit tem desde a 0.8.0.

**1.3 Tela genérica de promessas e de registro no web** (usa o contrato de 1.1)
- Uma tela de "o que está quebrado" para todos os registros, e telas de registro guiadas por configuração onde são só lista e detalhe. Tam.: M.
- **Feita a primeira metade (2026-12-29):** "O que está quebrado" (`/promises` no thinklab-web) lê a rota de promessas dos oito registros e é a primeira tela depois do login, menos para quem só abre chamados, que cai nos pedidos. Cada linha abre o próprio item, um registro que não responde é avisado, e o que a edição não tem fica de fora: `edition.sh` e `edition.ps1` deixam o gateway sem rota para ele. Conferida num navegador, na plataforma inteira com a segurança ligada; esse teste foi feito à mão e não roda no e2e.
- **Feita a segunda metade (2026-12-30, thinklab-web #44 a #52):** os dez registros (backup, patch, capacidade, fornecedores, licenças, DR, custos de nuvem, inventário de nuvem, redes e saúde) saem de uma tela só, `RegisterPage`: cada um diz os números, os filtros, as colunas, o formulário e o detalhe. As outras telas usam as mesmas peças menores. O item aberto fica no endereço em todas as telas que têm detalhe, e em janela estreita o detalhe abre sobre a lista; a topologia é a exceção, porque o painel dela explica o grafo. As telas e as peças ficaram com 24% menos linhas. Conferidas num navegador com dados inventados, contra a versão anterior, nas duas línguas; esse teste foi feito à mão e não roda no CI.

**1.4 Uma linguagem de smoke: bash** — *decidido (2026-10-20).* Os smokes novos passam a existir **só em bash**; os `.ps1` existentes ficam como estão (sem manutenção nova) e saem do CI e do repositório quando você quiser, em um PR à parte. Isso reduz à metade o custo de cada item novo. O passe no Windows (0.3) deixa de ser pré-requisito.
- **Feito (2026-12-30):** os 32 smokes em PowerShell saíram do repositório. Antes, cada um foi comparado com o seu par em bash, e o que só ele conferia passou para o bash. Continuam em `.ps1` os scripts que não são smoke (stack, conector do Netdata, stack local sem Docker, `run-e2e` e `seed-demo`), e o CI segue verificando que eles são lidos pelo PowerShell. O `seed-starter-pack.ps1` e o `netdata-sync.ps1` ficaram sem smoke próprio: só os pares em bash são exercitados no e2e.

## Fase 2 — Lições das inspirações ainda não construídas

**Homelable** (já feitos: coletores de descoberta, topologia com raio de impacto, saúde ao vivo, edição Homelab enxuta, Traefik e `install.sh`).

| # | Ação | Tam. |
|---|---|---|
| 2.1 | Auditar o que o web já tem de visão de rede/topologia e o que falta | P |
| 2.2 | **Canvas de rack** (porta a porta) e **planta baixa**, sobre o site-reference-data-directory (salas e racks já existem) | G |
| 2.3 | **Documento por ativo, gerado dos fatos** + biblioteca de runbooks e incidentes ligados ao item (`[[device:nas-01]]`) na base de conhecimento | G |
| 2.4 | **Visão pública somente leitura**, protegida por chave, para stakeholders | M |
| 2.5 | Coletores prontos como ferramentas que reportam: Proxmox e varredura de rede (nmap) | M cada |

**Netdata** (já feitos: histerese, pacote inicial, classificação, conector, edição Homelab).

| # | Ação | Tam. |
|---|---|---|
| 2.6 | Atraso e repetição do aviso (subida, volta, enquanto crítico) | M |
| 2.7 | Silenciamento temporário em tempo de execução, com motivo de lista fixa e prazo | M |
| 2.8 | Classe e componente nas telas e nas suítes Postman de alertas (o serviço já sabe) | P |

## Fase 3 — Produto

Ordem pelas dependências: **anexos** (3.1) → **portal do usuário final** (3.2) → **mobile e etiqueta QR** (3.3). Em paralelo: **on-call e escalonamento + calendário/SLA** (3.4), **reporting** (3.5), **hub de integrações** (3.6). Depois: **vulnerabilidades** (3.7) e **políticas e riscos** (3.8).
Cada um precisa de 3 a 4 perguntas de desenho suas antes de começar (como fizemos para DR, inventário e compras). Pendentes também: **faixas de valor na aprovação** e **orçamento por centro de custo** (compras).

## Fase 4 — Jornada 16 (só depois do contrato de 1.1)

- **Servidor MCP:** com o contrato uniforme ele expõe todos os registros de uma vez (buscar, explicar impacto, rascunhar mudança). G. Primeira versão, só de consulta: `micronaut-platform-mcp-service` (ADR-001 de lá), com chave de acesso por pessoa. Ficam para depois: rascunhar mudança, entrar sem chave (OAuth) e a versão mais nova do protocolo.
- **CLI e provider Terraform:** gerados a partir do mesmo contrato e das OpenAPI. G.
- **Instaladores** (Docker, LXC, bare metal): a base já existe (`install.sh`, edições). M.

## Fase 5 — Endurecer para uso real

Segurança ligada por padrão; implantação em Kubernetes (Helm); observabilidade (métricas e rastros com painéis); teste de carga (hoje só se mediu memória ociosa); backup e restauração da própria plataforma; plano de migração de dados e de índices entre versões. G no total.

---

## Ordem e porquê

1. **Fase 0** primeiro: sem e2e confiável e sem as telas vistas por gente, tudo que vem depois é construído sobre areia.
2. **Fase 1 antes da Jornada 16 e do produto novo:** MCP, Terraform, CLI e a tela de promessas dependem de um contrato uniforme; cada registro novo hoje custa 5 lugares.
3. **Fases 2 e 3** intercaladas: uma lição das inspirações, um item de produto.
4. **Fase 5** começa em paralelo com a 3 (segurança por padrão não deve esperar).

## Decisões que preciso de você

1. ~~Aprovar a Fase 1~~ — **o contrato de promessas foi aprovado (2026-10-20)**; a extração para o kit (1.2) foi aprovada e feita (2026-12-29), com o gerador de serviços.
2. ~~Linguagem única de smoke~~ — decidido: bash.
3. Qual da Fase 3 vem primeiro, e as perguntas de desenho de cada uma quando chegar a vez.
4. Se a auditoria de corridas (0.5) achar algo grave, corrigir antes de seguir? (a minha recomendação é sim).

## Riscos

- **Migração do contrato de promessas** mexe em 9 serviços: por isso estrangulada, um por PR, com o smoke de promessas como rede de segurança.
- **Extração para o kit** acopla todos os serviços a uma versão do kit: manter versionamento e migrar um por vez.
- **Os `.ps1` que restam** (nenhum é smoke) não são exercitados no CI, só lidos: se uma mudança de contrato os quebrar, isso só aparece para quem os usar no Windows.

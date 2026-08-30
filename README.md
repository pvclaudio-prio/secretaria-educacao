# Plataforma SME-Rio — Inscrição Creche

Plataforma de retaguarda para o processo de Inscrição Creche da Secretaria
Municipal de Educação do Rio de Janeiro. Cobre os três eixos do desafio —
Planejamento, Classificação e Convocação — e os cinco gaps operacionais do
processo atual.

Construída para o **Hackathon SME-Rio + Rio Impact Lab 2026**.

---

## O problema, em um número

Entre 2021 e 2025, **326.316 das 837.179 opções de creche (39,0%) terminaram
como `Cancelado pelo sistema`** — o maior desfecho de todos os cinco processos.
Não por falta de vaga: porque a lógica de classificação atual seleciona a mesma
criança em até cinco unidades ao mesmo tempo, e cada seleção bloqueia uma vaga
real enquanto outra família espera na fila.

A simulação sobre o processo de 2025, com dados reais, mede o custo disso:

| | Lógica atual | Aceitação diferida por CPF |
|---|---:|---:|
| Ofertas de vaga emitidas | 48.843 | 47.789 |
| **Crianças que ficaram com vaga** | **27.391** | **47.789** |
| **Vagas fantasma** | **21.452** | **0** |
| Crianças com mais de uma vaga | 11.563 | 0 |
| Taxa de preenchimento | 56,1% | **97,8%** |
| Preferência média atendida | 1,37 | **1,25** |

**+20.398 crianças atendidas** com a mesma oferta — e numa opção *mais*
preferida, em média.

---

## O que a plataforma resolve

| Eixo / Gap | O que o briefing aponta | O que a plataforma faz |
|---|---|---|
| **Problema central** | A CRE acompanha milhares de inscrições sem painel que mostre há quanto tempo uma vaga aguarda confirmação | **Painel da CRE** com o relógio de cada vaga correndo sobre o log de eventos |
| **Eixo 1** — Planejamento | Como qualificar o planejamento numa metrópole de territórios distintos | Projeção por coorte de nascidos vivos × taxa de captação territorial, com **backtest: wMAPE 19,2%** |
| **Eixo 2** — Classificação | A lógica de hoje precisa ser reavaliada? | Simulador roda **as duas políticas** sobre os mesmos dados e mede a diferença |
| **Eixo 3** — Convocação | Fluxo manual e repetitivo de contato | Motor agenda ≥1 tentativa/dia × 3 dias em janelas diferentes, com desfecho rastreado |
| **Gap 1** — Fila sem prazo | Não há registro de quando a opção mudou de status | Tabela `opcao_evento` append-only; **teste estrutural** falha se algum código mudar situação sem log |
| **Gap 2** — Estados transitórios | ~0,2% das inscrições com "Selecionado" e "Lista de espera" juntos | Detector encontra **exatamente as 668** inscrições (0,19%) e os **36** casos de dupla seleção |
| **Gap 3** — Colisão de identidade | Sem CPF/DNV/NIS, crianças diferentes se misturam sob o mesmo código | Detector acha **3.131 códigos com dois sexos** — prova direta — e monta fila de revisão da CRE |
| **Gap 4** — Pesos mudam todo ano | Difícil explicar por que a posição mudou | Régua versionada por processo + memória de cálculo aberta + comparador entre anos |
| **Gap 5** — Fila represada | Vagas ociosas convivem com listas de espera | **39,6%** das crianças em espera têm unidade com vaga a menos de 3 km |

Uma medição que mudou o desenho: **a família já escolhe perto de casa** —
mediana de **1,36 km**, 67,2% até 2 km. Ordenar as cinco opções por distância
acompanha o comportamento real em vez de impor uma restrição nova.

---

## As seis aplicações

1. **Unidades e Ofertas** — cadastro da rede e das vagas por ano, grupamento e turno
2. **Inscrição** — responsáveis, dependentes, critérios e as 5 opções **ordenadas por distância**
3. **Classificação e Simulação** — lógica atual × aceitação diferida, lado a lado
4. **Painel da CRE** — fila com relógio de prazo, detector de inconsistências, motor de convocação
5. **Análise e Planejamento** — mapa do Rio, séries históricas, projeção territorial, insights de IA
6. **Atualização e Qualidade Cadastral** — risco de contato desatualizado e colisão de identidade

Mais a **consulta pública** (`/consulta`), onde a família vê a situação, a conta
aberta da pontuação e valida a vaga dentro do prazo.

---

## Arquitetura

```
Navegador
    ↓ HTTP
Container único — porta 8060
  ├── Frontend React 18 + Vite (estático, servido pelo backend)
  └── Backend FastAPI (API + regras de negócio + agente de IA)
        ↓ SQL
PostgreSQL 16 (container separado, porta 5460)
```

**Stack**: FastAPI · SQLAlchemy 2.0 · Alembic · Pydantic v2 · psycopg3 ·
pandas · pyshp/shapely/pyproj · SDK `anthropic` (`claude-sonnet-5`) ·
React 18 · TypeScript · TanStack Query · Recharts · react-leaflet.

O mapa usa as **233 microáreas da SME** servidas em GeoJSON pelo próprio
backend — funciona sem internet e sem tiles externos.

---

## Como subir

### Com Docker (recomendado)

```bash
docker compose up -d --build

# Migrations e carga das bases do hackathon (idempotentes)
docker exec secretaria_educacao_backend alembic upgrade head
docker exec secretaria_educacao_backend python -m app.etl.seed --all --dados-dir /dados

# Cenário de demonstração (opcional): ofertas e inscrições sintéticas
docker exec secretaria_educacao_backend python -m app.etl.demo --criancas 220
```

Abra **http://localhost:8060**. Documentação da API em `/api/docs`.

### Sem Docker

`start.bat` (Windows) ou `./start.sh` (Linux/WSL) sobem backend em `:8060` e
frontend em `:5173`. O Postgres continua vindo do compose.

---

## Carga de dados

O seed é **idempotente** — reexecutar não duplica nada, e as cargas volumosas
detectam que já foram feitas e se pulam.

```bash
python -m app.etl.seed --all          # tudo
python -m app.etl.seed --rede         # CREs e unidades
python -m app.etl.seed --processos    # perguntas e régua de pontuação
python -m app.etl.seed --historico    # Queries A e B (~107 s)
python -m app.etl.seed --territorio   # microáreas, centroides, nascidos vivos
python -m app.etl.seed --identidade   # diagnóstico do Gap 3
```

Números que precisam bater depois da carga completa:

| Tabela | Esperado |
|---|---:|
| `unidade` | ≥ 872 (2.093 com o catálogo completo) |
| `unidade` com lat/lon | ≥ 850 (1.940) |
| `historico_inscricao` | **837.179** |
| `historico_resposta` | ~335.163 |
| `processo_pergunta` | 78 (65 históricos + 13 do processo 2026) |
| `microarea` | **233** |
| `identidade_candidata` com sexo divergente | **3.131** |

---

## Testes

```bash
# Banco efêmero exclusivo dos testes (fixtures colidem com os dados reais)
docker compose --profile testes up -d secretaria_educacao_db_teste

cd backend && python -m pytest -q
cd frontend && npx tsc --noEmit
```

Três testes merecem destaque, porque protegem promessas e não funcionalidades:

- **`test_diferida_uma_vaga_por_crianca`** — a invariante central do Eixo 2. Se
  falhar, o problema que a plataforma existe para resolver voltou.
- **`test_atual_gera_vaga_fantasma`** — exige que a política antiga **produza**
  o defeito. Sem ele, a comparação seria autoelogio.
- **`test_nenhum_servico_altera_situacao_diretamente`** — varre o código com AST
  e falha se qualquer serviço mudar situação sem registrar evento (Gap 1).

E dois de privacidade: `test_nenhum_envio_real` faz monkeypatch em
`smtplib.SMTP` e no cliente HTTP e falha se qualquer caminho tentar enviar;
`test_payload_com_campo_pessoal_e_bloqueado` garante que nenhum dado pessoal
chega ao prompt do agente.

---

## Decisões que valem explicar

**Nada é enviado.** O MVP não integra gateway: o botão gera a pré-visualização
do e-mail, do SMS, da mensagem de WhatsApp e do roteiro de ligação, tudo
persistido como trilha de auditoria. Trocar por um gateway real é acrescentar um
adaptador.

**A política antiga foi implementada de propósito**, com o defeito que ela tem
hoje. É o que torna a comparação do Eixo 2 uma medição, não uma opinião.

**A IA nunca bloqueia o fluxo.** Sem chave, sem crédito ou com a API fora, a
inscrição continua, a convocação continua e o dashboard continua — a análise de
documento vai para a fila manual da CRE e os insights exibem aviso.

**O erro da projeção é reportado, não escondido.** O backtest mede wMAPE por CRE
e marca territórios de baixa confiança. Projeção que a SME não consegue defender
não serve para alocar vaga.

**Sem autenticação no MVP.** A área da SME fica aberta a quem tiver a URL —
aceitável para demonstração, bloqueador para produção.

---

## Aviso sobre os dados

Os dados de 2021 a 2025 são anonimizados por aleatorização, generalização e
supressão. Os indicadores ilustram as dinâmicas do processo de Inscrição Creche
e **não representam valores absolutos reais**.

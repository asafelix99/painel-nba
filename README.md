# Painel NBA: temporada, últimos 10 e últimos 5 jogos

## 🏀 [Abrir o painel](https://asafelix99.github.io/painel-nba/)

https://asafelix99.github.io/painel-nba/

Média, mínimo, total e hit rate na temporada toda, nos últimos 10 ou nos últimos 5 jogos de cada jogador e time. Atualizado várias vezes ao dia, de manhã e antes dos jogos.

## Rodar no computador

Requer só Python 3.11+ (sem pacotes extras).

- **Atualizar:** `python atualizar.py`. A primeira carga baixa a temporada toda; as seguintes, só jogos novos e os dos últimos 2 dias (correções oficiais).
- **Abrir:** clique duplo em `painel/index.html`. Recarregue a página depois de atualizar.
- **Agendar (07:00 e 18:00):** `powershell -ExecutionPolicy Bypass -File agendar.ps1`. Rode na pasta definitiva; se mover a pasta, rode de novo. Para remover, acrescente `-Remover`.
- **Testar:** `python testes.py`

| Arquivo | Papel |
|---|---|
| `coletor.py` | API pública da ESPN → `nba.db` (SQLite) |
| `metricas.py` | Jogos da temporada por jogador e time (o painel calcula média, mínimo e total do período) |
| `atualizar.py` | Executa tudo e gera `painel/index.html` |
| `modelo.html` | Visual do painel (edite aqui, não em `painel/index.html`) |
| `atualizacao.log` | Resultado de cada execução |

## Versão online

`.github/workflows/painel.yml` atualiza e publica no GitHub Pages seis vezes ao dia, das 05:23 às 19:23 (Brasília). O GitHub pode atrasar horas ou pular um horário; os outros servem de reserva. Ele também desativa o agendamento após 60 dias sem alterações no repositório; para religar, aba **Actions** → **Painel NBA** → **Enable workflow**.

## Regras

- 3PM: cestas de 3 convertidas (as tentativas ficam só no banco). TO: turnovers; no time, inclui os coletivos, por isso pode passar da soma dos jogadores.
- Jogador: só jogos **em que atuou**. Ausências não contam como zero e aparecem como aviso.
- Temporada regular, play-in, playoffs entram; pré-temporada e All-Star não. A final da NBA Cup entra nos últimos 10 e 5, mas não na visão Temporada, como na estatística oficial.
- Minutos vêm arredondados da ESPN. Minutos do time: 240, mais 25 por prorrogação.
- Um box score cuja soma de pontos não bate com o placar é recusado e tentado de novo na próxima execução.
- Linhas digitadas ficam no navegador e valem até a rodada seguinte.
- A API da ESPN é pública, mas não documentada: pode mudar sem aviso. Nesse caso o painel mantém os últimos dados e mostra um alerta após 30 horas.

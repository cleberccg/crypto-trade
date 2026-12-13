# Registro de experimentos — Fase 2

Registro anterior de 15 variantes preservado em docs/recovery/evidence/stage6_experiments.jsonl. Novo registro append-only encadeado por SHA256: [phase2_experiments.jsonl](phase2_experiments.jsonl). Primeiro evento pré-registra quatro variantes, onze capitais, quatro custos, seed 7, código, hashes do runner/motor/protocolo/datasets e filtros atuais ANTES da execução. O JSON de resultados tem hash no evento final. Código do motor usado:cbbccb1f; runner integralmente identificado pelo hash no evento inicial, mesmo ainda não commitado naquele instante.

176 cenários de rotação e88 benchmarks completados em cerca 63s; nenhuma busca adicional de parâmetro. As264 linhas são cenários de sensibilidade, não264hipóteses independentes ou amostras OOS. Quatro novas variantes +15anteriores =19 variantes examinadas, nenhuma aprovada. Todos os períodos foram DEVELOPMENT; nenhum novo holdout foi alegado.

Jobs interativos separados em PostgreSQL research.experiments/equity_points, com usuário, parâmetros, seed, checksum, horários, progresso, erro sanitizado, hash do resultado e fonte; limite20por usuário/dia, fila 3, executor1, cancelamento cooperativo, export autenticado CSV/JSON. Jobs novos registram commit e hashes dos fontes capturados no in?cio da API; jobs anteriores ? corre??o n?o possuem essa proveni?ncia completa e permanecem explorat?rios sem aprova??o.

Walk-forward/DSR/bootstrap da Etapa 6 foram preservados. O lote principal não executou PBO, MonteCarlo, DSR, purging/embargo ou nova análise estatística por regime/ativo; não declarar esses métodos concluídos. A falha de drawdown/Sharpe já bloqueia aprovação das quatro variantes de referência; estudos adicionais requerem protocolo e orçamento próprios, sem otimização após resultados.

Complemento posterior descritivo, também encadeado: quatro reproduções exatas, anualização por fronteiras corrigida e bootstrap circular pareado1000 draws/seed 7. Sem novas variantes, sem aprovação e sem alegar validação confirmatória pré-registrada antes dos retornos.

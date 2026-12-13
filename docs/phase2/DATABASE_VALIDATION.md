# DATABASE VALIDATION

Resultado: GO técnico para fixtures isoladas; MIGRAÇÃO ORIGINAL NÃO EXECUTADA. Integridade financeira do MariaDB original permanece NÃO VERIFICADA nesta fase.

Evidência executada: migration_fixture_validation.json. Duas passagens com mesmos counts, SHA normalizado e totais; nenhuma sobrescrita. IDs 77 e 3081, FK de posição para portfólio, BOOLEAN, JSONB, timestamp UTC, NUMERIC exato incluindo fee/PnL negativo e resíduo DUST. Sequences ajustadas. financially_trusted=false impede confundir fixture com ledger real.

Obrigatório antes de confiar numa cópia real: contagens de TODAS as tabelas, constraints/FK, IDs/sequences, totais por moeda/ativo, saldos, ordens/fills/posições, fees/PnL, DUST/ownership, timestamps/nulos/duplicidades e hashes normalizados; export consistente e restore testado. Nenhum desses resultados do original é inventado.

App role PostgreSQL não é superuser, não cria bancos/roles e não altera users, settings ou migrations. Ambiente de execução de pesquisa não importa serviços financeiros; endpoints LIVE/paper/orders retornam 403. Hashes dos cinco artefatos operacionais originais serão comparados na homologação final.

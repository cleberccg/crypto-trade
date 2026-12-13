# DATABASE ROLLBACK

Não houve cutover. MariaDB original e seu diretório permanecem inalterados, assim como ledger SQLite, posições e .env financeiro. Rollback do novo ambiente não exige restaurar dados financeiros.

Para parar SOMENTE o novo projeto, quando o usuário decidir: `powershell -NoProfile -File scripts/stop_research.ps1`. Script valida os processos nas portas 8010/5173 e executa somente `docker compose -f infra/research/compose.yaml stop postgres`. NÃO usa down -v, rm, prune ou comandos sobre CyberAudit.

Para retomar: `powershell -NoProfile -File scripts/start_research.ps1`. Volume de pesquisa persistente, segredos privados e dados Parquet preservados. Não apontar DATABASE_URL produtiva para o novo ambiente. Arquivos financeiros originais não devem ser restaurados porque não foram alterados.

Reverter commits locais por funcionalidade com git revert, preservando alterações posteriores. Não usar reset --hard. Backups da pesquisa devem ficar em diretório privado e ser verificados em restore isolado antes de qualquer uso. Nenhuma reversão autoriza LIVE/paper ou torna o NO-GO anterior aprovado.

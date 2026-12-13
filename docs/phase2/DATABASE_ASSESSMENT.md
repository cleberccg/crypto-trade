# DATABASE ASSESSMENT — antes da migração

Data: 13/12/2026. HEAD original 7a669043, Git limpo. Etapas 1–8 preservadas; decisão econômica NO-GO mantida. Esta autorização permite somente desenvolvimento/pesquisa/simulação, sem cutover operacional.

## Evidência disponível

- Binário instalado: MariaDB 10.4.32, confirmado com mysqld --version. Não foi iniciado. Versão do servidor original em execução não verificável: nenhuma instância local escutando 3306 foi encontrada.
- Diretório físico D:/xampp/mysql/data/crypto_bot: 65 arquivos, 2.441.601.044 bytes (~2,27 GiB); candles.ibd ~2,19 GiB. Tamanho físico não é contagem de linhas nem backup lógico consistente.
- ORM: SQLAlchemy 2.0.51 instalado; PyMySQL; SQLite para ledger durável e segurança. Modelos registrados em database/models.py, history_models.py, session_models.py e módulos adicionais.
- Inventário estático completo das definições encontradas, colunas, relacionamentos/constraints e linhas: schema_inventory.json. Extração AST, sem importar settings ou criar conexão.
- Migrações existentes: SQL manuais de legacy_close (20261019), bootstrap idempotente com ALTER/CREATE específico MySQL; Alembic listado como dependência, sem histórico Alembic governando todo o schema encontrado.
- Dependências específicas: GET_LOCK no fechamento legado; SHOW TABLES/GRANTS em laboratórios; criação de database/collation utf8mb4 no bootstrap. Não apontar essas rotinas automaticamente para PostgreSQL.
- Campos financeiros legados incluem Float: preservar evidência bruta e sinalizar precisão de origem; migrar para NUMERIC não recupera precisão já perdida.
- Views, triggers, procedures, índices realmente instalados, foreign keys efetivas, collation da instância e contagens de registros: NÃO VERIFICADOS sem acesso consistente ao servidor. O inventário estático não os substitui.
- Não foi encontrado backup lógico operacional validado neste levantamento. .env.pre-live-backup é configuração, não backup do banco. Os arquivos .ibd não serão copiados como se constituíssem backup consistente.

## Preservação e acesso

MariaDB original e todos os seus arquivos permanecem intocados. Nenhuma credencial financeira foi utilizada para conectar. Sem acesso adequado ao servidor original, a migração será validada com fixtures sintéticas isoladas. Não declarar migração operacional ou integridade dos dados originais comprovada.

Docker Desktop estava parado. Inicialização autorizada do daemon reativou automaticamente containers existentes do CyberAudit pelas suas políticas de restart; nenhum deles foi parado, removido ou reconfigurado. A porta 8000 pertence ao rag-api; 5433 e 8080 pertencem ao CyberAudit. Novas portas: PostgreSQL 55432, API 8010, frontend 5173, todas em 127.0.0.1, mediante verificação de disponibilidade.

Memória livre após reativação dos serviços existentes: aproximadamente 0,5 GiB; evitar jobs e downloads pesados. PostgreSQL de pesquisa terá limite próprio conservador, pools pequenos e um único job de pesquisa por vez. Não parar outros projetos para liberar recursos.

## Arquitetura adotada

PostgreSQL 17 (major suportada): metadados, usuários/roles, configurações, experimentos/resultados, auditoria e cópias históricas validadas. Nova instância/volume/rede isolados, credenciais aleatórias e usuário de aplicação sem superuser/createdb/createrole. Sem reutilizar o PostgreSQL do CyberAudit.

Parquet preserva datasets históricos existentes; DuckDB consulta os arquivos diretamente em modo de leitura, com memória/threads limitadas; Polars transforma indicadores. Sem duplicar candles em PostgreSQL. Redis não é necessário para um único executor local limitado. TimescaleDB não será instalado: nenhum benchmark demonstrou benefício sobre PostgreSQL nativo mais Parquet/DuckDB neste caso.

A nova API de pesquisa não carrega webapi.app, config.settings, clientes privados, workers LIVE ou paper. A conta manual 17.82128608 USDT equivalentes / 0.03970344 BNB será exibida como SNAPSHOT MANUAL — 13/12/2026, sem inventar preço médio, PnL, ownership ou curva histórica.

Fontes: https://www.postgresql.org/support/versioning/ ; https://docs.docker.com/compose/how-tos/startup-order/ .

# POSTGRES MIGRATION — pesquisa isolada

## Executado

Avaliação anterior registrada em DATABASE_ASSESSMENT.md. PostgreSQL 17.12 em projeto Compose cryptotrade-research, porta 127.0.0.1:55432, volume cryptotrade_research_pgdata_v1. UTF8, timezone UTC, SCRAM no acesso host, healthcheck, 192 MiB, 0,75 CPU. Rede interna preservada; Docker Desktop não publicou porta de um container ligado somente à rede interna, por isso bridge de acesso host também exclusiva foi adicionada. Nenhuma rede de outro projeto foi utilizada. Porta publicada SOMENTE em loopback.

Roles separadas: bootstrap privado (somente provisionamento), research_migrator (schema owner, sem superuser/createdb/createrole) e research_app (DML necessário; sem CREATE, sem alteração de usuários/configurações/migrations e auditoria append-only). Pools de duas conexões, sem overflow; statement_timeout 10 s. Segredos aleatórios em secrets/research-local com ACL restrita ao usuário local, ignorados no Git.

Schema research versionado por infra/research/schema.sql e tabela schema_migrations. Dados históricos grandes permanecem Parquet ZSTD, não são duplicados no SQL.

## Migração reproduzível implementada

research_platform/migration.py recebe export JSON TIPADO com origem explícita, cria backup gzip, verifica SHA-256 e lê de volta. Nomes validados, colunas tipadas (IDENTITY, BOOLEAN, TIMESTAMPTZ UTC, JSONB, NUMERIC(38,18), inteiros/texto), unsigned com CHECK, FK e PK preservadas. Datas sem timezone, floats financeiros, perda de precisão e duplicatas são rejeitados. Carga em transação, ON CONFLICT DO NOTHING e comparação normalizada exata: divergência não sobrescreve dados. Sequences são ajustadas aos IDs preservados.

Execução: `.venv-research/Scripts/python.exe -I -B scripts/migrate_research_fixture.py`. Executada duas vezes com sucesso; evidence migration_fixture_validation.json. Scope do target restrito ao banco de pesquisa e schema legacy_fixture. fixture marcada SYNTHETIC_FIXTURE e financially_trusted=false SEMPRE. Não é dado operacional.

## Não executado / bloqueado

MariaDB original não está disponível por conexão consistente autorizada. NÃO houve migração do banco original, leitura de tabelas, alteração de registros, cutover, recuperação física ou backup lógico certificado do original. Views/triggers/procedures existentes não podem ser inferidos integralmente por AST. Enums, collation, SQL e procedures específicas exigem plano por objeto baseado em export original antes de estender o contrato. A migração de fixtures não certifica essas conversões reais.

## Futuro export original

Quando o servidor e uma credencial exclusivamente read-only forem disponibilizados por autorização específica, obter inventário information_schema e dump consistente, sem iniciar o MariaDB automaticamente. Para InnoDB, avaliar `mariadb-dump --single-transaction --routines --triggers --events --hex-blob`, com defaults-extra-file privado como primeira opção; tabelas não transacionais exigem mecanismo adicional consistente. Verificar restore em instância separada e checksums antes de export tipado. Não executar SQL de dump MySQL diretamente no PostgreSQL.

FLOAT legado exige atestado de precisão/limites; NUMERIC não recupera precisão perdida. Datas precisam de timezone de origem conhecido. Divergência de IDs, relacionamentos, totais, fees, PnL, DUST, ownership, nulos, duplicatas, timezone ou hashes bloqueia fonte financeira. Não liberar uso do ledger migrado em produção.

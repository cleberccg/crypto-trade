# CryptoTrade — política de engenharia

Preservar instruções e trabalho existentes. Continuar as Etapas 9–31 conforme ROADMAP_FASE_2.md e prioridades atuais do usuário: infraestrutura Compose/PG, frontend acessível, dados históricos, backtests, evidência econômica e monitoramento.

## Reutilização antes de implementação

Antes de funcionalidade não trivial, investigar nesta ordem: bibliotecas próprias publicadas pelo proprietário; componentes próprios existentes; linguagem/framework; dependências instaladas; SDKs oficiais; open source consolidado; desenvolvimento próprio justificado. Não reinventar soluções genéricas, descartar propriedade intelectual útil ou manter cópias redundantes. Extração exige independência, autoria/licença verificadas, testes e benefício concreto. Não criar pacotes triviais, vazios ou sem maturidade. Registrar decisões e métricas reais em um único ENGINEERING_AUDIT.md compacto.

## Segurança e preservação

PROTECTED: MariaDB original, ledger, posições, ownership, credenciais, backups, datasets, evidências científicas e auditoria. Não iniciar LIVE/paper operacional, enviar ordens, acessar endpoints autenticados Binance, converter ativos ou movimentar recursos. Nunca expor segredos ou usar credenciais financeiras. Não publicar/push o repositório principal ou alterar a visibilidade de repositórios existentes. Não usar reset --hard, clean -fdx, docker system/volume prune. Não interferir em CyberAudit ou serviços de outros projetos.

## Docker e testes

Ambiente de pesquisa apenas localhost, projeto Compose crypto-trade, PostgreSQL principal, volumes persistentes e rede dedicada. Reutilizar o PG existente na porta 55432, após verificar identidade/backup; não criar outra instância desnecessária. Healthchecks, dependências, limites CPU/memória, rotação de logs e restart unless-stopped em serviços permanentes. Manter ambiente funcionando ao finalizar. Não desabilitar segurança ou integridade financeira para aprovar testes.

Preservar testes funcionais Playwright. Não gerar screenshots em massa; capturar apenas falhas relevantes em diretório ignorado. Não versionar imagens de testes. Remover somente artefatos automáticos cuja origem e ausência de mudanças do usuário sejam verificadas. Não produzir documentação visual redundante.

## Publicação independente expressamente autorizada

O usuário autorizou criar repositórios públicos independentes de bibliotecas elegíveis na conta cleberccg e publicar pacotes revisados no PyPI, sem solicitar autorização novamente. Confirmar identidade autenticada, disponibilidade do nome, titularidade, licença e CI. Usar histórico novo, allowlist de arquivos, verificar segredos, wheel/sdist e instalação limpa. Preferir MIT para código comprovadamente próprio, sem alterar a licença principal. Não publicar estratégias, dados, valores da carteira, informações pessoais, código de clientes/empregadores ou infraestrutura privada. Não copiar histórico do projeto principal. Repositórios irmãos, nunca Git aninhado. Pacotes com versão fixada, testes de propriedades/integração/equivalência e consumidor real antes de remover código original. Bloqueios de autenticação/licença/titularidade afetam só o pacote; continuar tarefas independentes. Publicação via mecanismos oficiais, sem recuperar tokens de arquivos do projeto ou pedir senhas em texto aberto.

## Diretriz econômica atual

Automatizar pesquisa e monitoramento apenas quando houver benefício econômico ou operacional concreto, com orçamento computacional limitado, memória das tentativas e validação independente. Usar regras determinísticas no motor financeiro; modelos locais e RAG somente quando superarem alternativas simples. Manter estratégias congeladas, não alterar LIVE automaticamente e preservar caixa como opção. Qualquer operação financeira depende de autorização específica anterior para estratégia, capital e limites; não aumentar a exposição aprovada nem realizar resgates ou transferências sem autorização. O indicador principal é o crescimento líquido do patrimônio real após custos, sem confundir simulações com resultados reais.

O objetivo principal do CryptoTrade é gerar lucro líquido utilizando o capital existente. Perfeição técnica não é objetivo; melhorias devem ter justificativa econômica ou operacional concreta. Economizar créditos, processamento e tempo, executar autonomamente tarefas autorizadas e não repetir otimizações indiscriminadas. Observação prospectiva experimental da reversão ETH em ambiente isolado é autorizada; ordens reais exigem autorização específica e informação privada da Binance requer autorização prévia somente leitura.

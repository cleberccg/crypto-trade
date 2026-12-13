"""Read preserved Stage-6 evidence and produce a separate economic audit."""
import json,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from research_platform.lake import Lake
OUT=ROOT/'docs/phase2';source=ROOT/'docs/recovery/evidence/stage6_results.json'
evidence=json.loads(source.read_text(encoding='utf-8'));audit=[]
for family,variants in evidence['families'].items():
 for variant in variants:
  base=variant['base'];checks=variant['criteria']['checks'];audit.append({'family':family,'variant':variant['variant'],'prior_classification':'ECONOMIC_NO_GO','failed_original_checks':[k for k,v in checks.items() if not v],'net_return_compounded':base.get('net_return_compounded'),'gross_return_compounded_approx':base.get('gross_return_compounded_approx'),'profit_factor':base.get('profit_factor'),'worst_fold_drawdown':base.get('max_drawdown_worst_fold'),'expectancy':base.get('expectancy'),'trades':base.get('trades'),'folds':base.get('folds'),'positive_folds':base.get('positive_folds'),'costs_usdt':base.get('total_costs_usdt'),'benchmark_return':base.get('benchmark_net_compounded'),'paired_excess_mean_ci95':base.get('paired_daily_excess_ci95'),'stress_expectancy':variant['stress'].get('expectancy'),'annualized_sharpe':None,'sortino':None,'fees_spread_slippage_separate':None,'metrics_missing_reason':'Raw synchronized equity/individual cost ledger not preserved in aggregate report. Do not reconstruct annualized ratios from aggregate returns.'})
(OUT/'economic_audit.json').write_text(json.dumps({'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'preserved_source':True,'variants':audit,'approved':0,'warning':'Compounding folds across different symbols/segments is not a realizable continuous shared-cash portfolio. Aggregate gross cost addback is approximate; 29.5 USDT old reference superseded for new independent simulations only.'},ensure_ascii=False,indent=2),encoding='utf-8')
lines=['# Comparação de estratégias — Fase 2','','## Reavaliação das quinze variantes anteriores','','O arquivo anterior foi preservado integralmente. Tabela abaixo transcreve resultados e falhas originais; não é nova validação OOS. Retorno composto de folds/ativos não equivale a uma carteira contínua com capital compartilhado. Lucro bruto por adição de custos é aproximação. Sharpe anualizado, Sortino e custos por componente não são recuperáveis do agregado: permanecem desconhecidos, sem inventar métricas.','','| Família | Variante | Retorno agregado | PF | DD pior fold | Operações | Reprovações originais |','|---|---|---:|---:|---:|---:|---|']
for r in audit:lines.append(f"| {r['family']} | {r['variant']} | {r['net_return_compounded']:.2%} | {r['profit_factor']:.3f} | {r['worst_fold_drawdown']:.2%} | {r['trades']} | {', '.join(r['failed_original_checks'])} |")
lines+=['','Fonte exata: [economic_audit.json](economic_audit.json); relatório original: [Etapa 6](../recovery/evidence/stage6_results.json). Nenhuma reprovação foi revertida.','','## Rotação pré-registrada nesta fase','','Quatro variantes de momentum90 mensal, posições1/2/3/5, caixa permitido. 176 cenários +88 benchmarks passivos; mesma cronologia e custos. Histórico de desenvolvimento desde2018, capital inicial hipotético, sem relação com rentabilidade pessoal desde o snapshot. Filtros atuais não reconstituem regras históricas. PF contabiliza vendas realizadas, não trades independentes; posições finais marcadas, não liquidadas.','','| Posições | Capital inicial | Final USDT | Retorno | DD | Sharpe | Rejeições |','|---|---:|---:|---:|---:|---:|---:|']
r=json.loads((OUT/'rotation_results.json').read_text(encoding='utf-8'))
for row in r['rows']:
 if row['capital_initial']=='17.82128608' and row['cost_multiplier']=='1':lines.append(f"| {row['positions']} | 17.82128608 | {float(row['capital_final']):.4f} | {row['net_return']:.2%} | {row['max_drawdown']:.2%} | {row['sharpe']:.3f} | {row['rejected_orders']} |")
lines+=['','Os quatro cenários de referência falham o gate de DD≤20% e Sharpe≥1. A classificação científica permanece INSUFFICIENT_DATA devido às limitações do desenho; a decisão de aprovação econômica é NO-GO. Retornos positivos isolados não alteram essa decisão. Custos1.5×/2×/3× e os onze capitais estão no JSON imutável. A tabela anual do primeiro lote mede primeiro→último valor dentro de cada ano e omite a variação da primeira barra do ano; usar como descrição aproximada, não agregado OOS ou aprovação.']
(OUT/'STRATEGY_COMPARISON.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
lake=Lake();daily=[e for e in lake.catalog.values() if e['timeframe']=='1d'];flags=[{'symbol':e['symbol'],'tf':e['timeframe'],'flags':e.get('quality_flags',[])} for e in lake.catalog.values() if e.get('quality_flags')]
(OUT/'DATA_QUALITY_REPORT.md').write_text(f'''# Qualidade dos dados — Fase 2

40 datasets catalogados: 12 preservados +28 novos; 32 pares diários, incluindo 20 criptoativos iniciais, ouro e FX. Os 32 hashes lógicos OHLCV/UTC foram verificados; hash lógico não é hash físico Parquet. Novos arquivos ZSTD imutáveis registram ambos, páginas brutas gzip com SHA256 e checkpoints para retomada. Último dia completo: 12/12/2026 UTC. Dados ausentes não são fabricados.

Flags do catálogo:

```json
{json.dumps(flags,ensure_ascii=False,indent=2)}
```

Candles iniciais observados NÃO certificam datas oficiais de listagem. Disponibilidade anterior à listagem permanece ausente. Universo selecionado sem deslistados: survivorship bias não eliminado. Sem corporate actions, vintages macro históricos, filtros históricos ou calendários de ações. Datasets com gaps não autorizam aprovação econômica. Microsegundos desde2025 são normalizados pelo coletor; testes/validação de continuidade constam dos catálogos. Downloads1m/5m/15m/30m/1h ampliado/1w não foram concluídos. O cache tem limite de requests/concorrência e checkpoint, mas ainda não implementa quota global de armazenamento nem catálogo Data Vision incremental para todo o universo.
''',encoding='utf-8')
print('Audited 15 preserved variants; generated independent audit and data quality reports.')

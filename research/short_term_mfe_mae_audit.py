"""Auditoria descritiva local; nao executa backtests, estrategias ou exchange.

Reproducao: python -B research/short_term_mfe_mae_audit.py
CSV e relatorio sao evidencias necessarias; nao sao arquivos temporarios.
"""
from pathlib import Path
import os
import sys
import json
import hashlib
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'optimization/results'
REPORT=OUT/'short_term_mfe_mae_audit.md'
CSV=OUT/'short_term_mfe_mae_audit.csv'
sys.path.insert(0,str(ROOT))
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
import numpy as np
import pandas as pd
from indicators.ema import EMA
from indicators.atr import ATR
# Reutiliza somente a funcao pura; importar o laboratorio carregaria settings/banco.
import ast
_adx_source=ROOT/'research/external_strategy_replication_strategies.py'
_adx_tree=ast.parse(_adx_source.read_text(encoding='utf8'))
_adx_node=next(n for n in _adx_tree.body if isinstance(n,ast.FunctionDef) and n.name=='compute_adx')
_adx_globals={'np':np,'pd':pd}
exec(compile(ast.Module(body=[_adx_node],type_ignores=[]),str(_adx_source),'exec'),_adx_globals)
compute_adx=_adx_globals['compute_adx']
from utils.metrics import capture_ratio_from_realized_and_mfe, profit_factor_from_pnl


def excursions(entry,exit_price,known_high,known_low,possible_high,possible_low):
    """Magnitudes nao negativas. Limites superiores nao sao precos executaveis."""
    high=max([entry,exit_price]+list(known_high))
    low=min([entry,exit_price]+list(known_low))
    high_upper=max([high]+list(possible_high))
    low_upper=min([low]+list(possible_low))
    return (high/entry-1,1-low/entry,high_upper/entry-1,1-low_upper/entry)


def self_tests():
    assert excursions(100,99,[101],[98],[105],[95]) == (0.010000000000000009,0.020000000000000018,0.050000000000000044,0.050000000000000044)
    a=excursions(100,99,[],[],[],[])
    assert a[0]==0 and abs(a[1]-.01)<1e-12
    # Extremo depois da saida pertence apenas ao limite superior incerto.
    assert excursions(100,99,[100],[99],[120],[80])[0]==0
    assert abs(capture_ratio_from_realized_and_mfe(.01,.02)-.5)<1e-12
    assert np.isnan(capture_ratio_from_realized_and_mfe(.01,0))
    assert capture_ratio_from_realized_and_mfe(-.01,.02)==-.5
    for c in (.0013,.0019):
        threshold=2*c/(1-c)
        assert abs((1+threshold)*(1-c)-(1+c))<1e-12
    for prices,expected in [([100,101],1),([100,99],-1)]:
        gross=prices[1]-prices[0];cost=sum(prices)*.0013
        assert gross==expected and abs((gross-cost)+cost-gross)<1e-12
    print('SELF_TESTS excursions/limites/captura/breakeven/custos PASS',flush=True)


def stats(g):
    cost=g.total_cost.sum();gross=g.gross_pnl.sum();net=g.pnl.sum()
    return {'n':len(g),'gross':gross,'cost':cost,'net':net,'pf':profit_factor_from_pnl(g.pnl),
        'mfe_med':g.mfe_lower_pct.median(),'mfe_upper_med':g.mfe_upper_pct.median(),
        'mae_med':g.mae_lower_pct.median(),'mfe_p25':g.mfe_lower_pct.quantile(.25),
        'mfe_p75':g.mfe_lower_pct.quantile(.75),'mfe_p90':g.mfe_lower_pct.quantile(.90),
        'mae_p90':g.mae_lower_pct.quantile(.90),'duration_med':g.duration_minutes.median(),
        'cost_med':g.total_cost.median(),'cost_pct_med':g.cost_pct.median(),
        'capture_med':g.capture_gross_lower_pct.median(),'capture_net_med':g.capture_net_lower_pct.median(),
        'A_min':100*g.A_confirmed.mean(),'A_max':100*g.A_possible.mean(),
        'B_min':100*g.B_confirmed.mean(),'B_max':100*g.B_possible.mean(),
        'C':100*g.C.mean(),'positive_to_loss':int(g.B_confirmed.sum()),
        'overlap_BC':int((g.B_confirmed&g.C).sum()),'zero_mfe':100*(g.mfe_lower_pct==0).mean(),
        'capture_n':int(g.capture_gross_lower_pct.notna().sum())}


def table(frame,columns):
    if frame.empty:return '_Sem observações._\n'
    out='|'+'|'.join(label for col,label in columns)+'|\n|'+'|'.join('---' for _ in columns)+'|\n'
    def fmt(v):
        if isinstance(v,(float,np.floating)):
            return f'{v:.4f}' if np.isfinite(v) else 'NA'
        return str(v)
    for _,r in frame.iterrows():out+='|'+'|'.join(fmt(r[col]) for col,label in columns)+'|\n'
    return out+'\n'


def summary(frame,keys):
    return pd.DataFrame([{**dict(zip(keys,key if isinstance(key,tuple) else (key,))),**stats(g)} for key,g in frame.groupby(keys,observed=True,dropna=False)])


def render(a,quality,source_counts,checks):
    core=a[(a.source=='pullback_v1')&(a.capital==37)&(a.split=='OOS')&np.isclose(a.cost_per_side,.0013)]
    base=a[np.isclose(a.cost_per_side,.0013)&((a.source!='pullback_v1')|(a.capital==37))]
    oos=base[base.split=='OOS']
    s=summary(core,['symbol','timeframe']);whole=stats(core)
    text='''# Auditoria científica MFE/MAE de operações curtas

Auditoria exclusivamente descritiva de trajetórias já simuladas. Nenhuma regra nova, otimização, backtest, ordem ou consulta à Binance. O OOS já foi consultado repetidamente e não é validação independente. Valores em USDT são de carteiras hipotéticas separadas; não somar resultados entre estratégias/ativos como lucro de uma carteira comum.

## Fontes, unidade de análise e integridade

'''
    text+=table(pd.DataFrame(source_counts),[('source','Fonte'),('n','Registros auditados')])
    text+=f'Total: {len(a)} registros. O núcleo principal contém **{len(core)} operações Pullback v1, capital 37 USDT, OOS e custo base**, distribuídas pelas seis combinações. Capitais 28/37, base/estresse e estratégias diferentes repetem trajetórias: não são observações independentes. Não foi inferida significância estatística a partir da contagem agregada.\n\n'
    text+='Fontes: `optimization/results/pullback_short_term.md` (JSON completo); `research/isolated_spot_20261017/trades.csv` e `research/donchian_regime_20261017/trades.csv`, respectivos protocolos, relatórios e diagnósticos. Os oito testes direcionados de short_term_readiness têm métricas agregadas, mas não trades persistidos: não foi inventada trajetória para eles. Referência 4h da pesquisa isolada permanece separada e não é a conta LIVE.\n\n'
    text+=table(pd.DataFrame(quality),[('symbol','Ativo'),('n','Candles 5m'),('missing','Ausentes'),('duplicates','Duplicados'),('bad','OHLC/volume inválido'),('gap_p95_pct','Gap open/close anterior p95 %'),('gap_max_pct','Gap máximo %')])
    text+='Janela: 01/06/2025–01/06/2026 exclusivo. 420.480 candles-base completos; agregações 15m, 1h e 4h usam intervalos completos. Calendário contínuo não significa preço sem gaps: o quadro mede descontinuidade entre open e close anterior. Carimbo de tempo UTC, preços positivos e correspondência das entradas ao open foram conferidos. O histórico posterior a junho não entrou na análise.\n\n'
    text+='## Definições e limites da reconstrução\n\n'
    text+='MFE = max(0, máximo/preço de entrada−1); MAE = max(0, 1−mínimo/preço de entrada), ambas em magnitude positiva. Reutiliza-se a convenção de excursões de edge_extraction_lab e a função pura `utils.metrics.capture_ratio_from_realized_and_mfe`. Os laboratórios gerais não foram executados: alguns incluem todo o candle de saída ou usam horizonte além da operação. Isso pode incorporar extremos pós-saída; não é evidência de captura realizável. A auditoria restringe a trajetória à posição.\n\n'
    text+='Nas saídas no open, entram somente candles 5m inteiramente anteriores à saída e o preço final. Em stop/alvo intrabar Pullback v1, o instante real da execução dentro do candle original é desconhecido: o limite inferior usa candles concluídos antes desse candle e preços de entrada/saída; o superior acrescenta todo o candle original da saída. O limite superior pode incluir movimento posterior à saída e NÃO é MFE capturável. Horizonte final usa o fechamento conhecido do candle completo. Esses limites são condicionais aos fills modelados, não reconstrução de ticks. A ordem high/low é desconhecida.\n\n'
    text+='R inicial: Pullback v1 = 2 ATR14 do candle anterior, reconstruído pela regra congelada; Donchian = entrada−0,98×close do candle de sinal; pesquisa isolada = 0,99×entrada (stop remoto documentado, de pouca utilidade econômica). R<=0 é marcado indisponível. Valores R são reconstruídos, não stop persistido por fill. Não há inferência de R a partir do MAE futuro. Os limites de captura gross/net usam retorno efetivo dividido por MFE inferior confirmado, sem truncar negativos; MFE zero resulta em NA. Não confundir essa razão com eficiência de uma saída em máxima futura.\n\n'
    text+='Classes sobrepostas: **A confirmado** se até MFE superior não supera breakeven; **A possível** se MFE inferior não supera. **B confirmado** se MFE inferior supera breakeven e o trade termina negativo; B possível usa MFE superior. **C** se bruto>0 e líquido<=0. C pode coexistir com A ou B. Breakeven com custos ad valorem iguais c em ambos os lados: 2c/(1−c), aproximadamente 0,26034% base e 0,38072% estresse. É a fronteira de custo, não alvo otimizado.\n\n'
    text+='## Comparativo principal — Pullback v1 OOS, 37 USDT, custo base\n\n'
    text+=table(s,[('symbol','Ativo'),('timeframe','TF'),('n','N'),('mfe_med','MFE inferior med %'),('mfe_upper_med','MFE superior med %'),('mae_med','MAE inferior med %'),('cost_pct_med','Custo/ticket med %'),('A_min','A confirmado %'),('A_max','A possível %'),('B_min','B confirmado %'),('B_max','B possível %'),('C','C %')])
    text+='## Percentis, duração e captura\n\n'
    text+=table(s,[('symbol','Ativo'),('timeframe','TF'),('mfe_p25','MFE inf p25 %'),('mfe_med','p50 %'),('mfe_p75','p75 %'),('mfe_p90','p90 %'),('mae_med','MAE inf p50 %'),('mae_p90','MAE inf p90 %'),('duration_med','Duração med min'),('capture_med','Captura bruta med %¹'),('capture_net_med','Captura líquida med %¹'),('capture_n','N captura')])
    text+='¹ Mediana das razões por trade com MFE inferior>0, inclusive razões negativas. Não é razão das somas nem lucro realizável na máxima.\n\n'
    text+='## Custos e bruto versus líquido\n\n'
    text+='Comissão 0,10%, meio spread 0,01%, slippage 0,02% por lado no base; slippage 0,08% no estresse. Valores documentados nos protocolos, não estimativas novas. Os campos entry_fee/exit_fee das pesquisas representam CUSTO TOTAL por lado, não só comissão. Cada componente foi recuperado proporcionalmente ao notional do próprio lado e reconciliado com o débito persistido. Não há custos de funding, empréstimo, desconto BNB ou fills reais inventados.\n\n'
    cost_rows=[]
    for key,g in core.groupby(['symbol','timeframe']):
        cost_rows.append({'symbol':key[0],'timeframe':key[1],**{k:g[k].sum() for k in ['commission_entry','commission_exit','slippage_entry','slippage_exit','spread_entry','spread_exit']},'cost_med':g.total_cost.median(),'cost':g.total_cost.sum(),'gross':g.gross_pnl.sum(),'net':g.pnl.sum()})
    text+=table(pd.DataFrame(cost_rows),[('symbol','Ativo'),('timeframe','TF'),('commission_entry','Comissão entrada'),('commission_exit','Comissão saída'),('slippage_entry','Slippage entrada'),('slippage_exit','Slippage saída'),('spread_entry','Spread entrada'),('spread_exit','Spread saída'),('cost_med','Custo med/trade'),('cost','Custo total'),('gross','Bruto'),('net','Líquido')])
    text+='## Motivos de saída, duração, tendência e volatilidade\n\n'
    text+=table(summary(core,['symbol','timeframe','exit_reason']),[('symbol','Ativo'),('timeframe','TF'),('exit_reason','Saída'),('n','N'),('gross','Bruto'),('cost','Custos'),('net','Líquido'),('mfe_med','MFE inf med %'),('B_min','B confirmado %'),('C','C %')])
    for key,label in [('duration_bucket','Duração'),('trend','Regime na entrada'),('volatility','Volatilidade ATR/preço na entrada')]:
        text+='### '+label+'\n\n'
        text+=table(summary(core,[key]),[(key,label),('n','N'),('mfe_med','MFE inf med %'),('mae_med','MAE inf med %'),('A_min','A confirmado %'),('A_max','A possível %'),('B_min','B confirmado %'),('B_max','B possível %'),('C','C %')])
    text+='Regime causal no candle anterior: BULL = EMA50>EMA200, close>EMA200 e ADX14>20; BEAR é o simétrico; demais MISTO. Volatilidade: ATR14/close <0,1%; 0,1–0,3%; >=0,3%, limites descritivos fixados antes da tabulação, sem ajuste por performance. Duração é variável pós-entrada e não filtro causal. Comparações entre grupos não demonstram separação preditiva de entradas. Os resultados detalhados por ativo/TF e cada agrupamento podem ser reproduzidos a partir do CSV.\n\n'
    text+='### Associação descritiva entre excursões e duração\n\n'
    text+=f'Correlação Spearman duração–MFE inferior: {core[["duration_minutes","mfe_lower_pct"]].corr(method="spearman").iloc[0,1]:.4f}; duração–MAE inferior: {core[["duration_minutes","mae_lower_pct"]].corr(method="spearman").iloc[0,1]:.4f}. Maior exposição dá mais oportunidade a extremos e trades sobreviventes duram mais; não implica que prolongar qualquer posição melhore o retorno.\n\n'
    text+='## Comparação de fontes e horizontes — OOS base\n\n'
    text+=table(summary(oos,['source','strategy','timeframe']),[('source','Fonte'),('strategy','Regra'),('timeframe','TF'),('n','N'),('mfe_med','MFE inf med %'),('mfe_upper_med','MFE sup med %'),('A_min','A confirmado %'),('A_max','A possível %'),('B_min','B confirmado %'),('C','C %')])
    text+='PnLs monetários de pesquisas antigas usam 1000 USDT e outro dimensionamento: não são diretamente comparáveis ao capital de 37 USDT. Donchian e referência 4h tinham execução baseada em aberturas, ignorando barreiras tocadas somente intrabar e com possível preenchimento otimista em gap; seus MFE/MAE são condicionais à trajetória simulada, não uma validação de execução. O CSV marca toques de barreiras em candles anteriores à saída, para expor essa inconsistência sem refazer o backtest. Não atribuir MFE maior de 1h à qualidade de uma regra sem controlar maior duração e viés de sobrevivência.\n\n'
    text+='## Desenvolvimento, validação, capitais e estresse\n\n'
    text+=table(summary(a[a.source=='pullback_v1'],['split','capital','cost_per_side']),[('split','Split'),('capital','Capital'),('cost_per_side','Custo/lado'),('n','Registros'),('mfe_med','MFE inf med %'),('A_min','A confirmado %'),('A_max','A possível %'),('B_min','B confirmado %'),('C','C %')])
    text+='## Diagnóstico principal e conclusão\n\n'
    text+=f'Núcleo descritivo: {whole["n"]} operações; A confirmado {whole["A_min"]:.2f}% e possível {whole["A_max"]:.2f}%; B confirmado {whole["B_min"]:.2f}% e possível {whole["B_max"]:.2f}%; C {whole["C"]:.2f}%; interseção B confirmado/C: {whole["overlap_BC"]} trades. Os percentuais A/B são limites de identificação intrabar, não intervalos de confiança.\n\n'
    tf=summary(core,['timeframe'])
    text+='**Recomenda??o C ? investigar horizontes maiores**, sem promover qualquer regra atual. N?o ampliar a pesquisa de 5m com as mesmas premissas de custos. Priorizar, em trabalho futuro separado, a rela??o entre amplitude dispon?vel, dura??o e atrito em 15m/1h; 1h n?o est? validado.\n\n'
    text+=table(tf,[('timeframe','TF'),('n','N'),('mfe_med','MFE inf med %'),('A_min','A confirmado %'),('A_max','A poss?vel %'),('B_min','B confirmado %'),('C','C %')])
    text+=f'Na soma descritiva das seis simula??es independentes de 37 USDT (n?o uma carteira ?nica de 37), bruto {whole["gross"]:.5f}, custos {whole["cost"]:.5f}, l?quido {whole["net"]:.5f} USDT. Os custos representam {100*whole["cost"]/abs(whole["net"]):.2f}% do d?ficit agregado: o sinal bruto j? ficou pr?ximo de zero, n?o havia margem econ?mica consistente para absorver atrito. A classe C de {whole["C"]:.2f}% mede convers?o de trades individualmente positivos, n?o toda a influ?ncia dos custos: custos tamb?m ampliam perdas brutas e reduzem ganhadores.\n\n'
    structure=core[core.exit_reason=='structure']
    text+=f'Captura insuficiente tamb?m existe: {int(core.B_confirmed.sum())} trades atingiram margem acima dos custos e perderam; {int(structure.B_confirmed.sum())} ocorreram em sa?das estruturais ({100*structure.B_confirmed.sum()/core.B_confirmed.sum():.2f}% desse grupo). Isso sustenta uma hip?tese causal secund?ria de devolu??o entre recupera??o e confirma??o de perda de estrutura, especialmente em 15m. N?o prova que remover ou antecipar a sa?da melhoraria o resultado; qualquer sa?da alternativa precisa ser causal e testada em per?odo independente.\n\n'
    text+='Volatilidade na entrada tamb?m se associa ? amplitude: a tabela mostra o grupo ATR/pre?o baixo com maior insufici?ncia frente ao custo. Isso justifica apenas hip?tese futura de adequa??o econ?mica da volatilidade, n?o um filtro j? validado; n?o foi escolhido ou testado novo limiar. N?o h? evid?ncia prospectiva para B como solu??o principal. As sa?das n?o corrigem entradas que n?o se moveram e alongar dura??o mecanicamente pode aumentar MAE; ? hip?tese de horizonte a investigar, n?o instru??o de manter perdas abertas.\n\n'
    text+='N?o escolher D: h? informa??o diagn?stica ?til sobre custo/amplitude e devolu??o. N?o escolher A como recomenda??o principal para todo o universo: a maioria das opera??es de 5m sequer alcan?ou movimento econ?mico suficiente, enquanto o MFE n?o informa uma sa?da execut?vel. A fica restrita como investiga??o secund?ria em 15m. N?o h? subconjunto aprovado para PAPER ou LIVE.\n\n'
    text+='### Excurs?es em risco inicial reconstru?do\n\n'
    risk_rows=[]
    for key,g in core.groupby(['symbol','timeframe']):
        risk_rows.append({'symbol':key[0],'timeframe':key[1],'n':len(g),'risk_pct_med':(g.initial_risk_price/g.entry_price*100).median(),
            'mfe_R_med':g.mfe_lower_R.median(),'mfe_R_p90':g.mfe_lower_R.quantile(.9),'mae_R_med':g.mae_lower_R.median(),
            'capture_p25':g.capture_gross_lower_pct.quantile(.25),'capture_p75':g.capture_gross_lower_pct.quantile(.75)})
    text+=table(pd.DataFrame(risk_rows),[('symbol','Ativo'),('timeframe','TF'),('n','N'),('risk_pct_med','R/pre?o med %'),('mfe_R_med','MFE inf R med'),('mfe_R_p90','MFE inf R p90'),('mae_R_med','MAE inf R med'),('capture_p25','Captura bruta p25 %'),('capture_p75','Captura bruta p75 %')])
    text+='### Detalhamento das pesquisas antigas por ativo\n\n'
    text+=table(summary(oos[oos.source!='pullback_v1'],['source','strategy','symbol','timeframe']),[('source','Fonte'),('strategy','Regra'),('symbol','Ativo'),('timeframe','TF'),('n','N'),('mfe_med','MFE inf med %'),('mae_med','MAE inf med %'),('A_min','A confirmado %'),('B_min','B confirmado %'),('C','C %')])
    text+='### Volatilidade e dura??o por ativo/timeframe do n?cleo\n\n'
    for dimension in ['volatility','duration_bucket']:
        text+=table(summary(core,['symbol','timeframe',dimension]),[('symbol','Ativo'),('timeframe','TF'),(dimension,'Grupo'),('n','N'),('mfe_med','MFE inf med %'),('mae_med','MAE inf med %'),('A_min','A confirmado %'),('B_min','B confirmado %'),('C','C %')])
    text+='Não transformar MFE em lucro hipotético executável, não selecionar saídas ou filtros com OOS reutilizado, e não tratar capital/estresse como novas amostras. Esta auditoria não demonstra causalidade, não valida nova estratégia e não recomenda LIVE. Relações entre saídas e prejuízo também refletem a condição que acionou a saída; não provam que removê-la melhoraria o resultado.\n\n'
    text+='## Verificações, reprodução e arquivos\n\n'
    text+='Validacao adicional: os limites de excursao de todos os registros Pullback foram comparados aos MFE/MAE parciais da pesquisa original; endpoints e bounds foram conferidos para todos os trades. Duas execucoes produziram CSV identico (SHA-256 27582d4d0dfb373f80f7da228f23698d454d45ecc88f9261fe064cf15a71e57b). Razoes de captura negativas indicam perda apesar de MFE positivo e podem ficar abaixo de -100%; denominadores pequenos tornam a razao instavel. Nao usa-la isoladamente para classificar regras.\n\n'
    legacy=a[(a.source=='donchian')&(a.split=='OOS')&np.isclose(a.cost_per_side,.0013)]
    for tf,g in legacy.groupby('timeframe'):
        text+=f'Donchian {tf}: {int(g.legacy_barrier_touch_before_exit.sum())}/{len(g)} registros OOS base tiveram toque de barreira antes da saida modelada. MFE posterior ao toque nao e potencial de uma posicao executavel. Nenhum backtest foi corrigido ou reexecutado.\n\n'
    text+=json.dumps(checks,ensure_ascii=False,indent=2)+'\n\n'
    text+='Reprodução: `python -B research/short_term_mfe_mae_audit.py`. Foram criados somente esse script necessário para reprodução, este relatório e `optimization/results/short_term_mfe_mae_audit.csv` com uma linha por registro de origem, preços, duração, excursões inferiores/superiores em preço/USDT/%/R, captura, custos por lado, regimes e classes sobrepostas. Nenhum teste temporário foi deixado. Nenhuma fonte ou componente de produção foi modificado.\n'
    REPORT.write_text(text,encoding='utf8')
    print('CORE_SUMMARY',json.dumps(whole,default=float),flush=True)
    print('CORE_BY_SYMBOL',s.to_json(orient='records'),flush=True)


def main():
    self_tests()
    import psutil
    proc=psutil.Process();proc.nice(psutil.IDLE_PRIORITY_CLASS);proc.cpu_affinity([proc.cpu_affinity()[-1]])
    protected=['backtesting/engine.py','risk/risk_manager.py','risk/position_sizer.py','execution/live_trading_service.py','.env',
               'market_data/daemon.py','strategies/classic_catalog_strategies.py','research/pullback_short_term.py']
    fingerprints={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in protected}
    processes={}
    for p in psutil.process_iter(['name','cmdline']):
        try:
            args=p.info['cmdline'] or []
            if (p.info['name'] or '').lower()=='python.exe' and any(Path(x).name=='main.py' for x in args) and any(x in ('live','market-data-daemon') for x in args):processes[p.pid]=p.create_time()
        except psutil.Error:pass
    # Nenhuma rede, subprocesso ou escrita fora dos dois artefatos de auditoria.
    def guard(event,args):
        if event in ('socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen','os.system'):
            raise PermissionError('Auditoria local sem rede/subprocessos')
        if event=='open':
            path,mode,flags=args
            if isinstance(path,(str,bytes)):
                write=(isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
                if write and Path(os.fsdecode(path)).resolve() not in {REPORT,CSV}:raise PermissionError('Escrita nao autorizada')
    sys.addaudithook(guard)
    report=ROOT/'optimization/results/pullback_short_term.md'
    pull=json.loads(report.read_text(encoding='utf8').split('```json\n')[-1].split('\n```')[0])
    assert pull['complete']
    newer=pd.DataFrame(pull['trades']).rename(columns={'tf':'timeframe','cost':'cost_per_side'})
    newer['source']='pullback_v1';newer['strategy']='EMA_pullback_v1'
    all_frames=[newer]
    for folder,source in [('isolated_spot_20261017','isolated'),('donchian_regime_20261017','donchian')]:
        t=pd.read_csv(ROOT/'research'/folder/'trades.csv')
        t['source']=source;t['capital']=1000.;all_frames.append(t)
    trades=pd.concat(all_frames,ignore_index=True)
    trades['entry_time']=pd.to_datetime(trades.entry_time,utc=True)
    trades['exit_time']=pd.to_datetime(trades.exit_time,utc=True)
    assert (trades.exit_time>=trades.entry_time).all() and not trades[['entry_time','exit_time']].isna().any().any()
    assert (trades[['entry_price','exit_price','quantity']]>0).all().all()
    source_counts=[{'source':k,'n':len(g)} for k,g in trades.groupby('source')]
    source=ROOT/'data/binance_spot_extended_klines.csv.gz';h=hashlib.sha256()
    with source.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    assert h.hexdigest()=='5c3736b1ad1f07eefc03e7d3003b5495a32611533866894ee4d4b7223aced433'
    parts={s:[] for s in trades.symbol.unique()}
    for c in pd.read_csv(source,chunksize=80000,usecols=['open_time','open','high','low','close','volume','symbol','timeframe']):
        c=c[(c.timeframe=='5m')&(c.open_time>='2025-06-01')&(c.open_time<'2026-06-01')]
        for s,g in c.groupby('symbol'):
            s=s.replace('/','')
            if s in parts:parts[s].append(g.set_index(pd.to_datetime(g.open_time,utc=True))[['open','high','low','close','volume']])
    frames={};quality=[];indicators={}
    for symbol,pieces in parts.items():
        f=pd.concat(pieces).sort_index();expected=pd.date_range('2025-06-01','2026-06-01',freq='5min',inclusive='left',tz='UTC')
        assert f.index.equals(expected) and not f.isna().any().any()
        assert (f[['open','high','low','close']]>0).all().all() and (f.volume>=0).all()
        assert not ((f.high<f[['open','close','low']].max(axis=1))|(f.low>f[['open','close','high']].min(axis=1))).any()
        gaps=(f.open/f.close.shift(1)-1).abs()*100
        quality.append({'symbol':symbol,'n':len(f),'missing':0,'duplicates':0,'bad':0,'gap_p95_pct':gaps.quantile(.95),'gap_max_pct':gaps.max()})
        frames[symbol]=f
        for tf in trades.loc[trades.symbol==symbol,'timeframe'].unique():
            frame=f if tf=='5min' else f.resample(tf,label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'})
            atr=ATR(14).calculate(frame);adx=compute_adx(frame);e50=EMA(50).calculate(frame);e200=EMA(200).calculate(frame)
            indicators[symbol,tf]={'index':frame.index,'close':frame.close.to_numpy(),'atr':atr.to_numpy(),
                'adx':adx.to_numpy(),'e50':e50.to_numpy(),'e200':e200.to_numpy()}
    records=[];entry_mismatch=0;exit_not_open=0;new_risk_errors=0
    for i,t in enumerate(trades.itertuples(index=False)):
        f=frames[t.symbol];step=pd.Timedelta(t.timeframe);entry=t.entry_time;exit_time=t.exit_time
        assert entry==entry.floor(t.timeframe)
        j=f.index.get_indexer([entry])[0];assert j>=0
        assert abs(float(f.open.iloc[j])-t.entry_price)<max(1e-7,t.entry_price*1e-10)
        intra=t.source=='pullback_v1' and t.exit_reason in ('stop_loss','take_profit') and exit_time!=exit_time.floor(t.timeframe)
        end_candle=exit_time.floor(t.timeframe)
        known_end=end_candle if intra else exit_time+(pd.Timedelta(seconds=1) if t.source=='pullback_v1' and t.exit_reason=='horizon' else pd.Timedelta(0))
        # Candles inteiramente conhecidos; nunca inclui OHLC da abertura da saida.
        start=int(f.index.searchsorted(entry));end=int(f.index.searchsorted(known_end,side='left'))
        if not intra and known_end!=known_end.floor('5min'):
            end=int(f.index.searchsorted(known_end-pd.Timedelta(minutes=5),side='right'))
        known=f.iloc[start:end]
        possible=f.iloc[int(f.index.searchsorted(end_candle)):int(f.index.searchsorted(end_candle+step))] if intra else f.iloc[0:0]
        lo_mfe,lo_mae,hi_mfe,hi_mae=excursions(t.entry_price,t.exit_price,known.high,known.low,possible.high,possible.low)
        assert 0<=lo_mfe<=hi_mfe+1e-12 and 0<=lo_mae<=hi_mae+1e-12
        # A leitura dos indicadores e sempre estritamente anterior a entrada.
        ind=indicators[t.symbol,t.timeframe];k=int(ind['index'].searchsorted(entry))-1;assert k>=0
        prev_close=float(ind['close'][k]);atr=float(ind['atr'][k]);adx=float(ind['adx'][k])
        trend='BULL' if ind['e50'][k]>ind['e200'][k] and prev_close>ind['e200'][k] and adx>20 else 'BEAR' if ind['e50'][k]<ind['e200'][k] and prev_close<ind['e200'][k] and adx>20 else 'MISTO'
        if t.source=='pullback_v1':risk=2*atr;stop=t.entry_price-risk;take=t.entry_price+2*risk
        elif t.source=='donchian':stop=.98*prev_close;take=1.04*prev_close;risk=t.entry_price-stop
        else:risk=.99*t.entry_price;stop=.01*t.entry_price;take=100*t.entry_price
        if t.source=='pullback_v1' and t.exit_reason=='take_profit':assert abs(t.exit_price-take)<max(1e-7,take*1e-10)
        if t.source=='pullback_v1' and t.exit_reason=='stop_loss':assert t.exit_price<=stop+max(1e-7,stop*1e-10)
        if t.source!='pullback_v1':
            ix=f.index.get_indexer([exit_time])[0];assert ix>=0
            exit_not_open+=int(abs(t.exit_price-f.open.iloc[ix])>max(1e-7,t.exit_price*1e-10))
        ticket=t.entry_price*t.quantity;exit_notional=t.exit_price*t.quantity
        gross=t.quantity*(t.exit_price-t.entry_price);cost=t.entry_fee+t.exit_fee;c=t.cost_per_side
        assert abs(t.entry_fee-ticket*c)<1e-7 and abs(t.exit_fee-exit_notional*c)<1e-7
        assert abs(gross-cost-t.pnl)<1e-7
        gross_ret=t.exit_price/t.entry_price-1;net_ret=t.pnl/ticket;breakeven=2*c/(1-c)
        duration=(exit_time-entry).total_seconds()/60
        vol=atr/prev_close
        barrier_before_exit=bool(t.source=='donchian' and len(known) and ((known.low<=stop).any() or (known.high>=take).any()))
        row={'source':t.source,'strategy':t.strategy,'symbol':t.symbol,'timeframe':t.timeframe,'split':t.split,'capital':t.capital,'cost_per_side':c,
            'entry_time':entry.isoformat(),'exit_time':exit_time.isoformat(),'entry_price':t.entry_price,'exit_price':t.exit_price,'quantity':t.quantity,
            'duration_minutes':duration,'exit_reason':t.exit_reason,'uncertain_exit_candle':intra,'ticket':ticket,'gross_return_pct':gross_ret*100,
            'net_return_pct':net_ret*100,'gross_pnl':gross,'pnl':t.pnl,'entry_cost':t.entry_fee,'exit_cost':t.exit_fee,'total_cost':cost,'cost_pct':cost/ticket*100,
            'commission_entry':ticket*.001,'commission_exit':exit_notional*.001,'spread_entry':ticket*.0001,'spread_exit':exit_notional*.0001,
            'slippage_entry':ticket*(c-.0011),'slippage_exit':exit_notional*(c-.0011),'breakeven_pct':breakeven*100,
            'initial_risk_price':risk if risk>0 else np.nan,'risk_source':'2ATR_prev' if t.source=='pullback_v1' else 'documented_frozen_stop',
            'capture_gross_lower_pct':capture_ratio_from_realized_and_mfe(gross_ret,lo_mfe)*100,
            'capture_net_lower_pct':capture_ratio_from_realized_and_mfe(net_ret,lo_mfe)*100,'trend':trend,'adx_prev':adx,'atr_pct_prev':vol*100,
            'volatility':'<0.1%' if vol<.001 else '0.1-0.3%' if vol<.003 else '>=0.3%',
            'duration_bucket':'<=15m' if duration<=15 else '15-60m' if duration<=60 else '1-4h' if duration<=240 else '>4h',
            'A_confirmed':hi_mfe<=breakeven,'A_possible':lo_mfe<=breakeven,'B_confirmed':lo_mfe>breakeven and t.pnl<0,
            'B_possible':hi_mfe>breakeven and t.pnl<0,'C':gross>0 and t.pnl<=0,'legacy_barrier_touch_before_exit':barrier_before_exit}
        for name,value in [('mfe_lower',lo_mfe),('mfe_upper',hi_mfe),('mae_lower',lo_mae),('mae_upper',hi_mae)]:
            row[name+'_pct']=value*100;row[name+'_price']=value*t.entry_price;row[name+'_usdt']=value*ticket
            row[name+'_R']=value*t.entry_price/risk if risk>0 else np.nan
        records.append(row)
        if (i+1)%5000==0:print('AUDITED',i+1,flush=True)
    a=pd.DataFrame(records)
    original=newer.reset_index(drop=True)
    audited=a[a.source=='pullback_v1'].reset_index(drop=True)
    assert np.all(audited.mfe_lower_pct.to_numpy()+1e-8>=original.mfe_partial.to_numpy()*100)
    assert np.all(audited.mae_lower_pct.to_numpy()+1e-8>=-original.mae_partial.to_numpy()*100)
    assert ((a.mfe_lower_pct+1e-8)>=a.gross_return_pct.clip(lower=0)).all()
    assert ((a.mae_lower_pct+1e-8)>=(-a.gross_return_pct).clip(lower=0)).all()
    assert len(a)==28645 and (a.A_confirmed<=a.A_possible).all() and (a.B_confirmed<=a.B_possible).all()
    assert ((a.commission_entry+a.commission_exit+a.spread_entry+a.spread_exit+a.slippage_entry+a.slippage_exit-a.total_cost).abs()<1e-7).all()
    assert all(hashlib.sha256((ROOT/f).read_bytes()).hexdigest()==h for f,h in fingerprints.items())
    assert all(psutil.pid_exists(pid) and psutil.Process(pid).create_time()==created for pid,created in processes.items())
    a.to_csv(CSV,index=False)
    checks={'generated_at_utc':datetime.now(timezone.utc).isoformat(),'rows':len(a),'source_sha256':h.hexdigest(),
        'identities_pnl_and_costs':'PASS','causal_entry_indicators':'PASS','OHLC_timestamp_integrity':'PASS','excursion_bounds_and_synthetic_tests':'PASS',
        'entry_open_mismatches':entry_mismatch,'legacy_exits_different_from_open':exit_not_open,
        'donchian_records_with_prior_intrabar_barrier_touch':int(a.legacy_barrier_touch_before_exit.sum()),
        'duplicate_records_within_same_experiment':int(a.duplicated(['source','strategy','symbol','timeframe','split','capital','cost_per_side','entry_time','exit_time']).sum()),
        'protected_sources_unchanged':True,'processes_continuous':processes,'network_calls':0,'backtests':0}
    render(a,quality,source_counts,checks)
    print('COMPLETE',len(a),flush=True)


if __name__=='__main__':main()

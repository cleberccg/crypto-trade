"""Pesquisa reproduzivel Pullback v1; somente GET publico antes dos testes.

Executar: python -B research/pullback_short_term.py
Mantido para reproduzir a pesquisa; nao e arquivo temporario nem executor LIVE.
"""
from pathlib import Path
import os
import sys
import logging
import types
import json
import hashlib
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'optimization/results/pullback_short_term.md'
sys.path.insert(0, str(ROOT))


def bootstrap():
    # Processo proprio: nao herda configuracao financeira/segredos do worker.
    for key in list(os.environ):
        if key.upper() not in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','USERPROFILE'}:
            del os.environ[key]
    os.environ.update(DATABASE_URL='sqlite:///:memory:', STAKE_AMOUNT_PCT='0.30',
        SMALL_ACCOUNT_MODE='true', MIN_FREE_USDT_RESERVE='4',
        MIN_OPERATIONAL_STAKE_USDT='7', MAX_OPERATIONAL_STAKE_USDT='10',
        MIN_NOTIONAL_BUFFER_PCT='0.40', MAX_RISK_PER_TRADE_PCT='0.01',
        OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    import dotenv
    dotenv.load_dotenv = lambda *a, **kw: False
    stub = types.ModuleType('utils.logger')
    stub.get_logger = logging.getLogger
    stub.setup_logger = lambda n, **kw: logging.getLogger(n)
    sys.modules['utils.logger'] = stub
    logging.disable(logging.CRITICAL)


def main():
    bootstrap()
    import pandas as pd
    import numpy as np
    import psutil
    import requests
    from backtesting.engine import BacktestEngine, BacktestConfig
    from strategies.base_strategy import BaseStrategy, SignalType, StrategySignal
    from indicators.ema import EMA
    from indicators.atr import ATR
    from research.external_strategy_replication_strategies import compute_adx
    from execution.short_term import LiveSizingAdapter
    proc = psutil.Process()
    proc.nice(psutil.IDLE_PRIORITY_CLASS)
    proc.cpu_affinity([proc.cpu_affinity()[-1]])
    processes = {}
    for p in psutil.process_iter(['name', 'cmdline']):
        try:
            args = p.info['cmdline'] or []
            if (p.info['name'] or '').lower() in ('python.exe','pythonw.exe') and any(Path(a).name == 'main.py' for a in args) and any(a in ('live','market-data-daemon') for a in args):
                processes[p.pid] = p.create_time()
        except psutil.Error:
            pass
    protected = ['risk/risk_manager.py','risk/position_sizer.py','execution/live_trading_service.py',
                 'execution/short_term.py','market_data/daemon.py','strategies/classic_catalog_strategies.py']
    env_stat = (ROOT/'.env').stat()
    hashes = {f: hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in protected}
    def budget():
        assert all(psutil.pid_exists(pid) and psutil.Process(pid).create_time() == created for pid,created in processes.items()), 'Processo original ausente; parar somente pesquisa'
        assert proc.memory_info().rss < 1100*1024**2, 'Orcamento de memoria excedido'
        assert psutil.virtual_memory().available > 1024**3, 'Memoria livre insuficiente'
    s = requests.Session()
    s.trust_env = False
    response = s.get('https://api.binance.com/api/v3/exchangeInfo',
        params={'symbols':'["BTCUSDT","ETHUSDT","SOLUSDT","BNBUSDT"]'}, timeout=20)
    response.raise_for_status()
    info = response.json()
    assert all(x['status']=='TRADING' for x in info['symbols'])
    filters = {x['symbol']:x['filters'] for x in info['symbols']}
    s.close()
    BacktestEngine._write_execution_diagnostic = lambda *a, **kw: None
    # Depois do snapshot publico, nenhuma rede, processo filho ou escrita alheia.
    def guard(event,args):
        if event in ('socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen','os.system'):
            raise PermissionError('Pesquisa offline: operacao proibida')
        if event == 'open':
            name,mode,flags = args
            if isinstance(name,(str,bytes)):
                path = Path(os.fsdecode(name)).resolve()
                if path.name.startswith('.env'):
                    raise PermissionError('Ambiente LIVE proibido')
                write = (isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
                if write and path != REPORT:
                    raise PermissionError('Escrita fora do relatorio')
    sys.addaudithook(guard)

    class Rule(BaseStrategy):
        @property
        def name(self): return 'PullbackTrend_v1'
        def initialize(self): pass
        def calculate(self,df): return df
        def prepare_dataset(self,df,**kw): return df
        def score(self,df): return 1.
        def entry_signal(self,df):
            a=df.iloc[-1]; price=float(a.close)
            return StrategySignal(SignalType.BUY if bool(a.buy) else SignalType.HOLD,
                price,a.name.to_pydatetime(),score=1.,stop_loss=price-2*float(a.atr_prev),
                take_profit=price+4*float(a.atr_prev),trailing_stop_pct=.99)
        def exit_signal(self,df,entry_price):
            a=df.iloc[-1]
            return StrategySignal(SignalType.SELL if bool(a.sell) else SignalType.HOLD,
                float(a.close),a.name.to_pydatetime(),metadata={'exit_reason':'horizon' if bool(a.horizon) else 'structure'})

    class Sizing(LiveSizingAdapter):
        def __init__(self,symbol,capital,cost):
            super().__init__(symbol,filters[symbol],cost)
            self.capital=capital
        def evaluate_trade(self,**kw):
            # Lucros nao elevam a base de sizing; perdas reduzem o saldo real.
            kw['portfolio_value']=min(kw['portfolio_value'],self.capital)
            return super().evaluate_trade(**kw)
        def check_trailing_stop(self,*args):
            return False  # Saidas congeladas: ATR, 2R e estrutura; sem trailing.

    def signals(frame):
        out=frame.copy()
        e20,e50,e200=[EMA(n).calculate(frame) for n in (20,50,200)]
        atr=ATR(14).calculate(frame);adx=compute_adx(frame)
        trend=(e50>e200)&(frame.close>e200)&(adx>20)
        # Regiao inequívoca: low toca EMA20 ou EMA50, close recupera EMA20.
        touch=(frame.low<=e20)|(frame.low<=e50)
        recovery=(frame.low<=e20)&(frame.close>e20)&(frame.close>frame.open)
        out['buy']=(trend&touch&recovery).shift(1,fill_value=False)
        out['sell']=((frame.close<e50)|(e50<=e200)).shift(1,fill_value=False)
        out['buy']=out.buy & ~out.sell
        out['atr_prev']=atr.shift(1)
        out['adx_prev']=adx.shift(1)
        out['regime']=np.where(out.adx_prev>=30,'alta_ADX_30mais','alta_ADX_20a30')
        return out

    def events(frame,step):
        opening=frame.copy()
        opening[['high','low','close']]=np.repeat(frame.open.to_numpy()[:,None],3,axis=1)
        opening['phase']=0
        closing=frame.copy();closing.index=closing.index+step-pd.Timedelta(seconds=1)
        closing['buy']=False;closing['sell']=False;closing['phase']=1
        result=pd.concat([opening,closing]).sort_index()
        result['horizon']=False
        return result

    def run(segment,symbol,capital,cost,warmup):
        result=BacktestEngine(Rule(),BacktestConfig(initial_capital=capital,fee_pct=cost,
            warmup_bars=warmup,conservative_stop_gaps=True),Sizing(symbol,capital,cost)).run(segment,symbol)
        assert abs(sum(t['pnl'] for t in result.trades)-(float(result.equity_curve.iloc[-1])-capital))<1e-6
        return result

    # Verificacoes deterministicas sem arquivos temporarios.
    dates=pd.date_range('2025-01-01',periods=3,freq='5min',tz='UTC')
    synthetic=pd.DataFrame({'open':[100.,90.,90.],'high':[101.,91.,90.],
        'low':[99.,89.,90.],'close':[100.,90.,90.],'volume':1.,'buy':[True,False,False],
        'sell':False,'atr_prev':1.,'adx_prev':25.,'regime':'alta_ADX_20a30'},index=dates)
    ev=events(synthetic,pd.Timedelta(minutes=5));ev.iloc[-1,ev.columns.get_loc('sell')]=True;ev.iloc[-1,ev.columns.get_loc('horizon')]=True
    gap=run(ev,'BNBUSDT',28.,.0013,0)
    assert gap.trades[0]['exit_price']==90., 'Stop em gap otimista'
    synthetic.loc[dates[0],'low']=97.;ev=events(synthetic,pd.Timedelta(minutes=5));ev.iloc[-1,ev.columns.get_loc('sell')]=True
    entry_stop=run(ev,'BNBUSDT',28.,.0013,0)
    assert entry_stop.trades[0]['exit_price']==98. and entry_stop.trades[0]['exit_bar']==1, 'Stop intrabar na entrada ausente'
    synthetic.loc[dates[0],'high']=105.;ev=events(synthetic,pd.Timedelta(minutes=5));ev.iloc[-1,ev.columns.get_loc('sell')]=True
    assert run(ev,'BNBUSDT',28.,.0013,0).trades[0]['exit_price']==98., 'Duplo toque deve favorecer stop'
    synthetic.loc[dates[0],'low']=99.;ev=events(synthetic,pd.Timedelta(minutes=5));ev.iloc[-1,ev.columns.get_loc('sell')]=True
    assert run(ev,'BNBUSDT',28.,.0013,0).trades[0]['exit_price']==104., 'Alvo intrabar incorreto'
    print('SELF_CHECKS gap/entrada/duplo-toque/alvo PASS',flush=True)

    source=ROOT/'data/binance_spot_extended_klines.csv.gz'
    parts={x:[] for x in filters}
    for chunk in pd.read_csv(source,chunksize=80000,usecols=['open_time','open','high','low','close','volume','symbol','timeframe']):
        budget()
        chunk=chunk[(chunk.timeframe=='5m')&(chunk.open_time>='2025-06-01')&(chunk.open_time<'2026-06-01')]
        for symbol,g in chunk.groupby('symbol'):
            key=symbol.replace('/','')
            if key in parts:parts[key].append(g.set_index(pd.to_datetime(g.open_time,utc=True))[['open','high','low','close','volume']])
    frames={};quality=[]
    for symbol,pieces in parts.items():
        f=pd.concat(pieces).sort_index()
        expected=pd.date_range('2025-06-01','2026-06-01',freq='5min',inclusive='left',tz='UTC')
        assert f.index.equals(expected) and not f.isna().any().any()
        assert (f[['open','high','low','close']]>0).all().all() and (f.volume>=0).all()
        assert not ((f.high<f[['open','close','low']].max(axis=1))|(f.low>f[['open','close','high']].min(axis=1))).any()
        frames[symbol]=f
        quality.append({'symbol':symbol,'candles':len(f),'start':str(f.index[0]),'last_open':str(f.index[-1]),'missing':0,'duplicates':0,'invalid':0})
    del parts
    rows=[];trade_records=[]
    combinations=[('BTCUSDT','5min'),('ETHUSDT','5min'),('SOLUSDT','5min'),('BNBUSDT','5min'),('ETHUSDT','15min'),('SOLUSDT','15min')]
    for symbol,tf in combinations:
        budget();frame=frames[symbol]
        if tf=='15min':frame=frame.resample(tf,label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'})
        enriched=signals(frame)
        assert enriched.iloc[:699].equals(signals(frame.iloc[:700]).iloc[:699]), 'Indicadores/sinais nao causais'
        altered=frame.copy();altered.iloc[700:,altered.columns.get_indexer(['open','high','low','close'])]*=1.5
        assert enriched.iloc[:700].equals(signals(altered).iloc[:700]), 'Futuro alterou prefixo'
        step=pd.Timedelta(tf);n=len(frame);cuts=[0,int(n*.6),int(n*.8),n]
        expanded=events(enriched,step)
        for j,split in enumerate(('DEV','VALIDATION','OOS')):
            lo,hi=cuts[j:j+2];warm=500 if lo==0 else min(lo,500)
            start=max(0,lo-warm)
            segment=expanded.iloc[2*start:2*hi].copy()
            # Fechamento de horizonte previamente programado, sem abrir no ultimo candle.
            segment.iloc[-2,segment.columns.get_loc('buy')]=False
            segment.iloc[-1,segment.columns.get_loc('sell')]=True
            segment.iloc[-1,segment.columns.get_loc('horizon')]=True
            warmup=1000
            days=(segment.index[-1]+pd.Timedelta(seconds=1)-segment.index[warmup]).total_seconds()/86400
            for capital in (28.,37.):
                for cost in ([.0013,.0019] if split=='OOS' else [.0013]):
                    budget();adapter=Sizing(symbol,capital,cost)
                    result=BacktestEngine(Rule(),BacktestConfig(initial_capital=capital,fee_pct=cost,warmup_bars=warmup,
                        conservative_stop_gaps=True),adapter).run(segment,symbol,tf)
                    trades=result.trades;pnl=np.array([t['pnl'] for t in trades]);m=result.metrics.to_dict()
                    assert abs(pnl.sum()-(float(result.equity_curve.iloc[-1])-capital))<1e-6
                    regimes={};reasons={};mfe=[];mae=[];durations=[]
                    for t in trades:
                        a,b=t['entry_bar'],t['exit_bar'];p=t['entry_price']
                        # Exclui OHLC do candle da saida: sua sequencia e desconhecida.
                        history=segment.iloc[a:b];closed=history[history.phase==1]
                        favorable=max(p,t['exit_price'],float(closed.high.max()) if len(closed) else p)
                        adverse=min(p,t['exit_price'],float(closed.low.min()) if len(closed) else p)
                        mfe.append(favorable/p-1);mae.append(adverse/p-1)
                        durations.append((t['exit_time']-t['entry_time']).total_seconds()/60)
                        reg=segment.iloc[a].regime
                        regimes.setdefault(reg,[]).append(t['pnl'])
                        reasons.setdefault(t['exit_reason'],[]).append(t['pnl'])
                        trade_records.append({'symbol':symbol,'tf':tf,'split':split,'capital':capital,'cost':cost,
                            **{k:str(v) if k.endswith('_time') else v for k,v in t.items()},'regime':reg,
                            'mfe_partial':mfe[-1],'mae_partial':mae[-1]})
                    gross=sum(t['quantity']*(t['exit_price']-t['entry_price']) for t in trades)
                    total_cost=sum(t['entry_fee']+t['exit_fee'] for t in trades)
                    assert abs(gross-total_cost-pnl.sum())<1e-7
                    def summarize(values):
                        v=np.array(values);loss=-v[v<0].sum()
                        return {'trades':len(v),'net':float(v.sum()),'pf':float(v[v>0].sum()/loss) if loss else None}
                    row={'symbol':symbol,'tf':tf,'split':split,'capital':capital,'cost_per_side':cost,
                        'start':str(segment.index[warmup]),'end':str(segment.index[-1]),'candles':len(frame),
                        'trades':len(trades),'trades_day':len(trades)/days,
                        'pf':m['profit_factor'],'net':float(pnl.sum()),'gross':gross,
                        'expectancy':float(pnl.mean()) if len(pnl) else None,'dd_fraction':m['max_drawdown_pct'],
                        'fees':total_cost*.001/cost,'spread':total_cost*.0001/cost,
                        'slippage':total_cost*(cost-.0011)/cost,'total_cost':total_cost,
                        'mean_minutes':float(np.mean(durations)) if durations else None,
                        'mfe_partial_mean':float(np.mean(mfe)) if mfe else None,'mae_partial_mean':float(np.mean(mae)) if mae else None,
                        'regimes':{k:summarize(v) for k,v in regimes.items()},'exits':{k:summarize(v) for k,v in reasons.items()},
                        'net_without_best':float(pnl.sum()-pnl.max()) if len(pnl) else None,
                        'rejections':adapter.rejected}
                    rows.append(row)
                    print(json.dumps({k:row[k] for k in ('symbol','tf','split','capital','cost_per_side','trades','pf','net','rejections')}),flush=True)
                    write_report(rows,quality,filters,processes,trade_records,complete=False)
    budget()
    assert (ROOT/'.env').stat().st_mtime_ns == env_stat.st_mtime_ns and (ROOT/'.env').stat().st_size == env_stat.st_size
    assert all(hashlib.sha256((ROOT/f).read_bytes()).hexdigest()==h for f,h in hashes.items()), 'Arquivo protegido alterado'
    write_report(rows,quality,filters,processes,trade_records,complete=True)
    print('COMPLETE',len(rows),'runs; protected hashes and process continuity PASS',flush=True)


def write_report(rows,quality,filters,processes,trades,complete):
    text='''# Pullback em Tendência v1 — pesquisa offline

Regras congeladas antes dos resultados: EMA50>EMA200, close>EMA200, ADX14>20; low toca EMA20 ou EMA50 no candle de confirmação, low<=EMA20, close>EMA20 e close>open. Assim, EMA50 é região alternativa dentro do mesmo candle, sem janela retrospectiva otimizada. Entrada na abertura seguinte; stop = abertura - 2 ATR14 do candle fechado; alvo = abertura + 4 ATR14 (2R). Saída estrutural no próximo open após close<EMA50 ou EMA50<=EMA200. Sem trailing, short, alavancagem ou posições simultâneas por teste. Cada combinação/capital é independente; não somar resultados como carteira comum.

Dados: CSV histórico local completo de 01/06/2025 até 01/06/2026 exclusivo; nenhuma barra posterior usada. Agregação 15m com grupos de três barras completas. Splits cronológicos 60% DEV / 20% validação / 20% OOS; warmup 500 candles, indicadores causais calculados com o passado anterior ao split. Esse OOS já foi visto em pesquisas anteriores: validação retrospectiva da regra congelada, não holdout virgem nem validação prospectiva. Nenhuma seleção de parâmetros com OOS.

Execução: reuso de BacktestEngine com abertura seguida por evento de percurso/fechamento de candle (timestamp final menos 1 segundo). Entradas e saídas estruturais somente na abertura; stops/alvos também no candle de entrada. Stop tem precedência quando stop e alvo são tocados no mesmo candle; gap para baixo preenche em min(open,stop), alvos não recebem melhoria por gap. Isso é simulação conservadora com OHLC, sem book nem ordem intrabar conhecida. Drawdown marcado em abertura/fechamento, não pior extremo intrabar; duração da saída intrabar estimada no fim do candle. Capital de referência 28/37 USDT separado, sem usar a carteira real e com base de sizing limitada ao capital inicial (lucros não aumentam o ticket; perdas reduzem caixa).

Custos por lado: taxa taker 0,10% (confirmada na auditoria anterior da conta), meio spread 0,01%, slippage 0,02%; base 0,13%, estresse 0,19% com slippage 0,08%. Spread/slippage são hipóteses, não medição contemporânea. Custo econômico debitado do notional em USDT; não simula precisamente comissão base/BNB/DUST de cada fill. Filtros públicos atuais consultados por GET; LOT_SIZE, MARKET_LOT_SIZE e NOTIONAL via execution/short_term.py. Preço de execução aproxima média exigida em NOTIONAL: aceitação real pode divergir. Taxas específicas promocionais/futuras exigem reconfirmação antes de qualquer ativação.

Sizing: RiskManager e PositionSizer intactos + LiveRiskService._apply_small_account_adjustment pelo adapter existente. Configuração isolada congelada: stake 30%, risco 1%, piso 7 USDT, buffer 40%, reserva 4 USDT; MAX_OPERATIONAL_STAKE_USDT=10 não é teto rígido no código existente. Risco efetivo após piso pode diferir do risco sugerido. Ordens de saída abaixo dos filtros são uma limitação adicional: resultado simulado não certifica liquidação real integral nem ausência de DUST.

Reuso: indicators/ema.py, indicators/atr.py, compute_adx de research/external_strategy_replication_strategies.py, backtesting.engine/metrics e execution/short_term.py. Mudança existente: backtesting/engine.py ganhou conservative_stop_gaps, optativo e false por padrão. Novo código permanente: research/pullback_short_term.py, necessário para reprodução; não é descarte temporário. Único artefato: este relatório, com métricas e trades auditáveis incorporados. Não foi criado executor LIVE, dashboard ou migration. Nenhuma alteração no .env, estratégias existentes, trades 3080/3081 ou processos LIVE.

Verificações embutidas: stop com gap, stop intrabar no candle de entrada, duplo toque stop/alvo, alvo intrabar; invariância de prefixo e perturbação de candles futuros; contabilidade gross-custos=net e patrimônio final-capital=PnL; integridade OHLC, calendário, duplicatas/ausentes; hashes de fontes protegidas e continuidade dos processos ao final. MFE/MAE parciais: extremos dos candles inteiramente concluídos antes da saída mais os preços de entrada/saída; excluem o OHLC do candle de saída para evitar inventar a sequência intrabar. São limites inferiores das excursões em magnitude, não excursões exatas, e não servem para otimizar saídas.

## Resultados

|Ativo|TF|Capital|Split|Custo/lado|Trades|Trades/dia|PF líquido|PnL USDT|Exp./trade|DD %|Taxas|Slippage|Permanência min|
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
'''
    for r in rows:
        text+='|'+ '|'.join(str(x) for x in [r['symbol'],r['tf'],r['capital'],r['split'],r['cost_per_side'],r['trades'],round(r['trades_day'],3),r['pf'],round(r['net'],5),round(r['expectancy'],6) if r['expectancy'] is not None else '-',round(r['dd_fraction']*100,3),round(r['fees'],4),round(r['slippage'],4),round(r['mean_minutes'],1) if r['mean_minutes'] is not None else '-'])+'|\n'
    if complete:
        text+='\n## Diagnóstico e decisão\n\n'
        passed=[]
        for r in rows:
            if r['split']!='OOS' or r['cost_per_side']!=.0013:continue
            matching=[v for v in rows if (v['symbol'],v['tf'],v['capital'])==(r['symbol'],r['tf'],r['capital'])]
            ok=r['trades']>=30 and r['pf']>=1.2 and r['net_without_best']>0 and all(v['net']>0 for v in matching)
            if ok:passed.append((r['symbol'],r['tf'],r['capital']))
            exits=r['exits'];stops=exits.get('stop_loss',{'trades':0,'net':0})
            text+=f"- {r['symbol']} {r['tf']} / {r['capital']} USDT: bruto {r['gross']:.5f}, custos {r['total_cost']:.5f}, líquido {r['net']:.5f}; stops {stops['trades']}/{r['trades']} com PnL {stops['net']:.5f}. Sem melhor trade: {r['net_without_best']}. Regimes e saídas completos no JSON abaixo.\n"
        text+='\nCritérios mínimos congelados: >=30 trades OOS, PF>=1,20, resultado positivo DEV/validação/OOS e estresse, resultado positivo sem o melhor trade. São filtros necessários, não prova de edge; bootstrap e evidência prospectiva seriam necessários para qualquer sobrevivente.\n'
        text+= ('\nHIPÓTESE PROMISSORA apenas para investigação adicional: '+str(passed)+'. Não aprovada LIVE; confiança estatística adicional pendente.\n') if passed else '\n**HIPÓTESE REJEITADA.** Nenhuma combinação satisfez os critérios mínimos. Nenhuma candidata selecionada para validação operacional.\n'
        text+='\nNão executar segunda variante nesta campanha: filtros de entrada/ATR/2R foram congelados e não há justificativa prévia independente suficiente para escolher outra regra após observar o OOS. Resultado por regime é diagnóstico; filtrar retrospectivamente o regime vencedor não cria validação independente. Próxima ação: revisar custos/execução e formular eventual hipótese nova com seleção somente DEV e validação em período prospectivo reservado; não ampliar esta campanha. LIVE permanece NÃO APTO: idempotência BUY sob timeout, reserva compartilhada de capital e validação operacional ainda pendentes. Não usar ativos atribuídos a posições existentes.\n'
    else:text+='\nPesquisa em execução; nenhuma conclusão final.\n'
    payload={'complete':complete,'generated_at_utc':datetime.now(timezone.utc).isoformat(),'quality':quality,'filters':filters,
             'processes':processes,'rows':rows,'trades':trades}
    text+='\n## Evidências completas\n\n```json\n'+json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+'\n```\n'
    REPORT.write_text(text,encoding='utf8')


if __name__=='__main__':
    main()

"""Frozen Bollinger re-entry experiment. Offline only; no live executor.
Run: .venv/Scripts/python.exe -B research/mean_reversion_spot.py
"""
from pathlib import Path
import sys, os, json, hashlib
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from research.pullback_short_term import bootstrap
bootstrap()
import pandas as pd
import numpy as np
import psutil
from indicators.bollinger import BollingerBands
from indicators.atr import ATR
from research.external_strategy_replication_strategies import compute_adx
from execution.short_term import LiveSizingAdapter
OUT=ROOT/'research/mean_reversion_spot_20261019'

PROTOCOL={'bb':[20,2,0],'adx_period':14,'adx_max_exclusive':20,'stop_atr':2,
 'timeout_bars':20,'confirmation':'previous close below previous lower; current close >= current lower and <= upper',
 'bear_veto':'close < SMA200 AND SMA200 < SMA200.shift(20)',
 'mean_exit':'closed close >= current middle; next open',
 'entry':'next open after confirmation; no entry if already >= last known middle',
 'stop':'fixed entry minus 2 ATR14 confirmation; gap min(open,stop); intrabar stop precedes mean/timeout next open',
 'capital':[28,37],'costs_per_side':[.0013,.0019],'splits':[.6,.2,.2],
 'promotion':'all splits and stress net>0; OOS>=30; OOS net excluding best3>0; no exit filter failures; independent unseen evidence required',
 'variant_count':1,'position_limit':1}

def signals(f):
 b=BollingerBands(20,2).calculate(f);s=f.close.rolling(200).mean()
 out=f.copy();out['middle']=b.middle;out['atr']=ATR(14).calculate(f);out['adx']=compute_adx(f)
 bear=(f.close<s)&(s<s.shift(20))
 out['regime']=np.where(f.close>=s,'above_SMA200',np.where(s>=s.shift(20),'below_rising_SMA200','persistent_bear'))
 out['buy']=(f.close.shift(1)<b.lower.shift(1))&(f.close>=b.lower)&(f.close<=b.upper)&(out.adx<20)&~bear
 return out

def stop_fill(open_price,low,stop):
 return min(open_price,stop) if low<=stop else None

def simulate(f,lo,hi,symbol,capital,cost,filters):
 adapter=LiveSizingAdapter(symbol,filters,cost);cash=capital;pos=None;trades=[];curve=[capital];exit_fail=0
 step=f.index[1]-f.index[0]
 for i in range(max(lo,220),hi):
  a=f.iloc[i];prev=f.iloc[i-1];when=f.index[i]
  if pos is None and i<hi-1 and bool(prev.buy) and a.open<prev.middle:
   entry=float(a.open);stop=entry-2*float(prev.atr)
   if stop>0:
    try:
     # Target is a sizing-only reference, no fixed take-profit executed.
     r=adapter.evaluate_trade(portfolio_value=min(cash,capital),entry_price=entry,stop_loss=stop,
       take_profit=float(prev.middle),min_risk_reward_ratio=(float(prev.middle)-entry)/(entry-stop),strategy_score=1.)
     q=r.quantity;cash-=q*entry*(1+cost)
     assert cash>=4-1e-8
     pos={'entry':entry,'q':q,'stop':stop,'bar':i,'time':str(when),'mfe':0.,'mae':0.,'regime':prev.regime}
    except ValueError:pass
  if pos is not None:
   p=pos;exit_price=None;reason=None;exit_time=when
   # Gap stop dominates pending close-based exit. Intrabar stop checked only after open exits.
   if a.open<=p['stop']:exit_price=float(a.open);reason='gap_stop'
   elif i>p['bar'] and (prev.close>=prev.middle or i-p['bar']>=20):
    exit_price=float(a.open);reason='mean' if prev.close>=prev.middle else 'timeout'
   else:
    exit_price=stop_fill(float(a.open),float(a.low),p['stop'])
    if exit_price is not None:reason='stop';exit_time=when+step
   if exit_price is None and i==hi-1:exit_price=float(a.close);reason='horizon';exit_time=when+step
   if exit_price is not None:
    # Exclude ambiguous exit-candle extremes; include actual entry/exit endpoints.
    mfe=max(p['mfe'],exit_price/p['entry']-1);mae=min(p['mae'],exit_price/p['entry']-1)
    try:adapter.validate_quantity(p['q'],exit_price)
    except ValueError:exit_fail+=1
    gross=p['q']*(exit_price-p['entry']);fees=p['q']*(p['entry']+exit_price)*cost;net=gross-fees
    cash+=p['q']*exit_price*(1-cost)
    trades.append({'entry_time':p['time'],'exit_time':str(exit_time),'entry':p['entry'],'exit':exit_price,'quantity':p['q'],
     'gross':gross,'cost':fees,'net':net,'reason':reason,'regime':p['regime'],'minutes':(exit_time-pd.Timestamp(p['time'])).total_seconds()/60,
     'mfe_lower':mfe,'mae_lower':mae})
    pos=None
   else:
    p['mfe']=max(p['mfe'],float(a.high)/p['entry']-1);p['mae']=min(p['mae'],float(a.low)/p['entry']-1)
  curve.append(cash+(pos['q']*float(a.close)*(1-cost) if pos else 0))
 assert pos is None
 v=np.array([t['net'] for t in trades]);g=sum(t['gross'] for t in trades);c=sum(t['cost'] for t in trades)
 assert abs(cash-capital-v.sum())<1e-8 and abs(g-c-v.sum())<1e-8
 eq=np.array(curve);dd=float(np.max(1-eq/np.maximum.accumulate(eq)))
 def stats(values):
  v=np.array(values);loss=-v[v<0].sum()
  return {'trades':len(v),'net':float(v.sum()),'pf':float(v[v>0].sum()/loss) if loss else None}
 return {'trades':len(v),'trades_day':len(v)/((f.index[hi-1]+step-f.index[max(lo,220)]).total_seconds()/86400),
  'pf':stats(v)['pf'],'gross':g,'net':float(v.sum()),'expectancy':float(v.mean()) if len(v) else None,
  'win_rate':float((v>0).mean()) if len(v) else None,'dd':dd,'fees':c*.001/cost,'spread':c*.0001/cost,'slippage':c*(cost-.0011)/cost,
  'mean_minutes':float(np.mean([t['minutes'] for t in trades])) if trades else None,
  'mfe_lower_mean':float(np.mean([t['mfe_lower'] for t in trades])) if trades else None,
  'mae_lower_mean':float(np.mean([t['mae_lower'] for t in trades])) if trades else None,
  'net_without_best3':float(v.sum()-np.sort(v)[-3:].sum()),'rejections':adapter.rejected,'exit_filter_failures':exit_fail,
  'regimes':{r:stats([t['net'] for t in trades if t['regime']==r]) for r in sorted(set(t['regime'] for t in trades))},'fills':trades}

def main():
 OUT.mkdir(exist_ok=True)
 (OUT/'protocol.json').write_text(json.dumps(PROTOCOL,indent=2),encoding='utf8')
 proc=psutil.Process();proc.nice(psutil.IDLE_PRIORITY_CLASS);proc.cpu_affinity([proc.cpu_affinity()[-1]])
 protected=['risk/risk_manager.py','risk/position_sizer.py','execution/live_trading_service.py','execution/short_term.py','backtesting/engine.py','main.py','.env']
 env_stat=(ROOT/'.env').stat()
 hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in protected}
 processes={}
 for p in psutil.process_iter(['name','cmdline']):
  try:
   args=p.info['cmdline'] or []
   if (p.info['name'] or '').lower() in ('python.exe','pythonw.exe') and any(Path(a).name=='main.py' for a in args):processes[p.pid]=p.create_time()
  except psutil.Error:pass
 def guard(event,args):
  if event in ('socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen','os.system'):raise PermissionError('Offline experiment')
  if event=='open' and isinstance(args[0],(str,bytes)):
   path=Path(os.fsdecode(args[0])).resolve();mode=args[1];flags=args[2]
   if path.name.startswith('.env'):raise PermissionError('LIVE env blocked')
   write=(isinstance(mode,str) and any(c in mode for c in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
   if write and not path.is_relative_to(OUT):raise PermissionError('Write outside experiment')
 sys.addaudithook(guard)
 info=json.loads((ROOT/'research/isolated_spot_20261017/exchange_info.json').read_text())
 filters={s['symbol']:s['filters'] for s in info['symbols']}
 source=ROOT/'data/binance_spot_extended_klines.csv.gz';parts={s:[] for s in ('ETHUSDT','SOLUSDT')};inventory={}
 for chunk in pd.read_csv(source,chunksize=80000):
  assert proc.memory_info().rss<1100*1024**2
  chunk=chunk[chunk.timeframe=='5m']
  for s,g in chunk.groupby('symbol'):
   key=s.replace('/','')
   if key in parts:
    old=inventory.get(key,{'start':str(g.open_time.min()),'end':str(g.open_time.max()),'post_20260601':0})
    old['start']=min(old['start'],str(g.open_time.min()));old['end']=max(old['end'],str(g.open_time.max()));old['post_20260601']+=int((g.open_time>='2026-06-01').sum());inventory[key]=old
    g=g[(g.open_time>='2025-06-01')&(g.open_time<'2026-06-01')]
    if len(g):parts[key].append(g.set_index(pd.to_datetime(g.open_time,utc=True))[['open','high','low','close','volume']])
 rows=[];quality=[]
 for symbol,pieces in parts.items():
  base=pd.concat(pieces).sort_index();expected=pd.date_range('2025-06-01','2026-06-01',inclusive='left',freq='5min',tz='UTC')
  assert base.index.equals(expected) and not base.isna().any().any()
  assert (base[['open','high','low','close']]>0).all().all() and (base.volume>=0).all()
  assert ((base.high>=base[['open','close','low']].max(axis=1))&(base.low<=base[['open','close','high']].min(axis=1))).all()
  quality.append({'symbol':symbol,'rows':len(base),'missing':0,'duplicates':0,'invalid':0})
  for tf in ('15min','1h'):
   f=base.resample(tf,label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'})
   enriched=signals(f);pd.testing.assert_frame_equal(enriched.iloc[:700],signals(f.iloc[:700]))
   altered=f.copy();altered.iloc[700:,altered.columns.get_indexer(['open','high','low','close'])]*=1.5
   pd.testing.assert_frame_equal(enriched.iloc[:700],signals(altered).iloc[:700])
   n=len(f);cuts=[0,int(n*.6),int(n*.8),n]
   for j,split in enumerate(('DEV','VALIDATION','OOS')):
    for cap in (28.,37.):
     for cost in ([.0013,.0019] if split=='OOS' else [.0013]):
      r=simulate(enriched,cuts[j],cuts[j+1],symbol,cap,cost,filters[symbol])
      r.update(symbol=symbol,tf=tf,split=split,capital=cap,cost_per_side=cost,start=str(f.index[max(cuts[j],220)]),end_exclusive=str(f.index[cuts[j+1]-1]+pd.Timedelta(tf)))
      rows.append(r);print(json.dumps({k:r[k] for k in ('symbol','tf','split','capital','cost_per_side','trades','pf','net')}),flush=True)
 assert stop_fill(90,89,98)==90 and stop_fill(100,97,98)==98 and stop_fill(100,99,98) is None
 # Read bytes via pre-opened comparisons is forbidden for env by hook: compare stat separately.
 for p,h in hashes.items():
  if p!='.env':assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h
 assert all(psutil.pid_exists(pid) and psutil.Process(pid).create_time()==t for pid,t in processes.items())
 assert (ROOT/'.env').stat().st_mtime_ns==env_stat.st_mtime_ns and (ROOT/'.env').stat().st_size==env_stat.st_size
 payload={'protocol':PROTOCOL,'inventory':inventory,'quality':quality,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'rows':rows,
 'verification':{'causality':True,'accounting':True,'gap_stop':True,'protected_source_hashes':True,'process_continuity':True,'env_stat_unchanged':True},'protected_initial_hashes':hashes}
 (OUT/'results.json').write_text(json.dumps(payload,indent=2,allow_nan=False),encoding='utf8')
 write_report(payload)
 print('COMPLETE',flush=True)



def self_checks():
 filters=[{'filterType':'LOT_SIZE','minQty':'0.001','maxQty':'99999','stepSize':'0.001'},
 {'filterType':'MARKET_LOT_SIZE','minQty':'0','maxQty':'99999','stepSize':'0'},
 {'filterType':'NOTIONAL','minNotional':'5','maxNotional':'999999','applyMinToMarket':True,'applyMaxToMarket':False}]
 idx=pd.date_range('2025-01-01',periods=246,freq='15min',tz='UTC')
 f=pd.DataFrame({'open':100.,'high':101.,'low':99.,'close':100.,'volume':1.,'middle':104.,'atr':1.,'adx':15.,'regime':'above_SMA200','buy':False},index=idx)
 f.loc[idx[219],'buy']=True
 # Stop occurs during entry candle, no sequence inference from high.
 f.loc[idx[220],'low']=97.;f.loc[idx[220],'high']=110.
 r=simulate(f,220,246,'ETHUSDT',28.,.0013,filters)
 assert r['fills'][0]['exit']==98 and r['fills'][0]['reason']=='stop'
 assert r['fills'][0]['mfe_lower']==0
 f.loc[idx[220],['low','high']]=[99.,101.]
 f.loc[idx[221],['open','low','high','close']]=[90.,89.,91.,90.]
 r=simulate(f,220,246,'ETHUSDT',28.,.0013,filters)
 assert r['fills'][0]['exit']==90 and r['fills'][0]['reason']=='gap_stop'
 f.loc[idx[221],['open','low','high','close']]=[100.,99.,101.,100.]
 r=simulate(f,220,246,'ETHUSDT',28.,.0013,filters)
 assert r['fills'][0]['reason']=='timeout' and r['fills'][0]['minutes']==300
 f.loc[idx[221],'close']=105.;f.loc[idx[221],'high']=106.
 f.loc[idx[222],'open']=103.
 r=simulate(f,220,246,'ETHUSDT',28.,.0013,filters)
 assert r['fills'][0]['reason']=='mean' and r['fills'][0]['exit']==103
 # No entry above the known mean, no entry in the last bar, no concurrent entries.
 f.loc[idx[220],'open']=105.
 assert simulate(f,220,246,'ETHUSDT',28.,.0013,filters)['trades']==0
 f.loc[idx[220],'open']=100.;f['buy']=True
 r=simulate(f,220,246,'ETHUSDT',28.,.0013,filters)
 fills=r['fills']
 assert all(pd.Timestamp(b['entry_time'])>=pd.Timestamp(a['exit_time']) for a,b in zip(fills,fills[1:]))
 assert stop_fill(90,89,98)==90 and stop_fill(100,97,98)==98 and stop_fill(100,99,98) is None
 print('SELF_CHECKS PASS: entry stop, gap, timeout, next-open mean, entry veto, concurrency, accounting')


def write_report(payload):
 rows=payload['rows']
 def fmt(x):return '-' if x is None else f'{x:.6f}' if isinstance(x,float) else str(x)
 text='''# Reversao a media Spot — protocolo unico, 19/10/2026

**Conclusao: REJEITADA.** Nenhuma combinacao passa os requisitos. Nao criar segunda variante, nao promover para PAPER operacional ou LIVE.

## Regras congeladas e justificativa

Bollinger20 com 2 desvios populacionais (ddof=0), ATR14 Wilder e ADX14 existentes. O candle imediatamente anterior deve fechar abaixo de sua banda inferior; o candle de confirmacao posterior fecha dentro das suas bandas (inclusive bordas), com ADX<20. Veto de baixa persistente: close<SMA200 E SMA200 descendente comparada a 20 barras antes. Sem RSI ou volume. Cada sinal so vale para a abertura seguinte; nao existe armado indefinido nem reentrada sem nova confirmacao. Nao entrar se open>=media central conhecida, pois o objetivo ja foi alcancado no gap.

Entrada no proximo open, stop fixo open−2 ATR do candle confirmado; 2 ATR concede uma amplitude moderada sem usar resultados para escolher o multiplicador. Saida por close>=media central atual, no proximo open, sem presumir fill exatamente na media. Timeout no open apos 20 candles de permanencia: uma janela Bollinger, 5h em 15m e 20h em 1h; nao sao exposicoes temporais iguais. Sem trailing ou alvo fixo. Gap abaixo do stop executa no open; stop intrabar executa no stop. Gap stop precede saida pendente; saida de media/timeout no open precede movimentos intrabar posteriores. Se low toca stop e close alcanca media no mesmo candle, stop vence. Forca fechamento no ultimo close de cada split, proibindo ultima entrada. Duracao de stop intrabar aproximada no fim do candle. Sem short/alavancagem, no maximo uma posicao por simulacao e nenhum compartilhamento de capital entre cenarios. Nao somar os resultados como carteira.

## Inspecao, reuso e execucao

Reutilizados BollingerBands, ATR, compute_adx, LiveSizingAdapter e seu ajuste SMALL_ACCOUNT_MODE real, RiskManager/PositionSizer intactos e bootstrap isolado da pesquisa Pullback. BacktestEngine foi inspecionado: o mecanismo de eventos de Pullback permite stop intrabar, mas nao oferece timeout dependente da entrada e media dinamica nesta interface sem adaptacoes. O pequeno simulador local explicita esses eventos, mantendo formulas e dimensionamento existentes. Take-profit passado ao risco e apenas a media conhecida como referencia para dimensionamento, com RR inferido dos niveis via parametro publico; nao se executa alvo fixo. Stop usado e o stop congelado da hipotese.

Sizing: stake30%, risco1%, reserva4 USDT, piso7, buffer notional40%, parametro max_operational10 nao e teto rigido no adaptador existente. Lucros nao aumentam base de sizing; perdas reduzem saldo. Caixa debita compra e custos, sem emprestimo. Snapshot real de exchangeInfo de 17/10/2026 reutilizado de isolated_spot_20261017; LOT_SIZE, MARKET_LOT_SIZE e NOTIONAL conferidos na entrada e saida. Nao e um historico de filtros vigentes em cada data; preco simulado aproxima media do filtro NOTIONAL. Comissao em USDT equivalente, sem modelar DUST/comissao em base/BNB. Falha de filtro de saida seria bloqueio operacional, mesmo com PnL contabilizado; contagem abaixo.

Custos/lado: taxa taker assumida 0,10% conforme auditoria anterior, meio spread 0,01%, slippage0,02% (total0,13%). Estresse: slippage0,08%, total0,19%. Custo debitado proporcionalmente aos notionals de entrada/saida, nao aplicado duas vezes no preco. Slippage e spread sao hipoteses conservadoras para tickets pequenos, nao medicao de book ou garantia de fill. Nao houve consulta autenticada nem conexao de rede no experimento.

## Periodos e qualidade

Fonte data/binance_spot_extended_klines.csv.gz. Janela 01/06/2025 00:00 UTC a 01/06/2026 exclusivo. Cada ativo tem 105120 barras completas de 5m; agregado em 35040 barras15m e 8760 barras1h. Calendario exato, OHLC positivo/coerente, volume nao negativo, sem ausentes, duplicatas ou NaN; sem interpolacao. Integridade estrutural nao comprova procedencia economica tick a tick. Hash fonte e inventario total no results.json.

Divisao cronologica 60% DEV / 20% VALIDATION / 20% OOS. Warmup220 barras em DEV; splits seguintes usam indicadores calculados causalmente com passado anterior, sem transferir posicoes ou saldo. Datas exatas por execucao na tabela. As mesmas datas ja foram usadas por Donchian e Pullback: OOS aqui e retrospectivo/exploratorio, nao validacao independente. O arquivo contem linhas posteriores a junho/2026 (inventario abaixo); relatórios anteriores as reservam. Como a regra falha no desenvolvimento/validacao e em custos, nao se consome essa reserva para tentar salva-la. Nao foi comprovada virgindade global desse periodo em todas as pesquisas do repositorio; apenas disponibilidade e reserva documentadas. Nenhum indicador ou metrica usa linhas posteriores ao corte.

'''
 text+='Inventario local (somente limites e contagem, nao resultados posteriores): `'+json.dumps(payload['inventory'])+'`.\n\n'
 text+='## Todas as execucoes\n\n|Ativo|TF|Capital|Split|Custo/lado|Inicio UTC|Fim exclusivo UTC|Trades|Por dia|PF net|Bruto|Liquido|Exp/trade|Win %|DD %|Minutos|MFE inferior %|MAE inferior %|Taxas|Spread|Slippage|Rejeicoes|Falha saida|Sem melhores3|\n|'+ '|'.join(['---']*24)+'|\n'
 for r in rows:
  vals=[r['symbol'],r['tf'],r['capital'],r['split'],r['cost_per_side'],r['start'],r['end_exclusive'],r['trades'],r['trades_day'],r['pf'],r['gross'],r['net'],r['expectancy'],None if r['win_rate'] is None else r['win_rate']*100,r['dd']*100,r['mean_minutes'],None if r['mfe_lower_mean'] is None else r['mfe_lower_mean']*100,None if r['mae_lower_mean'] is None else r['mae_lower_mean']*100,r['fees'],r['spread'],r['slippage'],r['rejections'],r['exit_filter_failures'],r['net_without_best3']]
  text+='|'+'|'.join(map(fmt,vals))+'|\n'
 text+='\nDD marcado a fechamento, com custo estimado de liquidacao, nao extremo intrabar. MFE e MAE sao limites inferiores em magnitude: candles integralmente anteriores a saida e endpoints; excluem candle ambiguo de saida, inclusive horizonte. Nao representam excursao exata nem potencial capturavel. Trades, horarios, motivos e custos auditaveis em results.json.\n\n## Regimes de entrada — OOS base, 37 USDT\n\n'
 for r in rows:
  if r['split']=='OOS' and r['capital']==37 and r['cost_per_side']==.0013:
   text+=f"- {r['symbol']} {r['tf']}: `{json.dumps(r['regimes'])}`.\n"
 text+='\nRegimes definidos causalmente pelo preco/SMA200 e inclinacao da SMA; baixa persistente excluida antes de avaliar resultados. Nao selecionar retrospectivamente o grupo vencedor.\n\n## Comparacao 15m versus 1h e decisao\n\n15m gera mais operacoes, mas perde liquido nos dois ativos: ETH fica praticamente no zero bruto (+0,00574 USDT com37), enquanto SOL ja perde antes de custos (?0,12713 USDT). 1h reduz frequencia e atrito; ETH tem apenas 3 trades OOS e lucro de cerca de um centavo com37 USDT, que vira perda sob estresse; SOL tambem perde. Nenhum OOS chega ao minimo de30 trades. Aumentar de28 para37 amplia exposicao e perdas monetarias sem resolver expectativa. Os filtros permitem os tickets simulados; isso nao estabelece viabilidade economica nem acesso ao saldo de posicoes existentes. Os cenarios usam carteiras hipoteticas livres, sem ativos de ETH3080/BNB3081.\n\nCriterios fixos: todos splits e estresse positivos, >=30 trades OOS, resultado positivo removendo melhores3, nenhuma falha de saida e evidencia independente para promocao. Todos rejeitados. Nao se afirma ausencia universal de reversao: rejeita-se esta regra neste modelo de custos/amostra. Sem p-valores ou alegacao de superioridade estatistica.\n\n## Comparacao com pesquisas anteriores\n\nPullback v1, OOS base15m com37 USDT: ETH67 trades, PF0,6151, net−1,3625; SOL89 trades, PF0,4147, net−2,7778 (optimization/results/pullback_short_term.md). Reversao tem25 trades por ativo e perdas menores em dinheiro, mas menos exposicao/frequencia; isso nao demonstra superioridade. Periodo geral coincide, warmup e regras diferem; comparacao descritiva, sem combinar trades ou amostras. Pullback nao avaliou1h na matriz principal.\n\nDonchian (research/donchian_regime_20261017): resultados principais usam1000 USDT e dimensionamento distinto; teste pequeno de28 USDT teve zero operacoes por bloqueio de lote/notional nas combinacoes ETH/SOL15m/1h. Nao ha resultado equivalente37 USDT nessa tabela. Execucao antiga ignorava toques somente intrabar e podia favorecer gaps; auditoria posterior confirmou limitacoes. Nao comparar PnL absoluto nem PF como competicao controlada. Nenhuma dessas referencias comprova edge executavel.\n\n## Referencias\n\n[Kitron e Wengrowicz2026](https://arxiv.org/abs/2608.21888) mede reversao direcional em15min, mas reporta edge bruto pequeno frente a custos spot; nao valida esta regra Bollinger. [Bollinger Bands under Varying Market Regimes](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5775962): acesso bloqueado403 nesta sessao; conteudo nao verificado e nenhuma conclusao atribuida. Referencias motivam hipotese, nao rentabilidade da conta.\n\n## Arquivos e verificacoes\n\nCriados apenas research/mean_reversion_spot.py (reproducao e testes permanentes), esta pasta/protocol.json (regras anteriores aos resultados), results.json (metricas, fills, qualidade e hashes) e REPORT.md. Preservados fontes e alteracoes preexistentes, RiskManager/PositionSizer, motor, LIVE, .env e dados. O pytest atualizou o arquivo preexistente .coverage como artefato de verificacao; nao foi removido. Nenhum temporario, migration, executor, ordem ou atualizacao de banco. Processo cientifico bloqueia rede/subprocessos e escrita fora desta pasta; uma CPU, prioridade Idle. Hashes de fontes protegidas e continuidade dos processos conferidos.\n\nTestes embutidos: stop no candle da entrada, gap, media no proximo open, timeout20, veto de gap acima da media, concorrencia, identidades contabeis; 48 testes pytest de indicadores, risco e short_term passaram; prefixo e perturbacao de futuro conferidos nos quatro datasets; integridade OHLC e calendario e contabilidade nas32 execucoes. Comando de regressao: python -B research/mean_reversion_spot.py --self-test. Comando de reproducao completa: python -B research/mean_reversion_spot.py.\n\nProxima acao: encerrar esta hipotese e preservar periodo reservado; nao otimizar indicadores ou criar segunda variante. Se houver pesquisa futura, formular hipotese independente e protocolo prospectivo antes de acessar holdout. Sem aptidao LIVE; bloqueios operacionais existentes nao foram resolvidos ou reavaliados nesta tarefa.\n'
 (OUT/'REPORT.md').write_text(text,encoding='utf8')

if __name__=='__main__':
 if '--self-test' in sys.argv:self_checks()
 elif '--report-only' in sys.argv:write_report(json.loads((OUT/'results.json').read_text(encoding='utf8')))
 else:
  self_checks()
  main()

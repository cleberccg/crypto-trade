import { Alert, Chip, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../api/client";
import { money, stamp } from "../api/live";
import { MetricGrid } from "./MetricGrid";
import { SimpleTable } from "./SimpleTable";

type Condition = {name:string;left:number|boolean|null;operator:string;right:number|boolean|null;passed:boolean|null};
type Evaluation = {at:string;candle_at:string;strategy:string;version:string;symbol:string;timeframe:string;price:number|null;indicators:{sma?:number|null;sma_previous?:number|null;sma_slope?:number|null;adx?:number|null;adx_threshold?:number|null;regime_bull?:boolean|null};entry_conditions:Condition[];exit_conditions:Condition[];signal:string;reason:string;position:string;exit_pending:boolean};
type Market = {at:string;available:{symbol:string;timeframe:string}[];inventory:{count:number;first_at:string|null;last_at:string|null};inventory_at:string;latest:({open_time:string;closes_at:string;created_at:string;state:string;open:number;high:number;low:number;close:number;volume:number})|null;missing_expected_bars:number|null;expected_closed_available:boolean;expected_closed_open_at:string;gaps_in_recent_sample:number;audited_bars:number;note:string};
type Services = {at:string;note:string;daemon_report_at:string|null;services:{name:string;state:string;processes:{pid:number;started_at:string}[];last_activity:string|null;age_seconds:number|null;last_known_activity:string|null;note:string}[];daemon_contexts:{symbol:string;timeframe:string;last_execution:string;last_candle_persisted:string;last_cycle_inserted:number;gaps_filled:number;failures:number;retries:number}[];errors:{at:string;first_at?:string;source:string;message:string;count?:number}[]};
const num = (v:unknown) => v == null ? "Indisponível" : typeof v === "boolean" ? String(v) : Number(v).toLocaleString("pt-BR",{maximumFractionDigits:12});
const checks = (rows:Condition[]) => rows.map(r=>({Condição:r.name,Valor:num(r.left),Comparação:r.operator,Referência:num(r.right),Resultado:r.passed == null ? "INDISPONÍVEL" : r.passed ? "ATENDIDO" : "NÃO ATENDIDO"}));

export function OperationalPanels({section,events=[]}:{section:number;events?:Array<{at:string;symbol:string;strategy:string;detail:string}>}) {
  const [context,setContext] = useState("BNB/USDT|4h");
  const [symbol,timeframe] = context.split("|");
  const params = new URLSearchParams({symbol,timeframe});
  const market = useQuery({queryKey:["live-market",context],queryFn:()=>apiGet<Market>(`/live/market?${params}`),refetchInterval:30000,enabled:section===1});
  useEffect(()=>{
    const available = market.data?.available;
    if (available?.length && !available.some(p=>`${p.symbol}|${p.timeframe}`===context)) setContext(`${available[0].symbol}|${available[0].timeframe}`);
  },[market.data,context]);
  const engine = useQuery({queryKey:["live-engine"],queryFn:()=>apiGet<{latest:Evaluation|null;history:Evaluation[];note:string}>("/live/engine"),refetchInterval:30000,enabled:section===2});
  const services = useQuery({queryKey:["live-services"],queryFn:()=>apiGet<Services>("/live/services"),refetchInterval:30000,enabled:section===4 || section===0});
  const last = engine.data?.latest;
  const stale = last ? Date.now()-Date.parse(last.at)>90000 : true;
  if(section===0) return <Paper sx={{p:2,mb:2}}><Typography variant="h6">Estado operacional comprovado</Typography>{services.isError && <Alert severity="error">Falha ao consultar serviços. Estado atual UNKNOWN.</Alert>}<Stack direction="row" flexWrap="wrap" gap={1} sx={{my:1}}><Chip label={`API · ${services.isError ? "UNKNOWN" : services.data ? "RUNNING · respondeu à consulta" : "UNKNOWN"}`}/>{services.data?.services.map(s=><Chip key={s.name} color={s.state==="RUNNING"?"success":s.state==="STOPPED"?"default":"warning"} label={`${s.name} · ${s.state}`}/>)}</Stack><Typography variant="caption">{services.data?.note} Consulta: {stamp(services.data?.at)}. Saúde do processo é distinta da disponibilidade do banco e da Binance.</Typography></Paper>;
  return <Paper sx={{p:{xs:2,md:3},mb:3}}>
    {section===1 && <>
      <Typography variant="h5" sx={{mb:2}}>Mercado e Candles</Typography>
      {market.isError && <Alert severity="error">Falha na API de candles. {market.data ? `Dados históricos da consulta ${stamp(market.data.at)}.` : "Dados indisponíveis."}</Alert>}
      <TextField select label="Ativo / timeframe disponível" value={market.data?.available.some(p=>`${p.symbol}|${p.timeframe}`===context)?context:""} onChange={e=>setContext(e.target.value)} sx={{minWidth:240,my:2}}>
        {(market.data?.available || []).map(p=><MenuItem key={`${p.symbol}|${p.timeframe}`} value={`${p.symbol}|${p.timeframe}`}>{p.symbol} · {p.timeframe}</MenuItem>)}
      </TextField>
      {market.isPending && <Typography>Consultando candles…</Typography>}
      {market.data && <>
        <MetricGrid items={[{label:"Candles armazenados",value:num(market.data.inventory.count),note:`Inventário: ${stamp(market.data.inventory_at)}`},{label:"Primeiro candle · abertura",value:stamp(market.data.inventory.first_at)},{label:"Último candle · abertura",value:stamp(market.data.latest?.open_time)},{label:"Fechamento previsto da última vela",value:stamp(market.data.latest?.closes_at)},{label:"Estado temporal da vela",value:market.data.latest?.state ?? "UNKNOWN",note:"Calculado em UTC; não comprova finalização pela exchange"},{label:"Candle fechado esperado · abertura",value:stamp(market.data.expected_closed_open_at)},{label:"Defasagem · candles fechados",value:num(market.data.missing_expected_bars)},{label:"Gaps na amostra recente",value:num(market.data.gaps_in_recent_sample),note:`${market.data.audited_bars} candles auditados`}]} />
        {market.data.expected_closed_available===false && <Alert severity="warning" sx={{my:2}}>Candle fechado esperado ausente. Dados de mercado desatualizados.</Alert>}
        {market.data.latest ? <SimpleTable columns={["Open · preço","High","Low","Close · preço registrado","Volume","Inserção no banco"]} rows={[{"Open · preço":money(market.data.latest.open),High:money(market.data.latest.high),Low:money(market.data.latest.low),"Close · preço registrado":money(market.data.latest.close),Volume:num(market.data.latest.volume),"Inserção no banco":stamp(market.data.latest.created_at)}]}/> : <Alert severity="info">Nenhum candle disponível neste contexto.</Alert>}
        <Typography variant="body2" sx={{mt:2}}>{market.data.note} O preço é o último armazenado, sem cotação em tempo real. Progresso percentual de download indisponível. Atividade comprovada do daemon em Serviços e Logs.</Typography>
      </>}
    </>}
    {section===2 && <>
      <Typography variant="h5">Diagnóstico do Motor</Typography>
      <Typography color="text.secondary" sx={{my:1}}>Observação: Sma200RegimeGated v1 · BNB/USDT · 4h. Nenhuma avaliação é executada pela interface.</Typography>
      {engine.isError && <Alert severity="error">Falha na API de diagnóstico. Qualquer avaliação abaixo é histórica.</Alert>}
      {engine.isPending && <Typography>Consultando última avaliação…</Typography>}
      {!last && !engine.isPending && <Alert severity="info">Nenhuma avaliação instrumentada disponível. O worker pode permanecer parado. Os indicadores serão registrados somente quando houver uma futura avaliação operacional autorizada.</Alert>}
      {last && <>
        <Alert severity="warning" sx={{my:2}}>Última avaliação registrada · {stamp(last.at)} · {stale ? "HISTÓRICA / DESATUALIZADA" : "registro recente; não comprova worker ativo"}. Candle: {stamp(last.candle_at)}.</Alert>
        <MetricGrid items={[{label:"Resultado da avaliação",value:last.signal,note:last.reason},{label:"Preço utilizado",value:money(last.price)},{label:"Estado da posição na avaliação",value:last.position},{label:"Saída pendente na avaliação",value:last.exit_pending?"SIM":"NÃO"}]} />
        <Typography variant="h6" sx={{my:2}}>Condições de entrada · valores usados pelo motor</Typography>
        <SimpleTable columns={["Condição","Valor","Comparação","Referência","Resultado"]} rows={checks(last.entry_conditions)}/>
        <Typography variant="h6" sx={{my:2}}>Condições de saída</Typography>
        <SimpleTable columns={["Condição","Valor","Comparação","Referência","Resultado"]} rows={checks(last.exit_conditions)}/>
        <Typography variant="body2" sx={{my:2}}>Stop loss e take profit só aparecem quando há posição avaliada. A perda do regime bull é a saída da estratégia; o worker verifica stop loss e take profit antes dela. Sinal não confirma envio ou execução de ordem. Bloqueios e reconciliação atuais constam na Visão Geral.</Typography>
        <Typography variant="h6" sx={{my:2}}>Tendência segundo a estratégia · avaliação registrada</Typography>
        <MetricGrid items={[{label:"Regime do motor",value:last.indicators.regime_bull == null ? "Indisponível" : last.indicators.regime_bull ? "TRENDING_BULL" : "CASH / regime não bull"},{label:"SMA",value:money(last.indicators.sma)},{label:"Inclinação SMA · diferença",value:num(last.indicators.sma_slope),note:"SMA atual menos SMA do lookback configurado"},{label:"ADX · força",value:num(last.indicators.adx),note:`Limite configurado: ${num(last.indicators.adx_threshold)}. Não indica direção.`}]} />
        <Typography variant="body2" sx={{my:2}}>Movimento recente e volatilidade: sem métricas persistidas nesta avaliação. Regime é critério da estratégia, sem previsão de valorização.</Typography>
      </>}
      <Typography variant="h6" sx={{my:2}}>Eventos operacionais e financeiros · histórico</Typography>
      <SimpleTable columns={["Horário","Ativo","Estratégia","Evento"]} rows={[...events].sort((a,b)=>b.at.localeCompare(a.at)).slice(0,200).map(e=>({Horário:stamp(e.at),Ativo:e.symbol,Estratégia:e.strategy,Evento:e.detail}))}/>
      <Typography variant="h6" sx={{my:2}}>Linha do tempo · avaliações históricas</Typography>
      <Typography variant="caption">Até 200 registros globais de avaliações; eventos anteriores à instrumentação não são reconstruídos. Fills e posições persistidos estão em Operações e Posições.</Typography>
      <SimpleTable columns={["Horário","Candle","Ativo","Estratégia","Sinal","Posição","Detalhes"]} rows={(engine.data?.history || []).map(r=>({Horário:stamp(r.at),Candle:stamp(r.candle_at),Ativo:r.symbol,Estratégia:`${r.strategy} ${r.version}`,Sinal:r.signal,Posição:r.position,Detalhes:r.reason}))}/>
    </>}
    {section===4 && <>
      <Typography variant="h5" sx={{mb:2}}>Serviços e Logs</Typography>
      {services.isError && <Alert severity="error">Falha na consulta de serviços. Estados atuais desconhecidos; registros anteriores são históricos.</Alert>}
      <SimpleTable columns={["Serviço","Estado","PID","Início","Última atividade","Idade · segundos","Heartbeat"]} rows={(services.data?.services || []).map(s=>({Serviço:s.name,Estado:services.isError?"UNKNOWN":s.state,PID:s.processes.map(p=>p.pid).join(", ") || "Ausente",Início:s.processes.map(p=>stamp(p.started_at)).join(", ") || "Indisponível","Última atividade":stamp(s.last_activity ?? s.last_known_activity),"Idade · segundos":num(s.age_seconds),Heartbeat:"Indisponível · evidência limitada de log/relatório"}))}/>
      <Typography variant="body2" sx={{my:2}}>RUNNING exige uma instância e atividade recente; PID isolado não comprova saúde. STOPPED indica ausência na descoberta de processos; STALE indica atividade antiga; UNKNOWN indica evidência insuficiente; ERROR indica múltiplas instâncias. BLOCKED representa bloqueios comprovados apresentados na Visão Geral.</Typography>
      <Typography variant="h6" sx={{my:2}}>Último relatório do market-data-daemon · histórico</Typography>
      <Typography variant="caption">Relatório: {stamp(services.data?.daemon_report_at)}. Contadores pertencem à execução registrada e não representam percentuais de download ou gaps ainda existentes.</Typography>
      <SimpleTable columns={["Ativo","Timeframe","Última execução","Último candle persistido","Inseridos no ciclo","Gaps preenchidos","Falhas acumuladas","Tentativas"]} rows={(services.data?.daemon_contexts || []).map(c=>({Ativo:c.symbol,Timeframe:c.timeframe,"Última execução":stamp(c.last_execution),"Último candle persistido":stamp(c.last_candle_persisted),"Inseridos no ciclo":c.last_cycle_inserted,"Gaps preenchidos":c.gaps_filled,"Falhas acumuladas":c.failures,Tentativas:c.retries}))}/>
      <Typography variant="h6" sx={{my:2}}>Erros históricos agrupados · log limitado</Typography>
      <Typography variant="body2" color="text.secondary">Origem da execução não comprovada no log compartilhado; pode conter testes antigos. Não representa o estado atual do worker.</Typography><SimpleTable columns={["Primeiro registro","Último registro","Ocorrências","Origem","Detalhes"]} rows={(services.data?.errors || []).map(e=>({"Primeiro registro":stamp(e.first_at ?? e.at),"Último registro":stamp(e.at),Ocorrências:e.count ?? 1,Origem:e.source,Detalhes:e.message}))}/>
      <Typography variant="body2" sx={{mt:2}}>Logs brutos e erros sensíveis não são publicados. A inicialização protegida está na Visão Geral e exige permissão; não há controles de reinício ou encerramento. Todos os horários em Brasília (America/Sao_Paulo).</Typography>
    </>}
  </Paper>;
}

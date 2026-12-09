export type Row = Record<string, unknown>;
export interface LiveSnapshot {
  updated_at: string; mode: string; read_only: boolean; system_state?:string;
  activity_sla_seconds?: Partial<Record<"worker"|"daemon", number>>;
  context: {strategy: string; version: string; symbol: string; timeframe: string};
  processes: {worker: Array<{pid: number}>; daemon: Array<{pid: number}>};
  activity: {events?:Array<{at:string;symbol:string;strategy:string;detail:string}>;worker_at: string | null; daemon_at: string | null; decision: string | null; decision_at: string | null; signal: {signal:string; reason:string} | null; signal_at:string|null; errors: Array<{at:string;first_at?:string;source:string;message:string;count?:number;historical?:boolean;provenance?:string}>};
  sources: {mysql:{status:string;at:string|null};binance:{status:string;at:string|null}};
  capital: {usdt_free:number|null;committed_open:number|null;dust_cost:number|null;tracked_cost_capital:number|null;realized_pnl:number|null};
  history?:Row[]|null;orders?:Row[]|null;operational_blocks?:Array<{trade_id:number;state:string;reason:string}>;alert_source?:string;
  open_limit:number;open_positions:Row[]|null;dust_positions:Row[]|null;preserved_positions:Row[]|null;
  last_closed_candle_available:string|null;last_evaluated_position_candle:string|null;
  balances:Record<string,{free:string;locked:string}>|null;binance_open_orders:Row[]|null;alerts:string[];scope_note:string;
}
export const money = (value: unknown, precision=8) => value == null ? "Indisponível" : `${Number(value).toLocaleString("pt-BR", {minimumFractionDigits:precision, maximumFractionDigits:precision})} USDT`;
export const stamp = (value: unknown) => value ? `${new Date(String(value)).toLocaleString("pt-BR", {timeZone:"America/Sao_Paulo"})} Brasília (UTC-03)` : "Indisponível";
export const positionRows = (rows: Row[]) => rows.map(r=>({Trade:r.id,Ativo:r.symbol,Quantidade:Number(r.quantity).toFixed(12),Entrada:money(r.entry_price),Custo:money(Number(r.quantity)*Number(r.entry_price),6),"PnL realizado":r.pnl == null ? "Indisponível" : `${money(r.pnl,6)} · ${Number(r.pnl)<0 ? "PREJUÍZO" : Number(r.pnl)>0 ? "LUCRO" : "NEUTRO"}`,Status:r.status,Reconciliação:r.reconciliation ?? "UNKNOWN","Último evento":stamp(r.last_event_at ?? r.exit_time ?? r.entry_time),Bloqueios:Array.isArray(r.blocks) && r.blocks.length ? r.blocks.join("; ") : "Não comprovados nesta fonte"}));


export const brl = (amount: number | null | undefined, rate: number | null | undefined) =>
  amount == null || rate == null ? "Indisponível" : (amount * rate).toLocaleString("pt-BR", {style:"currency", currency:"BRL"});

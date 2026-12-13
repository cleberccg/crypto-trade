import { useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router-dom";
import DashboardOutlined from "@mui/icons-material/DashboardOutlined";
import AccountBalanceWalletOutlined from "@mui/icons-material/AccountBalanceWalletOutlined";
import CandlestickChartOutlined from "@mui/icons-material/CandlestickChartOutlined";
import ScienceOutlined from "@mui/icons-material/ScienceOutlined";
import InsightsOutlined from "@mui/icons-material/InsightsOutlined";
import CompareArrowsOutlined from "@mui/icons-material/CompareArrowsOutlined";
import PublicOutlined from "@mui/icons-material/PublicOutlined";
import ShieldOutlined from "@mui/icons-material/ShieldOutlined";
import StorageOutlined from "@mui/icons-material/StorageOutlined";
import SettingsOutlined from "@mui/icons-material/SettingsOutlined";
import MenuOutlined from "@mui/icons-material/MenuOutlined";
import NotificationsNoneOutlined from "@mui/icons-material/NotificationsNoneOutlined";
import RefreshOutlined from "@mui/icons-material/RefreshOutlined";
import LogoutOutlined from "@mui/icons-material/LogoutOutlined";
import InfoOutlined from "@mui/icons-material/InfoOutlined";
import StarOutline from "@mui/icons-material/StarOutline";
import Star from "@mui/icons-material/Star";
import PlayArrowOutlined from "@mui/icons-material/PlayArrowOutlined";
import {
  apiGet,
  apiPost,
  apiPut,
  AUTH_REQUIRED_EVENT,
  isAuthenticated,
  logout,
  getApiBaseUrl,
  getAuthHeaders,
} from "../api/client";
import { LoginPage } from "../pages/LoginPage";
import { CandleChart, Empty, SeriesChart, type Candle } from "./Charts";
import "./research.css";
type Row = Record<string, unknown>;
interface Snapshot {
  label: string;
  equivalent_usdt: string;
  bnb_total: string;
  bnb_available: string;
}
interface Job extends Row {
  id: string;
  strategy: string;
  symbol: string;
  status: string;
  progress: number;
  error: string | null;
  result: Row | null;
}
interface Dataset extends Row {
  id: string;
  symbol: string;
  timeframe: string;
  rows: number;
  first_candle: string;
  last_candle: string;
  quality_flags: string[];
  sha256: string;
  source: string;
}
interface Market extends Row {
  symbol: string;
  base_asset: string;
  quote_asset: string;
  price: string | null;
  change24: string | null;
  volume: string | null;
  spread_bps: string | null;
  asset_class: string;
  market: string;
  historical: boolean;
  research_status: string;
}
interface Strategy extends Row {
  id: string;
  family: string;
  title: string;
  economic_status: string;
  evidence: Row;
}
interface Pref {
  favorites: string[];
  collapsed: boolean;
  columns: string[];
}
const str = (v: unknown) => (v === null || v === undefined ? "—" : String(v));
const num = (v: unknown, n = 2) =>
  v === null || v === undefined || v === ""
    ? "—"
    : Number(v).toLocaleString("pt-BR", {
        minimumFractionDigits: n,
        maximumFractionDigits: n,
      });
const pct = (v: unknown) =>
  v === null || v === undefined ? "—" : `${num(Number(v) * 100)}%`;
const date = (v: unknown) =>
  v
    ? new Date(String(v)).toLocaleString("pt-BR", {
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const obj = (v: unknown): Row =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Row) : {};
const labels: Record<string, string> = {
  ECONOMIC_NO_GO: "Reprovada economicamente",
  INSUFFICIENT_DATA: "Dados insuficientes",
  DONE: "Concluído",
  RUNNING: "Em execução",
  QUEUED: "Na fila",
  CANCEL_REQUESTED: "Cancelando",
  CANCELLED: "Cancelado",
  ERROR: "Erro",
  AVAILABLE_HISTORICAL: "Histórico disponível",
  healthy: "Saudável",
};
function Pill({ value }: { value: unknown }) {
  const s = str(value);
  return (
    <span
      className={`pill ${["ECONOMIC_NO_GO", "ERROR"].includes(s) ? "red" : ["DONE", "healthy", "AVAILABLE_HISTORICAL"].includes(s) ? "green" : "yellow"}`}
    >
      {labels[s] ?? s}
    </span>
  );
}
function Notice({
  children,
  type = "",
}: {
  children: ReactNode;
  type?: string;
}) {
  return (
    <div className={`notice ${type}`}>
      <InfoOutlined />
      <span>{children}</span>
    </div>
  );
}
function Panel({
  title,
  meta,
  children,
  className = "",
}: {
  title: string;
  meta?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-head">
        <h2>{title}</h2>
        <span>{meta}</span>
      </div>
      {children}
    </section>
  );
}
function Title({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="page-title">
      <div>
        <div className="eyebrow">WORKSPACE DE PESQUISA</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {actions && <div className="toolbar">{actions}</div>}
    </div>
  );
}
function Kpi({
  label,
  value,
  sub,
  unit,
  color = "",
}: {
  label: string;
  value: ReactNode;
  sub: string;
  unit?: string;
  color?: string;
}) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className={`kpi-value ${color}`}>
        {value}
        {unit && <small>{unit}</small>}
      </div>
      <div className="kpi-sub">{sub}</div>
    </div>
  );
}
function useApi<T>(path: string, interval: number | false = false) {
  return useQuery<T>({
    queryKey: ["research", path],
    queryFn: () => apiGet<T>(path),
    refetchInterval: interval,
    retry: 1,
  });
}
function Load({ error }: { error?: unknown }) {
  return error ? (
    <div className="error-box">
      Dados indisponíveis. Verifique a API local; nenhuma informação será
      inventada.
    </div>
  ) : (
    <div className="loading-grid" aria-label="Carregando">
      {[1, 2, 3].map((n) => (
        <div key={n} className="skeleton" />
      ))}
    </div>
  );
}
interface Column {
  key: string;
  title: string;
  numeric?: boolean;
  render?: (row: Row) => ReactNode;
}
function Table({
  data,
  columns,
  onRow,
}: {
  data: Row[];
  columns: Column[];
  onRow?: (row: Row) => void;
}) {
  return data.length ? (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.numeric ? "num" : ""}>
                {c.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((r, i) => (
            <tr
              key={str(r.id ?? r.symbol ?? i)}
              onClick={() => onRow?.(r)}
              tabIndex={onRow ? 0 : undefined}
              onKeyDown={(e) => {
                if (e.key === "Enter") onRow?.(r);
              }}
              style={{ cursor: onRow ? "pointer" : undefined }}
            >
              {columns.map((c) => (
                <td key={c.key} className={c.numeric ? "num" : ""}>
                  {c.render ? c.render(r) : str(r[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <Empty />
  );
}
const jobColumns: Column[] = [
  {
    key: "strategy",
    title: "Experimento",
    render: (r) => (
      <>
        <strong>{str(r.strategy)}</strong>
        <div className="muted">
          {str(r.symbol)} · {str(r.id).slice(0, 8)}
        </div>
      </>
    ),
  },
  { key: "status", title: "Estado", render: (r) => <Pill value={r.status} /> },
  {
    key: "progress",
    title: "Progresso",
    render: (r) => (
      <div className="status-stack">
        <span>{str(r.progress)}%</span>
        <div className="progress">
          <span style={{ width: `${r.progress}%` }} />
        </div>
      </div>
    ),
  },
  {
    key: "updated_at",
    title: "Atualização",
    render: (r) => date(r.updated_at),
  },
];
interface Infra {
  services: ({ name: string; status: string; port?: number } & Row)[];
  postgres_version: string;
  memory_available_mb: number;
  memory_used_percent: number;
  disk_free_gb: number;
  process_memory_mb: number;
  migration: Row[];
  financial_integrity: string;
}
function Dashboard() {
  const q = useApi<{
      snapshot: Snapshot;
      datasets: number;
      asset_count: number;
      recent_experiments: Job[];
    }>("/dashboard", 5000),
    infra = useApi<Infra>("/infrastructure", 15000),
    navigate = useNavigate();
  const [period, setPeriod] = useState("30D");
  if (!q.data) return <Load error={q.error} />;
  const d = q.data;
  return (
    <>
      <Title
        title="Visão geral"
        description="Evidências primeiro. Capital protegido. Pesquisa independente em múltiplos mercados."
        actions={
          <>
            <div className="segmented">
              {["24H", "7D", "30D", "90D", "1A", "Tudo"].map((p) => (
                <button
                  key={p}
                  className={period === p ? "active" : ""}
                  onClick={() => setPeriod(p)}
                >
                  {p}
                </button>
              ))}
            </div>
            <button className="btn" onClick={() => void q.refetch()}>
              <RefreshOutlined />
              Atualizar
            </button>
          </>
        }
      />
      <Notice>
        SNAPSHOT MANUAL — 13/12/2026. Referência informada pelo usuário; sem
        sincronização atual da Binance e sem curva histórica inventada.
      </Notice>
      <div className="kpi-grid">
        <Kpi
          label="Patrimônio de referência"
          value={num(d.snapshot.equivalent_usdt, 4)}
          unit="USDT"
          sub="Snapshot manual · não sincronizado"
        />
        <Kpi
          label="Resultado diário conhecido"
          value="—"
          sub="Sem ledger diário verificado"
        />
        <Kpi
          label="Referência para simulação"
          value={num(d.snapshot.equivalent_usdt, 4)}
          unit="USDT"
          sub="Não representa USDT livre"
        />
        <Kpi
          label="Estratégias aprovadas"
          value="0"
          sub="15 variantes anteriores reprovadas"
          color="warning"
        />
        <Kpi
          label="Oportunidades aprovadas"
          value="0"
          sub="Permanecer em caixa é permitido"
        />
        <Kpi
          label="Datasets disponíveis"
          value={d.datasets}
          sub={`${d.asset_count} instrumentos · 1d, 4h e 1h`}
        />
      </div>
      <div className="grid-main">
        <Panel
          title="Evolução patrimonial"
          meta={`${period} · snapshot manual`}
        >
          <Empty
            title="Histórico patrimonial não disponível"
            detail="Um único snapshot não permite traçar uma curva. Resultados de simulações ficam em visualização independente."
          />
        </Panel>
        <div>
          <Panel title="Composição informada" meta="Sem atribuição ao robô">
            <div className="distribution">
              <div className="donut">BNB</div>
              <div>
                <div className="legend-line">
                  <span className="legend-square" />
                  BNB informado
                </div>
                <strong>{d.snapshot.bnb_total}</strong>
                <div className="muted" style={{ fontSize: 10 }}>
                  Ownership desconhecido
                </div>
              </div>
            </div>
          </Panel>
          <Panel title="Decisão econômica" className="section-gap">
            <div className="panel-body">
              <Pill value="ECONOMIC_NO_GO" />
              <p className="muted" style={{ fontSize: 11 }}>
                5 famílias · 15 variantes · 0 aprovadas.
              </p>
            </div>
          </Panel>
        </div>
      </div>
      <div className="grid-two">
        <Panel
          title="Ranking de oportunidades"
          meta={
            <Link to="/opportunities" className="text-link">
              Ver critérios →
            </Link>
          }
        >
          <Empty
            title="Nenhuma oportunidade atende aos critérios econômicos atuais."
            detail="Resultados anteriores preservados. Nenhuma oportunidade fictícia é exibida."
          />
        </Panel>
        <Panel
          title="Mercados e cobertura"
          meta={
            <Link to="/markets" className="text-link">
              Explorar →
            </Link>
          }
        >
          <div className="mini-list">
            {[
              ["Criptomoedas", "Históricos reais no catálogo"],
              [
                "Câmbio / stablecoins",
                "Catálogo público · elegibilidade desconhecida",
              ],
              ["Ouro / commodities", "Histórico adicional necessário"],
              ["Ações / ETFs", "Disponibilidade individual a validar"],
            ].map(([a, b]) => (
              <div className="mini-row" key={a}>
                <strong>{a}</strong>
                <span className="muted">{b}</span>
              </div>
            ))}
          </div>
        </Panel>
      </div>
      <div className="grid-two">
        <Panel
          title="Experimentos recentes"
          meta={
            <Link to="/experiments" className="text-link">
              Histórico →
            </Link>
          }
        >
          <Table
            data={d.recent_experiments}
            columns={jobColumns}
            onRow={(r) => navigate(`/laboratory?job=${r.id}`)}
          />
        </Panel>
        <Panel
          title="Saúde da plataforma"
          meta={
            <span>
              <span className="status-dot" />
              API local conectada
            </span>
          }
        >
          <div className="mini-list">
            {infra.data?.services.slice(0, 4).map((s) => (
              <div className="mini-row" key={s.name}>
                <span>{s.name}</span>
                <Pill value={s.status} />
              </div>
            ))}
          </div>
          <div className="table-note">
            LIVE e paper operacional bloqueados. Qualidade inadequada impede
            aprovação.
          </div>
        </Panel>
      </div>
    </>
  );
}
function Markets({ initialClass = "" }: { initialClass?: string }) {
  const [search, setSearch] = useState(
      () => sessionStorage.getItem("research_search") ?? "",
    ),
    [klass, setKlass] = useState(initialClass),
    [page, setPage] = useState(1),
    [sort, setSort] = useState("volume"),
    [onlyFavorites, setOnly] = useState(false),
    [columnsOpen, setColumnsOpen] = useState(false),
    [hidden, setHidden] = useState<string[]>([]),
    [message, setMessage] = useState("");
  const nav = useNavigate(),
    cache = useQueryClient(),
    pref = useApi<Pref>("/preferences");
  const location = useLocation();
  const q = useApi<{ items: Market[]; total: number }>(
    `/markets?search=${encodeURIComponent(search)}&asset_class=${encodeURIComponent(klass)}&page=${page}&sort=${sort}`,
    30000,
  );
  const favorites = pref.data?.favorites ?? [];
  useEffect(() => {
    setKlass(initialClass);
    setPage(1);
  }, [initialClass]);
  useEffect(() => {
    setSearch(new URLSearchParams(location.search).get("search") ?? "");
    setPage(1);
  }, [location.search]);
  useEffect(() => {
    if (pref.data) setHidden(pref.data.columns);
  }, [pref.data]);
  async function toggle(symbol: string) {
    await apiPut("/preferences", {
      favorites: favorites.includes(symbol)
        ? favorites.filter((s) => s !== symbol)
        : [...favorites, symbol],
      collapsed: pref.data?.collapsed ?? false,
      columns: hidden,
    });
    void cache.invalidateQueries({ queryKey: ["research", "/preferences"] });
  }
  async function refresh() {
    setMessage("Consultando apenas endpoints públicos…");
    try {
      const r = await apiPost<{ discovered?: number; errors: string[] }>(
        "/public/refresh",
        {},
      );
      setMessage(
        r.errors.length
          ? r.errors.join(" ")
          : `${r.discovered} instrumentos públicos descobertos; execução bloqueada.`,
      );
      void q.refetch();
    } catch {
      setMessage(
        "Coleta indisponível. Histórico preservado continua acessível.",
      );
    }
  }
  const columns: Column[] = [
    {
      key: "favorite",
      title: "",
      render: (r) => (
        <button
          className="icon-button"
          aria-label={`Favoritar ${r.symbol}`}
          onClick={(e) => {
            e.stopPropagation();
            void toggle(String(r.symbol));
          }}
        >
          {favorites.includes(String(r.symbol)) ? (
            <Star className="warning" />
          ) : (
            <StarOutline />
          )}
        </button>
      ),
    },
    {
      key: "symbol",
      title: "Ativo / mercado",
      render: (r) => (
        <div className="asset-cell">
          <span className={`asset-logo ${String(r.base_asset).toLowerCase()}`}>
            {str(r.base_asset).slice(0, 3)}
          </span>
          <div>
            <strong>{str(r.symbol)}</strong>
            <small>{str(r.market)}</small>
          </div>
        </div>
      ),
    },
    { key: "asset_class", title: "Classe" },
    {
      key: "price",
      title: "Último preço",
      numeric: true,
      render: (r) => (
        <>
          {num(r.price, 4)}
          <div className="muted" style={{ fontSize: 9 }}>
            {str(r.quote_asset)} ? {r.stale ? "defasado" : "coleta recente"}
          </div>
        </>
      ),
    },
    {
      key: "change24",
      title: "24h",
      numeric: true,
      render: (r) => (
        <span
          className={
            r.change24 === null
              ? "muted"
              : Number(r.change24) >= 0
                ? "positive"
                : "negative"
          }
        >
          {r.change24 === null ? "—" : `${num(r.change24)}%`}
        </span>
      ),
    },
    {
      key: "volume",
      title: "Volume 24h",
      numeric: true,
      render: (r) => num(r.volume, 0),
    },
    {
      key: "spread_bps",
      title: "Spread (bps)",
      numeric: true,
      render: (r) => num(r.spread_bps),
    },
    {
      key: "research_status",
      title: "Pesquisa",
      render: (r) => <Pill value={r.research_status} />,
    },
    {
      key: "regional",
      title: "Brasil / conta",
      render: () => <span className="muted">Não verificada</span>,
    },
  ];
  return (
    <>
      <Title
        title="Mercados"
        description="Descoberta dinâmica pública. Cotação, histórico e autorização de execução são dimensões distintas."
        actions={
          <button className="btn" onClick={() => void refresh()}>
            <RefreshOutlined />
            Atualizar catálogo público
          </button>
        }
      />
      {message && <Notice type="blue">{message}</Notice>}
      <Notice type="blue">
        Dados públicos não comprovam disponibilidade regional ou permissão da
        conta. Campos ausentes permanecem desconhecidos.
      </Notice>
      <Panel
        title="Instrumentos financeiros"
        meta={`${q.data?.total ?? 0} instrumentos no filtro`}
      >
        <div className="table-toolbar">
          <input
            className="input"
            aria-label="Buscar mercado"
            placeholder="Buscar ativo ou par…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
          <select
            className="select"
            aria-label="Classe de ativo"
            value={klass}
            onChange={(e) => {
              setKlass(e.target.value);
              setPage(1);
            }}
          >
            {[
              "",
              "Criptomoeda",
              "Stablecoin",
              "Câmbio",
              "Ouro e commodities",
              "Ações",
              "ETFs",
            ].map((c) => (
              <option key={c} value={c}>
                {c || "Todas as classes"}
              </option>
            ))}
          </select>
          <select
            className="select"
            aria-label="Ordenar mercados"
            value={sort}
            onChange={(e) => setSort(e.target.value)}
          >
            <option value="volume">Maior volume</option>
            <option value="change24">Variação 24h</option>
            <option value="symbol">Símbolo</option>
            <option value="price">Preço</option>
          </select>
          <label className="muted">
            <input
              type="checkbox"
              checked={onlyFavorites}
              onChange={(e) => setOnly(e.target.checked)}
            />{" "}
            Favoritos da página
          </label>
          <button className="btn" onClick={() => setColumnsOpen(!columnsOpen)}>
            Colunas
          </button>
        </div>
        {columnsOpen && (
          <div className="columns-menu">
            {columns
              .filter((c) => c.key !== "favorite")
              .map((c) => (
                <label key={c.key}>
                  <input
                    type="checkbox"
                    checked={!hidden.includes(c.key)}
                    onChange={() => {
                      const next = hidden.includes(c.key)
                        ? hidden.filter((k) => k !== c.key)
                        : [...hidden, c.key];
                      setHidden(next);
                      void apiPut("/preferences", {
                        favorites,
                        collapsed: pref.data?.collapsed ?? false,
                        columns: next,
                      }).then(() =>
                        cache.invalidateQueries({
                          queryKey: ["research", "/preferences"],
                        }),
                      );
                    }}
                  />
                  {c.title}
                </label>
              ))}
          </div>
        )}
        {q.isLoading ? (
          <Load />
        ) : q.error ? (
          <Load error={q.error} />
        ) : (
          <Table
            data={
              q.data?.items.filter(
                (r) => !onlyFavorites || favorites.includes(r.symbol),
              ) ?? []
            }
            columns={columns.filter((c) => !hidden.includes(c.key))}
            onRow={(r) => nav(`/markets/${r.symbol}`)}
          />
        )}
        <div className="pagination">
          <span>
            Página {page} · {q.data?.total ?? 0} resultados
          </span>
          <div className="toolbar">
            <button
              className="btn"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              Anterior
            </button>
            <button
              className="btn"
              disabled={page * 30 >= (q.data?.total ?? 0)}
              onClick={() => setPage(page + 1)}
            >
              Próxima
            </button>
          </div>
        </div>
      </Panel>
    </>
  );
}
function MarketDetail({ symbol }: { symbol: string }) {
  const q = useApi<{ candles: Candle[]; dataset: Dataset }>(
    `/markets/${encodeURIComponent(symbol)}?timeframe=1d`,
  );
  const [tab, setTab] = useState("Preço e indicadores");
  if (!q.data)
    return (
      <>
        <Title
          title={symbol}
          description="Disponibilidade histórica do instrumento."
        />
        <Notice>
          Histórico local não disponível ou em consulta. Dados públicos não
          substituem dataset validado.
        </Notice>
        <Link to="/markets" className="text-link">
          ← Voltar aos mercados
        </Link>
      </>
    );
  const d = q.data,
    last = d.candles[d.candles.length - 1];
  return (
    <>
      <Title
        title={symbol}
        description="Binance Spot · candles históricos reais, não cotação atual nem permissão de negociação."
        actions={
          <Link className="btn" to="/laboratory">
            Pesquisar no laboratório
          </Link>
        }
      />
      <div className="metric-strip panel">
        {[
          ["Último fechamento", `${num(last?.close, 4)} USDT`],
          ["Referência", date(last?.open_time)],
          ["ATR14", num(last?.atr, 3)],
          ["RSI14", num(last?.rsi)],
          ["Total de candles", num(d.dataset.rows, 0)],
        ].map(([a, b]) => (
          <div key={a}>
            {a}
            <strong>{b}</strong>
          </div>
        ))}
      </div>
      <div className="tabs section-gap">
        {["Preço e indicadores", "Qualidade e fonte"].map((t) => (
          <button
            key={t}
            className={tab === t ? "active" : ""}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Preço e indicadores" ? (
        <Panel
          title={`${symbol} · 1D`}
          meta="Mouse e teclado · médias e indicadores"
        >
          <CandleChart candles={d.candles} />
        </Panel>
      ) : (
        <Panel title="Proveniência">
          <div className="panel-body">
            <Notice type="blue">{d.dataset.source}</Notice>
            <p>
              Primeiro candle: {date(d.dataset.first_candle)} · Último:{" "}
              {date(d.dataset.last_candle)}
            </p>
            <p className="overflow-safe muted">SHA-256: {d.dataset.sha256}</p>
            <p>
              Flags:{" "}
              {d.dataset.quality_flags?.join(", ") ||
                "Sem flags neste catálogo"}
            </p>
            <p className="muted">
              História já examinada; não é holdout independente.
            </p>
          </div>
        </Panel>
      )}
    </>
  );
}
function Portfolio() {
  const q = useApi<{
      manual: Snapshot;
      operational_preserved: Row[];
      operational_source: string;
      simulations: Job[];
    }>("/portfolio", 10000),
    [tab, setTab] = useState("Snapshot manual");
  if (!q.data) return <Load error={q.error} />;
  const d = q.data;
  return (
    <>
      <Title
        title="Portfólio e carteira"
        description="Snapshot informado, simulações e registros preservados, em visualizações separadas."
      />
      <div className="tabs">
        {["Snapshot manual", "Carteiras simuladas", "Histórico preservado"].map(
          (t) => (
            <button
              key={t}
              className={tab === t ? "active" : ""}
              onClick={() => setTab(t)}
            >
              {t}
            </button>
          ),
        )}
      </div>
      {tab === "Snapshot manual" ? (
        <>
          <Notice>
            {d.manual.label}. USDT livre e ownership do robô não identificados;
            Soft Staking informado, sem rendimento verificado.
          </Notice>
          <div className="grid-three">
            <Kpi
              label="Patrimônio equivalente"
              value={num(d.manual.equivalent_usdt, 8)}
              unit="USDT"
              sub="Somente referência para simulações"
            />
            <Kpi
              label="BNB informado"
              value={num(d.manual.bnb_total, 8)}
              unit="BNB"
              sub="Não presumir propriedade do robô"
            />
            <Kpi
              label="PnL realizado"
              value="—"
              sub="Sem ledger verificado deste snapshot"
            />
          </div>
          <Panel title="Ativos informados">
            <Table
              data={[
                {
                  symbol: "BNB",
                  quantity: d.manual.bnb_total,
                  available: d.manual.bnb_available,
                  ownership: "Desconhecido",
                  price: null,
                  pnl: null,
                },
              ]}
              columns={[
                { key: "symbol", title: "Ativo" },
                { key: "quantity", title: "Quantidade", numeric: true },
                {
                  key: "available",
                  title: "Disponível informado",
                  numeric: true,
                },
                { key: "ownership", title: "Ownership" },
                { key: "price", title: "Preço médio", numeric: true },
                { key: "pnl", title: "PnL", numeric: true },
              ]}
            />
          </Panel>
          <Panel title="Evolução patrimonial" className="section-gap">
            <Empty
              title="Sem curva histórica para este snapshot"
              detail="Não é possível calcular retorno ou PnL com um único valor informado."
            />
          </Panel>
        </>
      ) : tab === "Carteiras simuladas" ? (
        <Panel title="Experimentos independentes">
          <Table
            data={d.simulations}
            columns={[
              { key: "strategy", title: "Estratégia" },
              { key: "symbol", title: "Ativo" },
              {
                key: "result",
                title: "Caixa final",
                numeric: true,
                render: (r) => num(obj(r.result).final_cash, 6),
              },
              {
                key: "base",
                title: "Quantidade final",
                numeric: true,
                render: (r) => num(obj(r.result).final_base, 8),
              },
              {
                key: "created_at",
                title: "Data",
                render: (r) => date(r.created_at),
              },
            ]}
          />
        </Panel>
      ) : (
        <>
          <Notice>{d.operational_source}</Notice>
          <Panel title="Arquivo local preservado">
            <Table
              data={d.operational_preserved}
              columns={[
                { key: "trade_id", title: "Trade ID" },
                { key: "symbol", title: "Ativo" },
                { key: "strategy", title: "Estratégia" },
                {
                  key: "status",
                  title: "Estado",
                  render: (r) => <Pill value={r.status} />,
                },
                {
                  key: "quantity",
                  title: "Quantidade residual",
                  numeric: true,
                  render: (r) => num(r.quantity, 10),
                },
                {
                  key: "realized_net_pnl",
                  title: "PnL registrado",
                  numeric: true,
                  render: (r) => num(r.realized_net_pnl, 6),
                },
                { key: "dust_reason", title: "DUST" },
              ]}
            />
          </Panel>
        </>
      )}
    </>
  );
}
function Strategies({ comparison = false }: { comparison?: boolean }) {
  const q = useApi<Strategy[]>("/strategies"),
    [family, setFamily] = useState(""),
    [selected, setSelected] = useState<string[]>([]),
    [onlySelected, setOnlySelected] = useState(false);
  return (
    <>
      <Title
        title={
          comparison ? "Comparador de estratégias" : "Estratégias e evidências"
        }
        description="Cinco famílias e quinze variantes preservadas. Maior retorno isolado não determina aprovação."
      />
      <Notice>
        Histórico já examinado. Não há holdout independente nem candidata
        aprovada para o patrimônio atual.
      </Notice>
      <Panel
        title="Evidências da Etapa 6"
        meta={`${q.data?.length ?? 0} variantes · zero aprovadas`}
      >
        <div className="table-toolbar">
          <select
            className="select"
            aria-label="Família"
            value={family}
            onChange={(e) => setFamily(e.target.value)}
          >
            <option value="">Todas as famílias</option>
            {[...new Set(q.data?.map((s) => s.family) ?? [])].map((f) => (
              <option key={f}>{f}</option>
            ))}
          </select>
          {comparison && (
            <button
              className="btn"
              disabled={selected.length < 2}
              onClick={() => setOnlySelected(true)}
            >
              Comparar seleção ({selected.length})
            </button>
          )}
          {comparison && (
            <button
              className="btn"
              onClick={() => {
                setSelected([]);
                setOnlySelected(false);
              }}
            >
              Limpar seleção
            </button>
          )}
        </div>
        {q.data ? (
          <Table
            data={q.data.filter(
              (s) =>
                (!family || s.family === family) &&
                (!onlySelected || selected.includes(s.id)),
            )}
            columns={[
              ...(comparison
                ? [
                    {
                      key: "select",
                      title: "",
                      render: (r: Row) => (
                        <input
                          aria-label={`Comparar ${r.id}`}
                          type="checkbox"
                          checked={selected.includes(String(r.id))}
                          onChange={() =>
                            setSelected(
                              selected.includes(String(r.id))
                                ? selected.filter((id) => id !== r.id)
                                : [...selected, String(r.id)],
                            )
                          }
                        />
                      ),
                    },
                  ]
                : []),
              { key: "title", title: "Variante" },
              { key: "family", title: "Família" },
              {
                key: "return",
                title: "Retorno líquido",
                numeric: true,
                render: (r) =>
                  pct(obj(obj(r.evidence).base).net_return_compounded),
              },
              {
                key: "dd",
                title: "Pior DD por fold",
                numeric: true,
                render: (r) =>
                  pct(obj(obj(r.evidence).base).max_drawdown_worst_fold),
              },
              {
                key: "pf",
                title: "PF líquido",
                numeric: true,
                render: (r) => num(obj(obj(r.evidence).base).profit_factor),
              },
              {
                key: "trades",
                title: "Operações",
                numeric: true,
                render: (r) => num(obj(obj(r.evidence).base).trades, 0),
              },
              {
                key: "economic_status",
                title: "Classificação",
                render: (r) => <Pill value={r.economic_status} />,
              },
            ]}
          />
        ) : (
          <Load error={q.error} />
        )}
      </Panel>
      <div className="callout section-gap">
        Comparações de histórico vistas não são validações inéditas. Buy and
        Hold e caixa usam o mesmo modelo de custos no laboratório. Ouro, ações e
        moedas adicionais exigem fontes e conversões verificadas.
      </div>
    </>
  );
}
function Opportunities() {
  const q = useApi<{ message: string; evidence_source: string }>(
      "/opportunities",
    ),
    discovery = useApi<Row>("/discovery", 30000),
    automation = useApi<Row>("/automation", 30000),
    [capital, setCapital] = useState(true),
    [market, setMarket] = useState("Todos os mercados");
  return (
    <>
      <Title
        title="Oportunidades"
        description="Elegibilidade, qualidade, regime, custos, risco, capital e evidência antes do ranking."
      />
      <Panel title="Descoberta contínua — simulação isolada" meta="Sem ordens reais; valores em moeda de cotação">
        <p>Agendador: {str(obj(automation.data?.scheduler).state)} · atualização: {date(obj(automation.data?.scheduler).heartbeat_at)} · limite: 1 benchmark por 24 horas. Regimes diários: {date(obj(automation.data?.regimes).at)}. Experimentos usam histórico já explorado e não autorizam negociação.</p>
        <p>Laboratório quant_v1: {str(obj(obj(automation.data?.scheduler).quant_laboratory).state)} · plano {str(obj(obj(automation.data?.scheduler).quant_laboratory).plan)} · {str(obj(obj(automation.data?.scheduler).quant_laboratory).reason)}. Histórico e fila em Experimentos; resultados são exploratórios.</p>
        <p>Últimos experimentos: {Array.isArray(obj(automation.data?.scheduler).quant_recent) ? (obj(automation.data?.scheduler).quant_recent as unknown[]).map(v=>{const e=obj(v);return `${str(e.symbol)} ${str(e.strategy)}: ${str(e.status)}, ${str(e.decision)}, retorno ${pct(e.net_return)}, custos 2× ${pct(e.stress_return)}`}).join(" · ") || "nenhum" : "aguardando"}. Candidatas a piloto: nenhuma.</p>
        <p>Resumo econômico horário: {date(obj(automation.data?.economic_summary).at)} · dados atuais: {obj(automation.data?.economic_summary).state_fresh ? "sim" : "não verificados"} · piloto: {str(obj(obj(automation.data?.economic_summary).pilot).status)}. Comparações iniciam numa mesma referência prospectiva e são estimativas na moeda do par.</p>
        {Array.isArray(obj(automation.data?.economic_summary).strategies) && (obj(automation.data?.economic_summary).strategies as unknown[]).slice(0,3).map(v=>{const e=obj(v), c=obj(e.comparisons);return <p key={str(e.strategy)}>{str(e.strategy)} · {str(e.status)} · líquido {num(e.net_realized_quote,4)} {str(e.quote_currency)} · expectativa {num(e.expectancy_quote,4)} · caixa {num(c.cash_quote,4)} · B&amp;H estimado {num(c.buy_hold_estimated_quote,4)} · Earn estimado {num(c.earn_estimated_quote,4)} · {str(e.reason)}</p>})}
        <p>Início: {date(discovery.data?.started_at)} · Atualizado: {date(discovery.data?.updated_at)} · Candidatas LIVE: 0</p>
        <p>Arbitragem indicativa: sentido 1: {str(obj(discovery.data?.triangle).samples)} observações / {str(obj(discovery.data?.triangle).positive_snapshots)} positivas; sentido 2: {str(obj(discovery.data?.triangle_reverse).samples)} / {str(obj(discovery.data?.triangle_reverse).positive_snapshots)}. Não incluem arredondamento nem latência.</p>
        <p>Maker: {Object.entries(obj(discovery.data?.maker_estimates)).map(([key,v])=>`${key}: ${str(obj(v).estimated_fills)} preenchimentos estimados, ${str(obj(v).cycles)} ciclos; patrimônio ${num(obj(v).equity,4)} FDUSD`).join(" · ") || "aguardando feed"}. Estimativas não comprovam execução ou elegibilidade. Grid adaptativo: ainda não validado.</p>
        <div style={{overflowX:"auto"}}><table><thead><tr><th>Estratégia / par</th><th>Sinais</th><th>Operações</th><th>Acerto</th><th>Lucro realizado</th><th>Expectativa</th><th>Operações/dia</th><th>Patrimônio</th><th>Taxas</th><th>Drawdown</th><th>Caixa</th><th>Passivo estimado</th><th>Estado</th></tr></thead><tbody>
          {Object.entries(obj(discovery.data?.wallets)).sort((a,b)=>Number(obj(b[1]).equity)-Number(obj(a[1]).equity)).map(([key,value])=>{const w=obj(value); return <tr key={key}><td>{key}</td><td>{str(w.signals)}</td><td>{str(w.trades)}</td><td>{Number(w.trades)>0?pct(Number(w.wins)/Number(w.trades)):"—"}</td><td>{num(w.realized_pnl,4)}</td><td>{num(w.expectancy,4)}</td><td>{num(w.trades_per_day,2)}</td><td>{num(w.equity,4)}</td><td>{num(w.fees,4)}</td><td>{pct(w.max_drawdown)}</td><td>{num(w.cash_benchmark,4)}</td><td>{num(w.passive_benchmark_estimate,4)}</td><td>{str(w.research_status)}</td></tr>})}
        </tbody></table></div>
        <p>Capital virtual: 20 por carteira independente. Mínimo de referência: 5 em moeda de cotação, sujeito a arredondamento, filtros atuais e conta. Comparação passiva apenas para USDT, taxa anual indicativa de 1,167489% observada em 13/12/2026, não garantida. Ranking exploratório, moedas distintas; não somar carteiras.</p>
        <p>Custos nas operações com detalhamento novo: {Object.entries(obj(discovery.data?.wallets)).filter(([,v])=>Number(obj(obj(v).cost_diagnostics).closed_trades)>0).map(([key,v])=>{const c=obj(obj(v).cost_diagnostics); return `${key}: ${str(c.closed_trades)} operações, taxas ${num(c.fees,4)}, spread ${num(c.spread,4)}, slippage ${num(c.slippage,4)}, movimento de preço ${num(c.midpoint_pnl,4)}`}).join(" · ") || "aguardando operações"}. Valores em moeda de cotação; histórico anterior não possui decomposição completa.</p>
        <p>Triagem automática, somente pesquisa: {Array.isArray(obj(discovery.data?.research_triage).items) ? (obj(discovery.data?.research_triage).items as unknown[]).filter((v)=>["NEGATIVE_AFTER_COSTS","INVESTIGATE_ONLY"].includes(str(obj(v).status))).map((v)=>`${str(obj(v).strategy)}: ${str(obj(v).status)}`).join(" · ") || "sem sinalização com amostra mínima" : "aguardando dados"}. Nenhuma sinalização autoriza operação.</p>
        <p>Sinais recentes: {Array.isArray(discovery.data?.events) ? discovery.data.events.slice(-5).map((event: unknown) => {const e=obj(event); return `${date(e.at)} ${str(e.strategy)} ${str(e.action)}`}).join(" · ") || "nenhum" : "aguardando dados"}</p>
      </Panel>
      <div className="grid-three">
        <Kpi
          label="Oportunidades aprovadas"
          value="0"
          sub="Nenhuma candidata qualificada"
        />
        <Kpi
          label="Capital de referência"
          value="17,8213"
          unit="USDT"
          sub="Snapshot manual de 13/12/2026"
        />
        <Kpi
          label="Decisão atual"
          value="CAIXA"
          sub="Nenhuma obrigação de operar"
          color="warning"
        />
      </div>
      <Panel title="Ranking econômico" meta="Nenhuma execução financeira">
        <div className="table-toolbar">
          <select
            className="select"
            aria-label="Mercado das oportunidades"
            value={market}
            onChange={(e) => setMarket(e.target.value)}
          >
            {[
              "Todos os mercados",
              "Criptomoedas",
              "Câmbio",
              "Ouro e commodities",
              "Ações e ETFs",
              "Arbitragem",
              "Rendimentos",
            ].map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
          <label className="muted">
            <input
              type="checkbox"
              checked={capital}
              onChange={(e) => setCapital(e.target.checked)}
            />{" "}
            Viável para meu capital
          </label>
          <Pill value="ECONOMIC_NO_GO" />
        </div>
        <Empty
          title={q.data?.message ?? "Consultando evidências…"}
          detail={`${market}${capital ? " · capital informado" : ""}. ${q.data?.evidence_source ?? "Nenhum resultado será inventado."}`}
        />
      </Panel>
      <Panel title="Critérios congelados" className="section-gap">
        <div className="mini-list">
          {[
            [
              "Qualidade e causalidade",
              "Sem dados futuros, lacunas ocultas ou amostra inadequada",
            ],
            ["Retorno e risco", "PF ≥ 1,30 · Sharpe ≥ 1 · drawdown ≤ 20%"],
            [
              "Robustez",
              "Expectativa / OOS positivos, custos duplicados e benchmark",
            ],
            ["Elegibilidade", "Brasil e conta separados dos dados públicos"],
            ["Invalidação", "Falha em qualquer gate impede aprovação"],
          ].map(([a, b]) => (
            <div className="mini-row" key={a}>
              <strong>{a}</strong>
              <span className="muted">{b}</span>
            </div>
          ))}
        </div>
      </Panel>
    </>
  );
}
function Laboratory() {
  const cache = useQueryClient(),
    location = useLocation(),
    jobs = useApi<Job[]>("/experiments", 2000);
  const [selected, setSelected] = useState<string | null>(
      new URLSearchParams(location.search).get("job"),
    ),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    strategy: "sma200",
    symbol: "BNBUSDT",
    timeframe: "1d",
    start: "2023-01-01",
    end: "2026-12-12",
    capital: "17.82128608",
    lookback: "200",
    fee_bps: "10",
    spread_bps: "2",
    slippage_bps: "3",
    cost_multiplier: "1",
    latency_bars: "1",
  });
  const detail = useQuery<
    Job & { points: { at: string; equity: string; benchmark: string }[] }
  >({
    queryKey: ["research", "job", selected],
    queryFn: () => apiGet(`/backtests/${selected}`),
    enabled: !!selected,
    refetchInterval: 2000,
  });
  async function submit() {
    setBusy(true);
    setMessage("");
    try {
      const r = await apiPost<{ id: string }>("/backtests", {
        ...form,
        lookback: Number(form.lookback),
        latency_bars: Number(form.latency_bars),
      });
      setSelected(r.id);
      setMessage(
        "Experimento registrado. Simulação offline, sem autorização econômica.",
      );
      void cache.invalidateQueries({ queryKey: ["research", "/experiments"] });
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Falha ao registrar.");
    } finally {
      setBusy(false);
    }
  }
  async function cancel(id: string) {
    try {
      await apiPost(`/backtests/${id}/cancel`, {});
      void jobs.refetch();
      void detail.refetch();
    } catch {
      setMessage("Cancelamento indisponível.");
    }
  }
  async function download(format: string) {
    if (!selected) return;
    const r = await fetch(
      `${getApiBaseUrl()}/backtests/${selected}/export?format=${format}`,
      { headers: getAuthHeaders() },
    );
    if (!r.ok) {
      setMessage("Exportação indisponível.");
      return;
    }
    const url = URL.createObjectURL(await r.blob()),
      a = document.createElement("a");
    a.href = url;
    a.download = `research-${selected}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  }
  const fields: {
    key: keyof typeof form;
    label: string;
    type?: string;
    options?: [string, string][];
  }[] = [
    {
      key: "strategy",
      label: "Estratégia / baseline",
      options: [
        ["sma200", "Tendência SMA"],
        ["momentum90", "Momentum absoluto"],
        ["buy_hold", "Buy and Hold"],
        ["cash", "Caixa"],
      ],
    },
    {
      key: "symbol",
      label: "Ativo",
      options: [
        ["BTCUSDT", "BTCUSDT"],
        ["ETHUSDT", "ETHUSDT"],
        ["BNBUSDT", "BNBUSDT"],
        ["SOLUSDT", "SOLUSDT"],
      ],
    },
    { key: "start", label: "Início", type: "date" },
    { key: "end", label: "Fim (último completo)", type: "date" },
    { key: "capital", label: "Capital independente · USDT", type: "number" },
    { key: "lookback", label: "Janela (20–300)", type: "number" },
    { key: "fee_bps", label: "Taxa taker · bps/lado", type: "number" },
    { key: "spread_bps", label: "Spread total · bps", type: "number" },
    { key: "slippage_bps", label: "Slippage · bps/lado", type: "number" },
    {
      key: "cost_multiplier",
      label: "Cenário de custos",
      options: [
        ["1", "Base conservadora"],
        ["1.5", "1,5×"],
        ["2", "2×"],
        ["3", "3×"],
      ],
    },
    {
      key: "latency_bars",
      label: "Latência · candles",
      options: [
        ["1", "1 candle"],
        ["2", "2 candles"],
        ["3", "3 candles"],
      ],
    },
  ];
  const m = obj(detail.data?.result?.metrics);
  const points =
    detail.data?.points
      ?.filter(
        (_, i, all) => i % Math.max(1, Math.floor(all.length / 600)) === 0,
      )
      .map((p) => ({
        date: new Date(p.at).toLocaleDateString("pt-BR", { timeZone: "UTC" }),
        Estratégia: Number(p.equity),
        "Buy and Hold": Number(p.benchmark),
      })) ?? [];
  return (
    <>
      <Title
        title="Laboratório quantitativo"
        description="Execução causal, custos explícitos, benchmark e rastreabilidade. Nenhuma ordem é enviada."
      />
      <Notice>
        Histórico já examinado. Limites: um job offline em execução, fila de
        três e vinte experimentos por dia. Pesquisa diária; intradiário com
        anomalias não é aprovado automaticamente.
      </Notice>
      <Panel
        title="Configurar experimento"
        meta="RESEARCH ONLY · parâmetros limitados"
      >
        <div className="panel-body">
          <div className="form-grid">
            {fields.map((f) => (
              <div className="form-field" key={f.key}>
                <label htmlFor={`lab-${f.key}`}>{f.label}</label>
                {f.options ? (
                  <select
                    className="select"
                    id={`lab-${f.key}`}
                    value={form[f.key]}
                    onChange={(e) =>
                      setForm({ ...form, [f.key]: e.target.value })
                    }
                  >
                    {f.options.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    className="input"
                    id={`lab-${f.key}`}
                    type={f.type ?? "text"}
                    step="any"
                    value={form[f.key]}
                    onChange={(e) =>
                      setForm({ ...form, [f.key]: e.target.value })
                    }
                  />
                )}
              </div>
            ))}
          </div>
          <div className="toolbar section-gap">
            <button
              className="btn primary"
              disabled={busy}
              onClick={() => void submit()}
            >
              <PlayArrowOutlined />
              {busy ? "Registrando…" : "Executar simulação offline"}
            </button>
            <span className="muted" style={{ fontSize: 10 }}>
              Benchmark: Buy and Hold · mesmo modelo de custos · seed 7
            </span>
          </div>
        </div>
      </Panel>
      {message && (
        <div className="section-gap">
          <Notice type="blue">{message}</Notice>
        </div>
      )}
      <div className="grid-main section-gap">
        <Panel
          title="Fila e histórico"
          meta={`${jobs.data?.length ?? 0} registros`}
        >
          <Table
            data={jobs.data ?? []}
            columns={[
              ...jobColumns,
              {
                key: "actions",
                title: "",
                render: (r) =>
                  ["QUEUED", "RUNNING", "CANCEL_REQUESTED"].includes(
                    String(r.status),
                  ) ? (
                    <button
                      className="btn danger"
                      onClick={(e) => {
                        e.stopPropagation();
                        void cancel(String(r.id));
                      }}
                    >
                      Cancelar
                    </button>
                  ) : null,
              },
            ]}
            onRow={(r) => setSelected(String(r.id))}
          />
        </Panel>
        <Panel
          title="Resultado selecionado"
          meta={
            detail.data ? (
              <Pill value={detail.data.status} />
            ) : (
              "Selecione um experimento"
            )
          }
        >
          {detail.data ? (
            <div className="panel-body">
              <div
                className="details-grid"
                style={{ gridTemplateColumns: "1fr 1fr" }}
              >
                {[
                  ["Capital final", num(m.final_equity, 6)],
                  ["Retorno líquido", pct(m.net_return)],
                  ["Drawdown", pct(m.max_drawdown)],
                  ["Sharpe", num(m.sharpe)],
                  ["Profit Factor", num(m.profit_factor)],
                  ["Operações", num(m.trades, 0)],
                  ["Taxas", num(m.fees_quote, 6)],
                  ["Spread + slippage", num(m.spread_slippage, 6)],
                ].map(([a, b]) => (
                  <div key={a}>
                    <dt>{a}</dt>
                    <dd>{b}</dd>
                  </div>
                ))}
              </div>
              {detail.data.error && (
                <p className="negative">{detail.data.error}</p>
              )}
              <div className="toolbar section-gap">
                <button
                  className="btn"
                  disabled={detail.data.status !== "DONE"}
                  onClick={() => void download("json")}
                >
                  Exportar JSON
                </button>
                <button
                  className="btn"
                  disabled={detail.data.status !== "DONE"}
                  onClick={() => void download("csv")}
                >
                  CSV
                </button>
              </div>
              <p className="muted overflow-safe" style={{ fontSize: 10 }}>
                Run hash: {str(detail.data.result?.run_hash)}
              </p>
            </div>
          ) : (
            <Empty
              title="Nenhum resultado selecionado"
              detail="Execute uma simulação ou selecione um experimento existente."
            />
          )}
        </Panel>
      </div>
      <Panel
        title="Curva patrimonial da simulação"
        meta="Sem atribuição à conta real"
      >
        <SeriesChart data={points} keys={["Estratégia", "Buy and Hold"]} />
      </Panel>
      {detail.data?.result && (
        <div className="section-gap">
          <Notice>{str(detail.data.result.reason)}</Notice>
        </div>
      )}
    </>
  );
}
function EconomicResults() {
  const q = useApi<{ rows: Row[]; approved: number; classification: string }>(
    "/research-results",
  );
  const [capital, setCapital] = useState("17.82128608"),
    [cost, setCost] = useState("1");
  return (
    <>
      <Notice>
        Estudo de desenvolvimento desde 2018. Filtros atuais não são filtros
        históricos. Universo sem deslistados. Nenhuma validação final inédita;
        nenhuma estratégia aprovada.
      </Notice>
      <Panel
        title="Rotação mensal · lote pré-registrado"
        meta="4 variantes · 176 cenários · 88 benchmarks"
      >
        <div className="table-toolbar">
          <select
            className="select"
            aria-label="Capital do estudo"
            value={capital}
            onChange={(e) => setCapital(e.target.value)}
          >
            {[
              "17.82128608",
              "20",
              "30",
              "50",
              "100",
              "250",
              "500",
              "1000",
              "2500",
              "5000",
              "10000",
            ].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <select
            className="select"
            aria-label="Custos do estudo"
            value={cost}
            onChange={(e) => setCost(e.target.value)}
          >
            {["1", "1.5", "2", "3"].map((v) => (
              <option key={v} value={v}>
                Custos {v}×
              </option>
            ))}
          </select>
        </div>
        <Table
          data={(q.data?.rows ?? []).filter(
            (r) => r.capital_initial === capital && r.cost_multiplier === cost,
          )}
          columns={[
            { key: "positions", title: "Posições" },
            {
              key: "capital_final",
              title: "USDT final",
              render: (r) => num(r.capital_final, 4),
            },
            {
              key: "net_return",
              title: "Retorno líquido",
              render: (r) => pct(r.net_return),
            },
            {
              key: "max_drawdown",
              title: "Drawdown",
              render: (r) => pct(r.max_drawdown),
            },
            { key: "sharpe", title: "Sharpe", render: (r) => num(r.sharpe) },
            { key: "fees", title: "Taxas", render: (r) => num(r.fees, 4) },
            { key: "rejected_orders", title: "Rejeições" },
            {
              key: "classification",
              title: "Validação",
              render: (r) => <Pill value={r.classification} />,
            },
          ]}
        />
      </Panel>
    </>
  );
}
function Experiments() {
  const q = useApi<Job[]>("/experiments", 2000),
    nav = useNavigate();
  return (
    <>
      <Title
        title="Experimentos e processamento"
        description="Identificação, configuração, seed, dados e resultados de cada execução."
        actions={
          <Link className="btn primary" to="/laboratory">
            Novo experimento
          </Link>
        }
      />
      <EconomicResults />
      <Panel title="Registro de experimentos" className="section-gap">
        <Table
          data={q.data ?? []}
          columns={[
            ...jobColumns,
            {
              key: "error",
              title: "Observação",
              render: (r) =>
                r.error ? str(r.error) : "Pesquisa, sem aprovação econômica",
            },
          ]}
          onRow={(r) => nav(`/laboratory?job=${r.id}`)}
        />
      </Panel>
    </>
  );
}
function DataQuality() {
  const q = useApi<Dataset[]>("/datasets"),
    progress = useApi<Row>("/downloads", 5000);
  return (
    <>
      <Title
        title="Qualidade dos dados"
        description="Proveniência, cobertura, checksums e impedimentos conhecidos."
      />
      <Notice type="blue">
        Os datasets 1h possuem anomalias conhecidas. Não há preenchimento
        artificial de lacunas; qualidade inadequada impede aprovação econômica.
      </Notice>
      <Panel
        title="Data lake Parquet"
        meta="DuckDB para consultas · Polars para transformação"
      >
        <Table
          data={q.data ?? []}
          columns={[
            { key: "symbol", title: "Ativo" },
            { key: "timeframe", title: "Timeframe" },
            {
              key: "rows",
              title: "Candles",
              numeric: true,
              render: (r) => num(r.rows, 0),
            },
            {
              key: "first_candle",
              title: "Primeiro",
              render: (r) => date(r.first_candle),
            },
            {
              key: "last_candle",
              title: "Último",
              render: (r) => date(r.last_candle),
            },
            {
              key: "quality_flags",
              title: "Qualidade",
              render: (r) =>
                Array.isArray(r.quality_flags) && r.quality_flags.length ? (
                  <span className="warning">
                    {(r.quality_flags as string[]).join(", ")}
                  </span>
                ) : (
                  <span className="positive">Sem flags neste catálogo</span>
                ),
            },
            {
              key: "sha256",
              title: "SHA-256",
              render: (r) => (
                <span title={str(r.sha256)} className="muted">
                  {str(r.sha256).slice(0, 16)}…
                </span>
              ),
            },
          ]}
        />
      </Panel>
      <Panel title="Downloads e expansão" className="section-gap">
        <div className="mini-list">
          <div className="mini-row">
            <strong>Status</strong>
            <span>{str(progress.data?.status)}</span>
          </div>
          <div className="mini-row">
            <strong>Processados / total</strong>
            <span>
              {str(progress.data?.processed)} / {str(progress.data?.total)}
            </span>
          </div>
          <p className="muted">
            Expansão diária concluída para o lote registrado; resolu??es
            adicionais e deslistados permanecem pendentes. Nenhum download
            pesado em execu??o.
          </p>
        </div>
      </Panel>
    </>
  );
}
function Macro() {
  const q = useApi<Row[]>("/macroeconomics"),
    [message, setMessage] = useState("");
  async function refresh() {
    setMessage("Consultando fontes públicas…");
    try {
      await apiPost("/macroeconomics/refresh", {});
      await q.refetch();
      setMessage(
        "Consulta concluída. Datas de publicação/revisão desconhecidas impedem uso point-in-time automático.",
      );
    } catch {
      setMessage("Fonte indisponível; nenhum valor foi inventado.");
    }
  }
  return (
    <>
      <Title
        title="Macroeconomia"
        description="Referência, publicação, revisão e disponibilidade efetiva são dimensões separadas."
        actions={
          <button className="btn" onClick={() => void refresh()}>
            <RefreshOutlined />
            Consultar fontes públicas
          </button>
        }
      />
      {message && <Notice type="blue">{message}</Notice>}
      <Panel title="Indicadores macroeconômicos">
        <Table
          data={q.data ?? []}
          columns={[
            { key: "indicator", title: "Indicador" },
            {
              key: "value",
              title: "Valor",
              numeric: true,
              render: (r) => num(r.value, 4),
            },
            { key: "unit", title: "Unidade" },
            { key: "reference_at", title: "Referência" },
            { key: "published_at", title: "Publicação" },
            { key: "source", title: "Fonte" },
            {
              key: "status",
              title: "Disponibilidade",
              render: (r) => <Pill value={r.status} />,
            },
          ]}
        />
      </Panel>
      <Notice type="blue">
        Observações atuais sem histórico de divulgação e revisão não podem ser
        usadas como se fossem conhecidas no passado.
      </Notice>
    </>
  );
}
function Correlations() {
  const q = useApi<{
    symbols: string[];
    matrix: number[][];
    observations: number;
    period: string;
  }>("/correlations");
  return (
    <>
      <Title
        title="Correlações"
        description="Correlação de retornos diários. Correlação não garante diversificação futura."
      />
      <Panel
        title="Matriz · últimos 365 candles comuns"
        meta={`${q.data?.observations ?? 0} observações`}
      >
        <div className="table-wrap matrix-wrap">
          {q.data ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Ativo</th>
                  {q.data.symbols.map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {q.data.symbols.map((s, i) => (
                  <tr key={s}>
                    <td>
                      <strong>{s}</strong>
                    </td>
                    {q.data?.matrix[i].map((v, j) => (
                      <td
                        key={j}
                        className="correlation-cell"
                        style={{
                          background: `rgba(59,130,246,${Math.abs(v) * 0.25})`,
                        }}
                      >
                        {num(v, 3)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Load error={q.error} />
          )}
        </div>
        <div className="table-note">{q.data?.period}</div>
      </Panel>
    </>
  );
}
function Passive({ kind }: { kind: "arbitrage" | "yields" }) {
  const q = useApi<{ message: string; status: string; items?: Row[] }>(
    `/${kind}`,
  );
  return (
    <>
      <Title
        title={
          kind === "arbitrage" ? "Arbitragem passiva" : "Rendimentos e Earn"
        }
        description="Somente observação de dados públicos. Preços teóricos e promoções não comprovam execução ou rendimento futuro."
      />
      <Notice>
        Ordens, aplicações, resgates e conversões estão bloqueados. Nenhuma
        chave financeira é utilizada.
      </Notice>
      <Panel
        title={
          kind === "arbitrage"
            ? "Rotas verificadas"
            : "Produtos e condições verificadas"
        }
        meta={<Pill value={q.data?.status ?? "INSUFFICIENT_DATA"} />}
      >
        <Empty
          title={
            kind === "arbitrage"
              ? "Nenhuma arbitragem executável comprovada"
              : "Nenhum rendimento elegível validado"
          }
          detail={q.data?.message ?? "Consultando evidências disponíveis."}
        />
      </Panel>
      <Panel title="Critérios e limitações" className="section-gap">
        <div className="mini-list">
          {(kind === "arbitrage"
            ? [
                ["Execução", "Nunca enviar ordens"],
                ["Preços", "Bid/ask, não fechamento de candles"],
                [
                  "Viabilidade",
                  "Profundidade, sincronização, filtros, custos e latência",
                ],
              ]
            : [
                ["Taxas", "APR/APY promocionais não são permanentes"],
                [
                  "Elegibilidade",
                  "Brasil, API e conta são verificações separadas",
                ],
                ["Soft Staking", "Somente indicação manual; taxa desconhecida"],
              ]
          ).map(([a, b]) => (
            <div className="mini-row" key={a}>
              <strong>{a}</strong>
              <span className="muted">{b}</span>
            </div>
          ))}
        </div>
      </Panel>
    </>
  );
}
function Infrastructure() {
  const q = useApi<Infra>("/infrastructure", 10000);
  if (!q.data) return <Load error={q.error} />;
  const d = q.data;
  return (
    <>
      <Title
        title="Infraestrutura"
        description="Saúde, recursos e isolamento do ambiente local de pesquisa."
        actions={
          <button className="btn" onClick={() => void q.refetch()}>
            <RefreshOutlined />
            Atualizar
          </button>
        }
      />
      <div className="grid-three">
        <Kpi
          label="Memória do backend"
          value={num(d.process_memory_mb, 0)}
          unit="MiB"
          sub="Processo de pesquisa, sem execução financeira"
        />
        <Kpi
          label="Memória disponível no host"
          value={num(d.memory_available_mb, 0)}
          unit="MiB"
          sub={`${num(d.memory_used_percent, 0)}% em uso · recursos limitados`}
        />
        <Kpi
          label="Disco disponível"
          value={num(d.disk_free_gb, 1)}
          unit="GiB"
          sub="Sem downloads pesados indefinidos"
        />
      </div>
      <div className="grid-two">
        <Panel title="Serviços locais">
          <Table
            data={d.services}
            columns={[
              { key: "name", title: "Serviço" },
              { key: "port", title: "Porta local", numeric: true },
              {
                key: "status",
                title: "Estado",
                render: (r) => <Pill value={r.status} />,
              },
            ]}
          />
        </Panel>
        <Panel title="Banco e isolamento">
          <div className="panel-body">
            <Pill value="healthy" />
            <p className="muted overflow-safe">{d.postgres_version}</p>
            <div className="mini-list">
              {[
                ["MariaDB original", "Preservado"],
                ["Migração operacional", "Não executada"],
                ["LIVE / Paper operacional", "BLOQUEADOS"],
                ["Redis / TimescaleDB", "Não necessários"],
              ].map(([a, b]) => (
                <div className="mini-row" key={a}>
                  <span>{a}</span>
                  <strong>{b}</strong>
                </div>
              ))}
            </div>
          </div>
        </Panel>
      </div>
      <Panel title="Validação das cópias migradas">
        <Table
          data={d.migration}
          columns={[
            { key: "id", title: "Execução" },
            { key: "source_kind", title: "Origem" },
            {
              key: "validated",
              title: "Integridade fixture",
              render: (r) => (r.validated ? "Validada" : "Bloqueada"),
            },
            {
              key: "financially_trusted",
              title: "Fonte financeira real",
              render: (r) => (r.financially_trusted ? "Confiável" : "NÃO"),
            },
            { key: "at", title: "Verificação", render: (r) => date(r.at) },
          ]}
        />
        <div className="table-note">{d.financial_integrity}</div>
      </Panel>
    </>
  );
}
function Audit() {
  const q = useApi<Row[]>("/audit", 5000);
  return (
    <>
      <Title
        title="Auditoria científica e de acesso"
        description="Eventos rastreáveis de pesquisa, sem senhas, tokens ou strings completas de conexão."
      />
      <Panel title="Eventos do usuário">
        <Table
          data={q.data ?? []}
          columns={[
            { key: "at", title: "Data", render: (r) => date(r.at) },
            { key: "action", title: "Evento" },
            {
              key: "detail",
              title: "Referência",
              render: (r) => (
                <span className="muted overflow-safe">
                  {JSON.stringify(r.detail).slice(0, 220)}
                </span>
              ),
            },
          ]}
        />
      </Panel>
    </>
  );
}
function Regimes({ ranking = false }: { ranking?: boolean }) {
  const q = useApi<{ items: Row[]; method: string }>("/regimes");
  return (
    <>
      <Title
        title={
          ranking ? "Ranking descritivo de momentum" : "Regimes de mercado"
        }
        description="Indicadores causais de candles diários completos; ranking histórico n?o ? previsão nem recomenda??o."
      />
      <Notice>
        Universo selecionado e sem ativos deslistados. Disponibilidade regional
        e custos n?o concedem aprova??o econômica.
      </Notice>
      <Panel
        title={ranking ? "Momentum de 90 dias" : "Classifica??o interpretável"}
      >
        <Table
          data={q.data?.items ?? []}
          columns={[
            { key: "symbol", title: "Ativo" },
            {
              key: "asof",
              title: "Candle UTC",
              render: (r) => String(r.asof).slice(0, 10),
            },
            {
              key: "regime",
              title: "Regime",
              render: (r) => <Pill value={r.regime} />,
            },
            {
              key: "momentum90",
              title: "Momentum 90d",
              render: (r) => pct(r.momentum90),
            },
            { key: "adx14", title: "ADX14", render: (r) => num(r.adx14) },
            {
              key: "volatility",
              title: "Volatilidade anual",
              render: (r) => pct(r.volatility),
            },
          ]}
        />
        <p className="muted">{q.data?.method}</p>
      </Panel>
    </>
  );
}
function Controls({ page }: { page: string }) {
  const titles: Record<string, string> = {
    risk: "Gestão de risco",
    security: "Segurança",
    settings: "Configurações",
    regimes: "Regimes de mercado",
    ranking: "Ranking de ativos",
    stocks: "Ações americanas",
    etfs: "ETFs",
    gold: "Ouro e commodities",
    forex: "Câmbio e stablecoins",
  };
  if (page === "regimes" || page === "ranking")
    return <Regimes ranking={page === "ranking"} />;
  if (page === "gold" || page === "forex")
    return (
      <Markets
        initialClass={page === "gold" ? "Ouro e commodities" : "Câmbio"}
      />
    );
  if (page === "stocks" || page === "etfs") {
    const symbols =
      page === "stocks"
        ? [
            "AAPL",
            "MSFT",
            "NVDA",
            "GOOGL",
            "AMZN",
            "META",
            "AMD",
            "TSLA",
            "AVGO",
            "JPM",
            "BRK.B",
            "KO",
            "WMT",
            "XOM",
          ]
        : [
            "SPY",
            "QQQ",
            "GLD",
            "SLV",
            "TLT",
            "SGOV",
            "XLE",
            "XLK",
            "SMH",
            "EWZ",
            "IWM",
            "DIA",
            "VOO",
            "VTI",
            "XLF",
            "XLV",
            "USO",
          ];
    return (
      <>
        <Title
          title={titles[page]}
          description="Universo solicitado para investigação; disponibilidade na Binance Brasil não presumida."
        />
        <Notice>
          Ativos tradicionais, ETFs e tokens não são equivalentes. São
          necessários preços ajustados, eventos corporativos, calendários e
          custos verificados.
        </Notice>
        <Panel title="Universo de pesquisa">
          <Table
            data={symbols.map((symbol) => ({
              symbol,
              status: "INSUFFICIENT_DATA",
              region: "Desconhecida",
              api: "Não verificada",
              execution: "BLOQUEADA",
            }))}
            columns={[
              { key: "symbol", title: "Instrumento" },
              {
                key: "status",
                title: "Dados",
                render: (r) => <Pill value={r.status} />,
              },
              { key: "region", title: "Brasil" },
              { key: "api", title: "API" },
              { key: "execution", title: "Execução" },
            ]}
          />
        </Panel>
      </>
    );
  }
  return (
    <>
      <Title
        title={titles[page] ?? "Pesquisa"}
        description="Políticas do ambiente de pesquisa; não alteram configurações financeiras originais."
      />
      <div className="grid-two">
        <Panel title="Política ativa">
          <div className="mini-list">
            {[
              ["Ambiente", "RESEARCH MODE"],
              ["LIVE", "BLOQUEADO"],
              ["Paper operacional", "BLOQUEADO"],
              ["Alavancagem", "NÃO PERMITIDA"],
              ["Jobs simultâneos", "1"],
              ["Orçamento exploratório", "20 por usuário / dia"],
              ["Fila máxima", "3"],
              ["Sessão", "15 minutos"],
            ].map(([a, b]) => (
              <div className="mini-row" key={a}>
                <span>{a}</span>
                <strong>{b}</strong>
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="Critérios de confiança">
          <div className="panel-body">
            <Notice type="blue">
              Nenhuma classificação de pesquisa autoriza movimentação
              financeira.
            </Notice>
            <p>
              Regimes e rankings exigem indicadores causais e cobertura
              conhecida. Informações ausentes não são substituídas por
              estimativas fictícias.
            </p>
            <p className="muted">
              Capital mínimo técnico depende dos filtros. Capital estratégico e
              economicamente eficiente dependem de custos e vantagem
              demonstrada. O patrimônio manual não é saldo livre.
            </p>
          </div>
        </Panel>
      </div>
    </>
  );
}
const navigation = [
  {
    title: "VISÃO GERAL",
    items: [
      ["/", "Dashboard", "dashboard"],
      ["/portfolio", "Portfólio", "wallet"],
      ["/markets", "Mercados", "market"],
      ["/opportunities", "Oportunidades", "insights"],
    ],
  },
  {
    title: "PESQUISA",
    items: [
      ["/strategies", "Estratégias", "science"],
      ["/laboratory", "Laboratório quantitativo", "science"],
      ["/experiments", "Experimentos e backtests", "insights"],
      ["/comparison", "Comparador", "compare"],
    ],
  },
  {
    title: "MERCADOS",
    items: [
      ["/crypto", "Criptomoedas", "market"],
      ["/forex", "Câmbio e stablecoins", "public"],
      ["/gold", "Ouro e commodities", "public"],
      ["/stocks", "Ações americanas", "insights"],
      ["/etfs", "ETFs", "insights"],
      ["/macroeconomics", "Macroeconomia", "public"],
    ],
  },
  {
    title: "INTELIGÊNCIA",
    items: [
      ["/regimes", "Regimes de mercado", "insights"],
      ["/arbitrage", "Arbitragem passiva", "compare"],
      ["/yields", "Rendimentos", "wallet"],
      ["/correlations", "Correlações", "insights"],
      ["/ranking", "Ranking de ativos", "insights"],
    ],
  },
  {
    title: "CONTROLE",
    items: [
      ["/risk", "Gestão de risco", "shield"],
      ["/history", "Histórico preservado", "storage"],
      ["/audit", "Auditoria científica", "shield"],
      ["/data-quality", "Qualidade dos dados", "storage"],
    ],
  },
  {
    title: "SISTEMA",
    items: [
      ["/infrastructure", "Infraestrutura", "storage"],
      ["/logs", "Logs de pesquisa", "storage"],
      ["/settings", "Configurações", "settings"],
      ["/security", "Segurança", "shield"],
    ],
  },
];
function Icon({ name }: { name: string }) {
  const icons: Record<string, ReactNode> = {
    dashboard: <DashboardOutlined />,
    wallet: <AccountBalanceWalletOutlined />,
    market: <CandlestickChartOutlined />,
    science: <ScienceOutlined />,
    insights: <InsightsOutlined />,
    compare: <CompareArrowsOutlined />,
    public: <PublicOutlined />,
    shield: <ShieldOutlined />,
    storage: <StorageOutlined />,
    settings: <SettingsOutlined />,
  };
  return <>{icons[name] ?? <InsightsOutlined />}</>;
}
function Content({ path }: { path: string }) {
  if (path === "/") return <Dashboard />;
  if (path.startsWith("/markets/"))
    return <MarketDetail symbol={decodeURIComponent(path.split("/")[2])} />;
  switch (path) {
    case "/markets":
      return <Markets />;
    case "/crypto":
      return <Markets initialClass="Criptomoeda" />;
    case "/portfolio":
    case "/history":
      return <Portfolio />;
    case "/strategies":
      return <Strategies />;
    case "/comparison":
      return <Strategies comparison />;
    case "/opportunities":
      return <Opportunities />;
    case "/laboratory":
      return <Laboratory />;
    case "/experiments":
      return <Experiments />;
    case "/data-quality":
      return <DataQuality />;
    case "/macroeconomics":
      return <Macro />;
    case "/correlations":
      return <Correlations />;
    case "/arbitrage":
      return <Passive kind="arbitrage" />;
    case "/yields":
      return <Passive kind="yields" />;
    case "/infrastructure":
      return <Infrastructure />;
    case "/audit":
    case "/logs":
      return <Audit />;
    default:
      return <Controls page={path.slice(1)} />;
  }
}
export function ResearchApp() {
  const [authenticated, setAuthenticated] = useState(isAuthenticated()),
    [collapsed, setCollapsed] = useState(false),
    [mobile, setMobile] = useState(false),
    [search, setSearch] = useState(""),
    [notifications, setNotifications] = useState(false);
  const location = useLocation(),
    navigate = useNavigate(),
    cache = useQueryClient();
  const user = useQuery<{ username: string; role: string }>({
      queryKey: ["research", "me"],
      queryFn: () => apiGet("/me"),
      enabled: authenticated,
      retry: false,
    }),
    pref = useQuery<Pref>({
      queryKey: ["research", "/preferences"],
      queryFn: () => apiGet("/preferences"),
      enabled: authenticated,
    });
  useEffect(() => {
    const handler = () => {
      setAuthenticated(false);
      cache.clear();
    };
    window.addEventListener(AUTH_REQUIRED_EVENT, handler);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, handler);
  }, [cache]);
  useEffect(() => {
    if (pref.data) setCollapsed(pref.data.collapsed);
  }, [pref.data]);
  useEffect(() => {
    setMobile(false);
    setNotifications(false);
    document.title = `CryptoTrade · ${location.pathname === "/" ? "Pesquisa" : location.pathname.slice(1)}`;
  }, [location.pathname]);
  async function toggle() {
    if (window.innerWidth < 600) {
      setMobile(!mobile);
      return;
    }
    const next = !collapsed;
    setCollapsed(next);
    try {
      await apiPut("/preferences", {
        favorites: pref.data?.favorites ?? [],
        columns: pref.data?.columns ?? [],
        collapsed: next,
      });
      void pref.refetch();
    } catch {
      /* local preference retained */
    }
  }
  if (!authenticated)
    return (
      <div className="research-login">
        <LoginPage
          onAuthenticated={() => {
            cache.clear();
            setAuthenticated(true);
          }}
        />
      </div>
    );
  return (
    <div
      className={`research-shell ${collapsed ? "collapsed" : ""} ${mobile ? "mobile-open" : ""}`}
    >
      <div className="mobile-menu-overlay" onClick={() => setMobile(false)} />
      <aside className="research-sidebar" aria-label="Navegação principal">
        <Link className="brand" to="/">
          <span className="brand-symbol">C</span>
          {!collapsed && (
            <div className="brand-text">
              <strong>CryptoTrade</strong>
              <small>QUANTITATIVE RESEARCH</small>
            </div>
          )}
        </Link>
        <nav className="research-nav">
          {navigation.map((group) => (
            <div className="nav-group" key={group.title}>
              {!collapsed && (
                <div className="nav-group-label">{group.title}</div>
              )}
              {group.items.map(([path, label, icon]) => (
                <Link
                  key={path}
                  title={label}
                  className={`nav-item ${location.pathname === path ? "active" : ""}`}
                  to={path}
                >
                  <Icon name={icon} />
                  {!collapsed && <span className="nav-text">{label}</span>}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        {!collapsed && (
          <div className="nav-foot">
            <span className="status-dot" />
            Ambiente local isolado
            <br />
            Nenhuma execução financeira
          </div>
        )}
      </aside>
      <div className="research-main">
        <header className="topbar">
          <div className="top-left">
            <button
              className="icon-button"
              aria-label="Recolher ou expandir navegação"
              onClick={() => void toggle()}
            >
              <MenuOutlined />
            </button>
            <div className="global-search">
              <input
                aria-label="Pesquisa global de ativos"
                placeholder="Pesquisar ativo, par ou mercado…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    navigate("/markets?search=" + encodeURIComponent(search));
                    setSearch("");
                  }
                }}
              />
            </div>
            <span className="env-badge">RESEARCH MODE</span>
            <span className="live-lock">LIVE BLOQUEADO</span>
          </div>
          <div className="top-actions">
            <span className="top-time">
              <span className="status-dot" />
              Local ·{" "}
              {new Date().toLocaleTimeString("pt-BR", {
                hour: "2-digit",
                minute: "2-digit",
              })}
            </span>
            <select
              className="select"
              aria-label="Moeda de referência"
              defaultValue="USDT"
            >
              <option>USDT</option>
              <option disabled>USD · sem conversão válida</option>
              <option disabled>BRL · sem conversão válida</option>
              <option disabled>EUR · sem conversão válida</option>
            </select>
            <button
              className="icon-button"
              aria-label="Notificações de pesquisa"
              onClick={() => setNotifications(!notifications)}
            >
              <NotificationsNoneOutlined />
            </button>
            <div className="user-pill">
              <span className="avatar">
                {(user.data?.username ?? "U").slice(0, 1).toUpperCase()}
              </span>
              <span className="user-name">
                {user.data?.username ?? "Pesquisador"}
              </span>
              <button
                className="icon-button"
                aria-label="Sair e revogar sessão"
                onClick={() =>
                  void logout().finally(() => {
                    setAuthenticated(false);
                    cache.clear();
                  })
                }
              >
                <LogoutOutlined />
              </button>
            </div>
          </div>
          {notifications && (
            <div className="notification-panel">
              <strong>Alertas de pesquisa</strong>
              <p>LIVE e paper operacional bloqueados.</p>
              <p>Etapa 6: NO-GO econômico. Nenhuma estratégia aprovada.</p>
              <p className="muted">
                Patrimônio manual de 13/12/2026; sem sincronização da conta.
              </p>
            </div>
          )}
        </header>
        <main className="research-content">
          <Content key={location.pathname} path={location.pathname} />
          <footer className="status-footer">
            <span>
              <span className="status-dot" />
              CRYPTO TRADE · RESEARCH ONLY · PostgreSQL / Parquet / DuckDB /
              Polars
            </span>
            <span>
              LIVE bloqueado · Paper operacional bloqueado · Sem autorização
              econômica
            </span>
          </footer>
        </main>
      </div>
    </div>
  );
}

import { useState, useMemo } from "react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  LineChart,
  Line,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
} from "recharts";
export interface Candle {
  open_time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  sma20: number | null;
  sma50: number | null;
  sma200: number | null;
  rsi: number | null;
  macd: number | null;
  macd_signal: number | null;
  atr: number | null;
  bb_upper: number | null;
  bb_lower: number | null;
}
export function Empty({
  title = "Dados ainda não disponíveis",
  detail = "Nenhuma informação será fabricada para preencher esta visualização.",
}: {
  title?: string;
  detail?: string;
}) {
  return (
    <div className="empty-state">
      <span className="empty-mark">—</span>
      <strong>{title}</strong>
      <p>{detail}</p>
    </div>
  );
}
export function SeriesChart({
  data,
  keys,
  height = 260,
}: {
  data: Record<string, unknown>[];
  keys: string[];
  height?: number;
}) {
  if (!data.length)
    return (
      <Empty
        title="Sem histórico disponível"
        detail="O snapshot manual não possui curva histórica. Execute uma simulação para visualizar resultados reais do experimento."
      />
    );
  const colors = ["#3B82F6", "#F0B90B", "#16C784", "#b495f5"];
  return (
    <div
      style={{ width: "100%", height }}
      role="img"
      aria-label="Gráfico histórico do experimento"
    >
      <ResponsiveContainer>
        <AreaChart data={data}>
          <CartesianGrid stroke="#263140" strokeDasharray="3 3" />
          <XAxis
            dataKey="date"
            tick={{ fill: "#8B9BAC", fontSize: 10 }}
            minTickGap={55}
          />
          <YAxis
            tick={{ fill: "#8B9BAC", fontSize: 10 }}
            width={58}
            domain={["auto", "auto"]}
          />
          <Tooltip
            contentStyle={{
              background: "#10161D",
              border: "1px solid #263140",
              fontSize: 12,
            }}
          />
          <Legend />
          {keys.map((key, i) => (
            <Area
              key={key}
              type="monotone"
              dataKey={key}
              stroke={colors[i % colors.length]}
              fill={colors[i % colors.length]}
              fillOpacity={i === 0 ? 0.12 : 0}
              strokeWidth={1.5}
              dot={false}
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
export function CandleChart({ candles }: { candles: Candle[] }) {
  const [count, setCount] = useState(90),
    [hover, setHover] = useState<number | null>(null),
    [indicator, setIndicator] = useState("RSI"),
    [ma, setMa] = useState(true);
  const data = useMemo(() => candles.slice(-count), [candles, count]);
  if (!data.length) return <Empty />;
  const W = 1000,
    H = 290,
    left = 4,
    right = 76,
    top = 15,
    bottom = 30,
    plot = W - left - right;
  const min = Math.min(...data.map((d) => d.low)) * 0.985,
    max = Math.max(...data.map((d) => d.high)) * 1.015;
  const x = (i: number) => left + ((i + 0.5) * plot) / data.length,
    y = (value: number) =>
      top + ((max - value) / (max - min)) * (H - top - bottom);
  const point = data[Math.min(hover ?? data.length - 1, data.length - 1)];
  const overlay = (key: "sma20" | "sma200", color: string) => {
    const points = data
      .map((c, i) =>
        c[key] !== null ? `${x(i)},${y(c[key] as number)}` : null,
      )
      .filter(Boolean)
      .join(" ");
    return (
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.3" />
    );
  };
  return (
    <>
      <div className="chart-toolbar">
        <div className="segmented">
          {[30, 90, 180, 365].map((n) => (
            <button
              key={n}
              className={count === n ? "active" : ""}
              onClick={() => setCount(n)}
            >
              {n}D
            </button>
          ))}
        </div>
        <label>
          <input
            type="checkbox"
            checked={ma}
            onChange={(e) => setMa(e.target.checked)}
          />{" "}
          SMA20 / SMA200
        </label>
        <select
          aria-label="Indicador técnico"
          value={indicator}
          onChange={(e) => setIndicator(e.target.value)}
        >
          {["RSI", "MACD", "ATR", "Volume"].map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
      </div>
      <div className="candle-readout">
        <span>
          {new Date(point.open_time).toLocaleDateString("pt-BR", {
            timeZone: "UTC",
          })}
        </span>
        <span>
          O <b>{point.open.toLocaleString("pt-BR")}</b>
        </span>
        <span>
          H <b>{point.high.toLocaleString("pt-BR")}</b>
        </span>
        <span>
          L <b>{point.low.toLocaleString("pt-BR")}</b>
        </span>
        <span>
          C{" "}
          <b className={point.close >= point.open ? "positive" : "negative"}>
            {point.close.toLocaleString("pt-BR")}
          </b>
        </span>
      </div>
      <svg
        className="candle-svg"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Candles diários históricos e médias móveis"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft")
            setHover(Math.max(0, (hover ?? data.length) - 1));
          if (e.key === "ArrowRight")
            setHover(Math.min(data.length - 1, (hover ?? 0) + 1));
        }}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          setHover(
            Math.max(
              0,
              Math.min(
                data.length - 1,
                Math.floor(
                  ((((e.clientX - r.left) / r.width) * W) / plot) * data.length,
                ),
              ),
            ),
          );
        }}
        onMouseLeave={() => setHover(null)}
      >
        {[0, 1, 2, 3, 4].map((i) => {
          const v = min + ((max - min) * i) / 4;
          return (
            <g key={i}>
              <line
                x1="0"
                x2={W - right}
                y1={y(v)}
                y2={y(v)}
                stroke="#263140"
                strokeDasharray="3 5"
              />
              <text x={W - right + 8} y={y(v) + 3} fill="#8B9BAC" fontSize="11">
                {v.toLocaleString("pt-BR", { maximumFractionDigits: 2 })}
              </text>
            </g>
          );
        })}
        {data.map((d, i) => {
          const color = d.close >= d.open ? "#16C784" : "#EA3943",
            width = Math.max(1, (plot / data.length) * 0.63);
          return (
            <g key={d.open_time}>
              <title>
                {d.open_time}: O {d.open} H {d.high} L {d.low} C {d.close}
              </title>
              <line
                x1={x(i)}
                x2={x(i)}
                y1={y(d.high)}
                y2={y(d.low)}
                stroke={color}
              />
              <rect
                x={x(i) - width / 2}
                y={y(Math.max(d.open, d.close))}
                width={width}
                height={Math.max(0.8, Math.abs(y(d.open) - y(d.close)))}
                fill={color}
              />
              {i % Math.ceil(data.length / 6) === 0 && (
                <text
                  x={x(i)}
                  y={H - 8}
                  fill="#8B9BAC"
                  fontSize="11"
                  textAnchor="middle"
                >
                  {new Date(d.open_time).toLocaleDateString("pt-BR", {
                    day: "2-digit",
                    month: "short",
                  })}
                </text>
              )}
            </g>
          );
        })}
        {ma && (
          <>
            {overlay("sma20", "#F0B90B")}
            {overlay("sma200", "#3B82F6")}
          </>
        )}
        {hover !== null && (
          <line
            x1={x(hover)}
            x2={x(hover)}
            y1={top}
            y2={H - bottom}
            stroke="#8B9BAC"
            strokeDasharray="3 3"
          />
        )}
      </svg>
      <div className="indicator-chart">
        <span>
          {indicator}
          {indicator === "RSI" ? " · 14 períodos" : ""}
        </span>
        <ResponsiveContainer width="100%" height={120}>
          <LineChart
            data={data.map((d) => ({
              ...d,
              date: new Date(d.open_time).toLocaleDateString("pt-BR", {
                timeZone: "UTC",
              }),
            }))}
          >
            <XAxis dataKey="date" hide />
            <YAxis tick={{ fill: "#8B9BAC", fontSize: 10 }} width={48} />
            <Tooltip
              contentStyle={{
                background: "#10161D",
                border: "1px solid #263140",
              }}
            />
            <Line
              dataKey={
                indicator === "RSI"
                  ? "rsi"
                  : indicator === "MACD"
                    ? "macd"
                    : indicator === "ATR"
                      ? "atr"
                      : "volume"
              }
              stroke="#3B82F6"
              dot={false}
            />
            {indicator === "MACD" && (
              <Line dataKey="macd_signal" stroke="#F0B90B" dot={false} />
            )}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}

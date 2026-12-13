import { useEffect, useState } from "react";

import { openAuthenticatedSocket } from "../api/client";

export interface ObservabilityTick {
  event: string;
  timestamp: string;
  snapshot: {
    system_time: string;
    running_executions: number;
    last_checkpoint: {
      execution_id: string | null;
      stage: string | null;
      processed: number | null;
      completed: boolean | null;
      created_at: string | null;
      age_seconds: number | null;
    };
    last_optimization: {
      execution_id: string | null;
      status: string | null;
      symbol: string | null;
      timeframe: string | null;
      strategy: string | null;
      total_combinations: number | null;
      processed_combinations: number;
      remaining_combinations: number;
      started_at: string | null;
      finished_at: string | null;
    };
    host: {
      cpu_percent: number;
      ram_percent: number;
    };
    recent_sessions: Array<Record<string, unknown>>;
  };
}

export function useObservabilitySocket(enabled: boolean) {
  const [data, setData] = useState<ObservabilityTick | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!enabled) {
      return;
    }

    let socket: WebSocket | undefined;
    let cancelled = false;
    void openAuthenticatedSocket("/ws/observability").then(connection => {
      if (cancelled) { connection.close(); return; }
      socket = connection;

      socket.onopen = () => setConnected(true);
      socket.onclose = () => setConnected(false);
      socket.onmessage = (event) => {
        try {
          setData(JSON.parse(event.data) as ObservabilityTick);
        } catch {
          // Ignora payloads malformados.
        }
      };

    }).catch(() => setConnected(false));
    return () => { cancelled = true; socket?.close(); };
  }, [enabled]);

  return { data, connected };
}

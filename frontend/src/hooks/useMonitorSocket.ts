import { useEffect, useState } from "react";

import { openAuthenticatedSocket } from "../api/client";

export interface MonitorTick {
  event: string;
  timestamp: string;
  tail: string[];
}

export function useMonitorSocket(enabled: boolean) {
  const [data, setData] = useState<MonitorTick | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!enabled) {
      return;
    }

    let socket: WebSocket | undefined;
    let cancelled = false;
    void openAuthenticatedSocket("/ws/monitor").then(connection => {
      if (cancelled) { connection.close(); return; }
      socket = connection;

      socket.onopen = () => setConnected(true);
      socket.onclose = () => setConnected(false);
      socket.onmessage = (event) => {
        try {
          setData(JSON.parse(event.data) as MonitorTick);
        } catch {
          // Ignora mensagens malformadas.
        }
      };

    }).catch(() => setConnected(false));
    return () => { cancelled = true; socket?.close(); };
  }, [enabled]);

  return { data, connected };
}

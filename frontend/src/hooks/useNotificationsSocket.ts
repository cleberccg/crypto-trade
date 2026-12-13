import { useEffect, useState } from "react";

import { openAuthenticatedSocket } from "../api/client";

export interface NotificationsTick {
  event: string;
  timestamp: string;
  snapshot: { items: Array<Record<string, unknown>> };
}

export function useNotificationsSocket(enabled: boolean) {
  const [data, setData] = useState<NotificationsTick | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!enabled) {
      return;
    }

    let socket: WebSocket | undefined;
    let cancelled = false;
    void openAuthenticatedSocket("/mock/ws/notifications").then(connection => {
      if (cancelled) { connection.close(); return; }
      socket = connection;
      socket.onopen = () => setConnected(true);
      socket.onclose = () => setConnected(false);
      socket.onmessage = (event) => {
        try {
          setData(JSON.parse(event.data) as NotificationsTick);
        } catch {
          // Ignora payloads malformados.
        }
      };

    }).catch(() => setConnected(false));
    return () => { cancelled = true; socket?.close(); };
  }, [enabled]);

  return { data, connected };
}

import { useEffect, useState } from "react";

import { openAuthenticatedSocket } from "../api/client";

export interface TimelineTick {
  event: string;
  timestamp: string;
  snapshot: { items: Array<Record<string, unknown>> };
}

export function useTimelineSocket(enabled: boolean) {
  const [data, setData] = useState<TimelineTick | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!enabled) {
      return;
    }

    let socket: WebSocket | undefined;
    let cancelled = false;
    void openAuthenticatedSocket("/mock/ws/timeline").then(connection => {
      if (cancelled) { connection.close(); return; }
      socket = connection;
      socket.onopen = () => setConnected(true);
      socket.onclose = () => setConnected(false);
      socket.onmessage = (event) => {
        try {
          setData(JSON.parse(event.data) as TimelineTick);
        } catch {
          // Ignora payloads malformados.
        }
      };

    }).catch(() => setConnected(false));
    return () => { cancelled = true; socket?.close(); };
  }, [enabled]);

  return { data, connected };
}

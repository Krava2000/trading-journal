import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";

export function useRealtimeSync() {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let stopped = false;

    function connect() {
      const token = localStorage.getItem("token");
      if (!token || stopped) return;

      const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const wsUrl = apiUrl.replace(/^http/, "ws");
      const ws = new WebSocket(`${wsUrl}/ws?token=${token}`);
      wsRef.current = ws;

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "update") {
            const resource = msg.resource ?? "all";
            if (resource === "all" || resource === "trades") {
              queryClient.invalidateQueries({ queryKey: ["trades"] });
            }
            if (resource === "all" || resource === "accounts") {
              queryClient.invalidateQueries({ queryKey: ["accounts"] });
            }
          }
        } catch {
          // ignore non-JSON (e.g. "pong")
        }
      };

      // Keepalive ping every 30s
      const pingInterval = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send("ping");
        }
      }, 30_000);

      ws.onclose = () => {
        clearInterval(pingInterval);
        if (!stopped) {
          reconnectTimer.current = setTimeout(connect, 3_000);
        }
      };

      ws.onerror = () => {
        ws.close();
      };

      return () => clearInterval(pingInterval);
    }

    connect();

    return () => {
      stopped = true;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      wsRef.current?.close();
    };
  }, [queryClient]);
}

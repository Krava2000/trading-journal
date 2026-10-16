import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";

export function useRealtimeSync() {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let stopped = false;

    function connect() {
      if (stopped) return;

      const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      // Strip /api suffix for WebSocket — ws endpoint lives at root
      const baseUrl = apiUrl.replace(/\/api\/?$/, "");
      const wsUrl = baseUrl.replace(/^http/, "ws");
      // No token in URL — browser sends httpOnly cookie automatically
      const ws = new WebSocket(`${wsUrl}/ws`);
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
            // Analytics depends on initial_balance (for drawdown/equity) and
            // on the trades list — invalidate on any "all" push so the charts
            // recompute instead of serving stale cached data.
            if (resource === "all" || resource === "analytics") {
              queryClient.invalidateQueries({ queryKey: ["analytics"] });
            }
            // Партнёрская программа: новая комиссия / refund / выплата.
            // Также инвалидируем admin payouts, если админ просматривает.
            if (resource === "all" || resource === "partner") {
              queryClient.invalidateQueries({ queryKey: ["partner"] });
              queryClient.invalidateQueries({ queryKey: ["admin", "payouts"] });
            }
            // Юзер создал тикет / написал в тикет — админам обновляем бейдж
            // непрочитанных, списки и открытую переписку.
            if (resource === "tickets") {
              queryClient.invalidateQueries({ queryKey: ["admin", "tickets"] });
            }
            // Сменилось `is_partner` (админ выдал партнёрку) — фронт перечитает
            // /auth/me и покажет/скроет вкладку "Кабинет партнёра".
            if (resource === "auth") {
              queryClient.invalidateQueries({ queryKey: ["auth"] });
              // useAuthStore не использует TanStack Query — триггерим re-fetch вручную
              import("@/store/auth").then(({ useAuthStore }) => {
                useAuthStore.getState().fetchMe();
              });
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

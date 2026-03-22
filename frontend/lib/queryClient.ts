import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 2,      // данные свежие 2 минуты — не перезапрашивает
      gcTime: 1000 * 60 * 10,        // держит в кеше 10 минут
      retry: 1,                       // одна повторная попытка при ошибке
      refetchOnWindowFocus: false,    // не перезапрашивает при переключении вкладок
    },
  },
});

"use client";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "@/lib/queryClient";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { AppToaster } from "@/components/ui/toaster";

export default function QueryProvider({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      <ConfirmProvider>{children}</ConfirmProvider>
      <AppToaster />
    </QueryClientProvider>
  );
}

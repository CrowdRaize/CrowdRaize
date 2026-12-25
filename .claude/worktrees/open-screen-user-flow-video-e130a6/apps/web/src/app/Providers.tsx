import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Outlet } from "react-router";
import { ApiError } from "@/lib/api";
import { useAuthStore } from "@/stores/auth";

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        // Do not retry client errors (4xx); retry network and server failures once.
        retry: (count, error) => import.meta.env.MODE !== "test" && count < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
    },
  });
}

export function Providers() {
  const [client] = useState(makeQueryClient);
  const signedIn = useAuthStore((s) => !!s.me);
  // Drop every cached response when the session ends, so the next user never sees the previous user's data.
  useEffect(() => {
    if (!signedIn) client.clear();
  }, [signedIn, client]);
  return (
    <QueryClientProvider client={client}>
      <Outlet />
    </QueryClientProvider>
  );
}

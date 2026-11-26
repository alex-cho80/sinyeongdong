import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

/** Fresh query client per render (no retries, nothing shared between tests). */
export function renderWithClient(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const spy = { invalidate: [] as unknown[][] };
  const orig = client.invalidateQueries.bind(client);
  client.invalidateQueries = ((filters?: { queryKey?: unknown[] }) => {
    if (filters?.queryKey) spy.invalidate.push([...filters.queryKey]);
    return orig(filters as never);
  }) as typeof client.invalidateQueries;
  const utils = render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  return { ...utils, client, spy };
}

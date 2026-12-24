import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import type { ReactNode } from "react";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import type { DatasetFieldProfile, ResearchCatalog } from "../../../shared/api";
import { useEveryDatasetField } from "../model/dataset-queries";

const API = "http://localhost:8000";
const field = (index: number) =>
  ({ field_id: `macro.s${index}`, label: `계열 ${index}` }) as DatasetFieldProfile;
const TOTAL = 130;
const PAGE = 100;

const page = (number: number, snapshot = "snap-1"): ResearchCatalog =>
  ({
    facets: { dataset_ids: [], frequencies: [], units: [] },
    fields: Array.from(
      { length: Math.min(PAGE, TOTAL - (number - 1) * PAGE) },
      (_, i) => field((number - 1) * PAGE + i),
    ),
    page: number,
    page_count: 2,
    page_size: PAGE,
    snapshot: { snapshot_id: snapshot } as ResearchCatalog["snapshot"],
    total: TOTAL,
  }) as ResearchCatalog;

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  cleanup();
});
afterAll(() => server.close());

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider
    client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
  >
    {children}
  </QueryClientProvider>
);

describe("편집기 필드 카탈로그", () => {
  // N-111: 매크로 계열을 연 실데이터는 필드가 한 쪽 최대 크기(100)를 넘는다
  it("한 쪽보다 필드가 많으면 나머지 쪽도 받아 한 목록으로 잇는다", async () => {
    server.use(
      http.get(`${API}/api/v1/equity/catalog`, ({ request }) =>
        HttpResponse.json(
          page(Number(new URL(request.url).searchParams.get("page") ?? "1")),
        ),
      ),
    );
    const { result } = renderHook(() => useEveryDatasetField(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.fields.map((item) => item.field_id)).toEqual(
      Array.from({ length: TOTAL }, (_, i) => `macro.s${i}`),
    );
  });

  it("쪽 사이에 데이터 판이 바뀌면 섞지 않고 실패한다", async () => {
    server.use(
      http.get(`${API}/api/v1/equity/catalog`, ({ request }) => {
        const number = Number(new URL(request.url).searchParams.get("page") ?? "1");
        return HttpResponse.json(page(number, number === 1 ? "snap-1" : "snap-2"));
      }),
    );
    const { result } = renderHook(() => useEveryDatasetField(), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
  });
});

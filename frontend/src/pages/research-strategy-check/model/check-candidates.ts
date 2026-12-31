import type { HoldingsOverview } from "../../../shared/api";

export type CheckCandidate = {
  securityId: string;
  name: string;
  /** 각 버전의 실행이 이 종목을 들고 있던 달력 일수(보유 구간 길이의 합). */
  baseDays: number;
  targetDays: number;
};

const DAY_MS = 86_400_000;

const heldDays = (overview: HoldingsOverview | undefined, securityId: string): number =>
  (overview?.securities.find((item) => item.security.security_id === securityId)?.holding_periods ?? [])
    .map((period) => (Date.parse(period.end) - Date.parse(period.start)) / DAY_MS + 1)
    .reduce((total, days) => total + days, 0);

/**
 * 확인할 종목 후보: 두 실행 중 하나라도 보유했던 종목을 보유 일수 차이가 큰 순으로 놓는다(같으면 오래 보유한
 * 순). 보유 구간은 실행 결과가 실어 온 값이고 여기서는 길이를 더해 정렬만 한다.
 */
export const checkCandidates = (
  base: HoldingsOverview | undefined,
  target: HoldingsOverview | undefined,
): CheckCandidate[] => {
  const labels = new Map<string, string>();
  for (const overview of [base, target])
    for (const item of overview?.securities ?? [])
      labels.set(
        item.security.security_id,
        item.security.name ?? item.security.ticker ?? item.security.security_id,
      );
  return [...labels]
    .map(([securityId, name]) => ({
      securityId,
      name,
      baseDays: heldDays(base, securityId),
      targetDays: heldDays(target, securityId),
    }))
    .sort(
      (left, right) =>
        Math.abs(right.targetDays - right.baseDays) - Math.abs(left.targetDays - left.baseDays) ||
        Math.max(right.baseDays, right.targetDays) - Math.max(left.baseDays, left.targetDays) ||
        left.securityId.localeCompare(right.securityId),
    );
};

/** 실행 설정 요약이 먼저 보이는 칸. 편집기 요약 띠와 결과 머리말이 같은 목록을 읽는다(US-DM-04·05). */
export const RUN_ENVIRONMENT_BRIEF_FIELDS: ReadonlySet<string> = new Set([
  "start",
  "end",
  "universe_id",
  "fee_bps",
  "slippage_bps",
]);

/** 실험 종류 이름의 owner. 실험 목록과 전략 세션의 실험 줄이 같은 이름을 쓴다. */
import type { Experiment } from "../../../shared/api";
import { t, tCode } from "../../../shared/config";

/**
 * 실험이 무엇을 하는 실험인지의 이름. 결과 화면의 「튼튼한지 확인」으로 만든 실험은 backend 가 출발 실행
 * (`source_run_id`)을 실어 주므로 설계 종류보다 먼저 가리고 결과 화면과 같은 문구로 부른다. 그 밖에는 backend
 * `ExperimentKind` 의 이름이고, 종류를 싣지 않은 기록은 「실험」이다.
 */
export const experimentKindLabel = (
  record: Pick<Experiment["record"], "design" | "source_run_id">,
): string => {
  if (record.source_run_id != null) return t("backtest.robustness.title");
  const kind = record.design.kind;
  return kind === undefined
    ? t("experiments.experiment")
    : tCode(`experiments.kind.${kind}`, kind);
};

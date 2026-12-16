import { browserStorage } from "../../../shared/lib/browser-storage";
import {
  isExecutionCore,
  type BacktestRunSettingsFields,
} from "./run-settings";

/** 전략별로 고친 실행 옵션의 브라우저 보관 위치(US-DM-05). 다른 전략의 값으로 대신 채우지 않는다. */
const RUN_OPTIONS_STORAGE_PREFIX = "quant-workbench.run-options.v1";

type StoredRunOptions = Partial<BacktestRunSettingsFields>;

const TEXT_FIELDS = [
  "initialCashKrw",
  "benchmarkSecurityId",
  "annualizationDays",
  "oosStart",
] as const satisfies readonly (keyof BacktestRunSettingsFields)[];

const itemKey = (key: string): string =>
  `${RUN_OPTIONS_STORAGE_PREFIX}:${key}`;

export const readStoredRunOptions = (key: string): StoredRunOptions => {
  try {
    const text = browserStorage()?.getItem(itemKey(key));
    if (text === null || text === undefined) return {};
    const parsed: unknown = JSON.parse(text);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
      return {};
    const record = parsed as Record<string, unknown>;
    const stored: StoredRunOptions = {};
    if (typeof record.core === "string" && isExecutionCore(record.core))
      stored.core = record.core;
    for (const name of TEXT_FIELDS) {
      const value = record[name];
      if (typeof value === "string") stored[name] = value;
    }
    return stored;
  } catch {
    return {};
  }
};

export const writeStoredRunOptions = (
  key: string,
  edited: StoredRunOptions,
  defaults: BacktestRunSettingsFields,
): void => {
  try {
    const changed = Object.fromEntries(
      Object.entries(edited).filter(
        ([name, value]) =>
          value !== defaults[name as keyof BacktestRunSettingsFields],
      ),
    );
    if (Object.keys(changed).length === 0)
      browserStorage()?.removeItem(itemKey(key));
    else browserStorage()?.setItem(itemKey(key), JSON.stringify(changed));
  } catch {
    return;
  }
};

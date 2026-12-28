-- S28 macro_series — 매크로 계열의 값과 공개일(N-101). 공개일 규칙 ①~④ 와 '쓸 수 있는 판본'의 뜻은 `rules_s28` 머리말.
-- 계열 선언 `_macro_series` 와 환산 `_utc` · `_kst_day` · `_pct` · `_diff` 는 `rules_s28.declare` 가 올린다.
WITH log AS (
    SELECT source, series AS log_series, req_from, req_to, status, is_backfill, coalesce(n_rows, 0) AS n_rows,
           _utc(fetched_at_utc) AS seen_at,
           _kst_day(fetched_at_utc) AS day
    FROM stg_macro_ingest
),
fut AS (            -- 스프레드 종목(이름에 'SP')은 'F YYYYMM' 이 없어 빠진다
    SELECT date, fetched_at_utc, is_backfill, settle, spot, open_interest,
           regexp_extract(contract_name, '\sF\s+([0-9]{6})', 1) AS ym
    FROM stg_macro_fut_daily WHERE product = '코스피200 선물' AND session = 'day'
),
fut_day AS (        -- 근월에 정산가 · 현물가가 없으면 그날 베이시스는 없다(차근월로 대신하지 않는다)
    SELECT date, fetched_at_utc, bool_or(is_backfill) AS is_backfill,
           first(_pct(settle / spot - 1) ORDER BY ym) AS basis,
           CAST(sum(open_interest) AS DOUBLE) AS oi
    FROM fut WHERE ym <> '' GROUP BY 1, 2
),
opt_day AS (
    SELECT date, fetched_at_utc, bool_or(is_backfill) AS is_backfill,
           sum(volume) FILTER (WHERE option_type = 'PUT')
               / nullif(sum(volume) FILTER (WHERE option_type = 'CALL'), 0) AS pcr_volume,
           sum(open_interest) FILTER (WHERE option_type = 'PUT')
               / nullif(sum(open_interest) FILTER (WHERE option_type = 'CALL'), 0) AS pcr_oi
    FROM stg_macro_opt_daily WHERE product = '코스피200 옵션' AND session = 'day' GROUP BY 1, 2
),
raw AS (
    SELECT d.series_id, strftime(i.date, '%Y%m%d') AS period, i.date, CAST(i.close AS DOUBLE) AS value,
           CAST(NULL AS VARCHAR) AS unit_name, i.fetched_at_utc, i.is_backfill
    FROM stg_macro_drv_index_daily i JOIN _macro_series d ON d.kind = 'index' AND d.item = i.index_name
    UNION ALL
    SELECT 'k200_basis_pct', strftime(date, '%Y%m%d'), date, basis, NULL, fetched_at_utc, is_backfill FROM fut_day
    UNION ALL
    SELECT 'k200_fut_oi', strftime(date, '%Y%m%d'), date, oi, NULL, fetched_at_utc, is_backfill FROM fut_day
    UNION ALL
    SELECT 'k200_pcr_volume', strftime(date, '%Y%m%d'), date, pcr_volume, NULL, fetched_at_utc, is_backfill FROM opt_day
    UNION ALL
    SELECT 'k200_pcr_oi', strftime(date, '%Y%m%d'), date, pcr_oi, NULL, fetched_at_utc, is_backfill FROM opt_day
    UNION ALL
    SELECT d.series_id, e.period, e.period_end, CAST(e.value AS DOUBLE), e.unit_name, e.fetched_at_utc, e.is_backfill
    FROM stg_macro_ecos e JOIN _macro_series d ON d.source = 'ecos' AND d.kind = 'series' AND d.log_series = e.series
    UNION ALL
    SELECT d.series_id, strftime(k.date, '%Y%m%d'), k.date, CAST(k.close AS DOUBLE), NULL, k.fetched_at_utc, k.is_backfill
    FROM stg_macro_kis_ovs k JOIN _macro_series d ON d.source = 'kis_ovs' AND d.kind = 'series' AND d.log_series = k.series
),
ver AS (
    SELECT r.*, d.kind, d.source, d.log_series, d.freq, d.lag_sessions, coalesce(d.unit, r.unit_name) AS unit,
           _utc(r.fetched_at_utc) AS seen_at,
           CAST(r.date AS TIMESTAMP) + to_minutes(d.close_min) AS close_at,
           -- 장중에 받아 뒤에 확인된 값은 시장이 닫힌 날부터 마감 값이다(닫히는 시각이 없는 계열은 NULL 이라 받은 날)
           greatest(_kst_day(r.fetched_at_utc), _day(close_at)) AS got_day,
           r.date + d.offset_days AS rule_day,
           lead(_utc(r.fetched_at_utc))
               OVER (PARTITION BY r.series_id, r.period ORDER BY r.fetched_at_utc) AS next_at
    FROM raw r JOIN _macro_series d USING (series_id)
    QUALIFY r.value IS NOT NULL         -- 빈 값도 앞 값을 닫는 다음 판본이라 next_at 을 센 뒤에 뺀다
),
checked AS (        -- 받은 뒤 다음 판본 전에 ok 기록이 있는 판본과 그 마지막 기록의 시각
    SELECT v.series_id, v.period, v.seen_at, max(l.seen_at) AS ok_at
    FROM ver v JOIN (SELECT * FROM log WHERE status = 'ok' AND n_rows > 0) l
      ON l.source = v.source AND l.log_series = v.log_series AND v.period BETWEEN l.req_from AND l.req_to
         AND l.seen_at >= v.seen_at AND (v.next_at IS NULL OR l.seen_at < v.next_at)
    GROUP BY ALL
),
whole AS (          -- 쓸 수 있는 판본 — 해외는 그 기록이 시장이 닫힌 뒤여야 한다
    SELECT v.* FROM ver v JOIN checked c USING (series_id, period, seen_at)
    WHERE v.close_at IS NULL OR c.ok_at >= v.close_at
),
changed AS (        -- 다른 칸 · 다른 종목만 바뀐 판본은 새 값이 아니다
    SELECT * FROM whole
    QUALIFY value IS DISTINCT FROM lag(value) OVER (PARTITION BY series_id, period ORDER BY seen_at)
),
nth AS (
    SELECT *, row_number() OVER (PARTITION BY series_id, period ORDER BY seen_at) > 1 AS is_revision FROM changed
),
kept AS (           -- 틀린 값으로 선언한 판본을 뺀다. 순번을 매긴 뒤라 원천이 고친 값은 '고쳐진 값'(받은 날)으로 남는다
    SELECT n.* FROM nth n ANTI JOIN _macro_wrong w
      ON w.series_id = n.series_id AND w.date = n.date AND w.mark = _mark(n.series_id, n.date, n.value)
),
late AS (           -- 규칙의 날부터 받기 직전까지, 원천이 답했는데 이 값이 없던 적이 있다(규칙의 날 당일 아침도 센다)
    SELECT DISTINCT n.series_id, n.period, n.seen_at
    FROM kept n JOIN log l
      ON l.source = n.source AND l.log_series = n.log_series AND n.period BETWEEN l.req_from AND l.req_to
         AND l.day >= n.rule_day AND l.seen_at < n.seen_at
         AND (n.close_at IS NULL OR l.seen_at >= n.close_at)
         AND NOT (n.is_backfill AND l.is_backfill)
    WHERE n.got_day >= n.rule_day AND l.status IN ('ok', 'pending', 'empty', 'no_data', 'stale', 'shrunk')
),
judged AS (         -- 랙 0 계열이 고쳐진 값 · 늦은 첫 값을 그날 15:30(한국, 정규장 마감) 뒤에 알았으면 그날 장에서 못 쓴다
    SELECT n.*, n.got_day <= n.rule_day OR n.is_revision OR late.seen_at IS NOT NULL AS by_seen,
           n.lag_sessions = 0 AND (n.is_revision OR late.seen_at IS NOT NULL)
               AND n.seen_at >= CAST(n.got_day AS TIMESTAMP) + INTERVAL 390 MINUTE AS after_close
    FROM kept n LEFT JOIN late USING (series_id, period, seen_at)
),
dated AS (          -- 기간이 끝나기 전에 나온 값(그달 하순의 소비자심리)은 기간 끝에 공개된 것으로 본다
    SELECT *, greatest(CASE WHEN after_close THEN got_day + 1 WHEN by_seen THEN got_day ELSE rule_day END, date)
                  AS available_date
    FROM judged
),
direct AS (
    SELECT series_id, date, available_date, value, unit, source, freq,
           CASE WHEN freq = 'D' THEN 'final' WHEN is_backfill THEN 'revised_history' ELSE 'first_seen' END AS value_basis,
           fetched_at_utc, is_backfill, CASE WHEN by_seen THEN 'measured' ELSE 'convention' END AS available_basis
    FROM dated WHERE available_date <= (SELECT max(day) FROM log)
    QUALIFY row_number() OVER (PARTITION BY series_id, date, available_date ORDER BY seen_at DESC) = 1
),
leg_day AS (        -- 금리 차는 두 계열 중 하나라도 새 값이 공개된 날마다 다시 선다
    SELECT DISTINCT d.series_id, d.unit, d.leg_a, d.leg_b, x.date, x.available_date
    FROM _macro_series d JOIN direct x ON x.series_id IN (d.leg_a, d.leg_b) WHERE d.kind = 'spread'
),
spread AS (
    SELECT s.series_id, s.date, s.available_date, _diff(a.value, b.value) AS value, s.unit, a.source, a.freq,
           a.value_basis, greatest(a.fetched_at_utc, b.fetched_at_utc) AS fetched_at_utc,
           a.is_backfill OR b.is_backfill AS is_backfill, 'derived' AS available_basis
    FROM leg_day s
    ASOF JOIN direct a ON a.series_id = s.leg_a AND a.date = s.date AND s.available_date >= a.available_date
    ASOF JOIN direct b ON b.series_id = s.leg_b AND b.date = s.date AND s.available_date >= b.available_date
)
SELECT *, CAST(NULL AS VARCHAR) AS reject_reason FROM direct
UNION ALL
SELECT *, NULL FROM spread
UNION ALL           -- 쓸 수 있는 판본이 하나도 없는 날짜. 'intraday' 는 닫히기 전에 받은 값뿐이라 마감 뒤 수집을 기다리는 행이고,
                    -- 'after_close' 는 장이 끝난 뒤 처음 안 값이라 다음 날 판에 들어올 행이다
SELECT v.series_id, v.date, NULL, NULL, NULL, v.source, v.freq, NULL, max(v.fetched_at_utc), NULL, NULL,
       CASE WHEN EXISTS (SELECT 1 FROM dated k WHERE k.series_id = v.series_id AND k.date = v.date AND k.after_close)
            THEN 'after_close'
            WHEN EXISTS (SELECT 1 FROM kept k WHERE k.series_id = v.series_id AND k.date = v.date)
            THEN 'not_published'
            WHEN EXISTS (SELECT 1 FROM whole w WHERE w.series_id = v.series_id AND w.date = v.date)
            THEN 'wrong_at_source'
            WHEN greatest(max(v.seen_at), max(v.next_at)) < any_value(v.close_at)
                 AND EXISTS (SELECT 1 FROM checked c WHERE c.series_id = v.series_id AND c.period = any_value(v.period))
            THEN 'intraday' ELSE 'not_whole' END
FROM ver v ANTI JOIN direct x ON x.series_id = v.series_id AND x.date = v.date
WHERE v.kind IN ('index', 'series')
GROUP BY v.series_id, v.date, v.source, v.freq

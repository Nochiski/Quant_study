"""매크로 원장 수집 — ECOS · KRX 파생 · KIS 해외 시세를 `data/raw/macro.db` 에 받은 그대로 쌓는다(결정 N-78).

계획 `docs/plans/2026-11-20-macro-stage1.md`. 기존 원장 파일(krx · kiwoom · kis · dart · wisereport)과 원장 락은 쓰지 않는다 —
`krx.db` 는 거래일 목록을 읽기만 한다. 판정(확정 값 · 세션 · 공표 지연)은 stage 몫이고 여기서는 하지 않는다.
"""

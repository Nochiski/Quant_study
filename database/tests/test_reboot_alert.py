"""daily.reboot_alert - 서버가 다시 켜졌을 때 끊긴 작업 · 못 돈 작업을 가린다.

임시 QL_HOME 에 실행 기록(`data/raw/daily_run.db`) · `logs/notify.log` · 휴장 달력 · `local/` 설정을 만들고,
`journalctl --list-boots` · `crontab -l` 출력은 글자로 준다. 시각 · 기록은 모두 지어낸 값이다(12-28 과 같은 모양).
크론 줄은 README 「crontab 복구용 원문」과 같은 꼴이고, 저장소 밖 프로그램은 지어낸 `sample-app` 이다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

import pytest

from daily import reboot_alert as ra

UTC = dt.UTC

CRONTAB = """\
# 지어낸 crontab - 서버 시간대 UTC
MAILTO=""
0 21 * * * /bin/bash ~/quant-ledger/scripts/daily_ledger.sh >> ~/quant-ledger/logs/cron_daily_ledger.log 2>&1
10 23 * * * /bin/bash ~/quant-ledger/scripts/daily_build.sh >> ~/quant-ledger/logs/cron_daily_build.log 2>&1
5 9 * * 1-5 QL_KW_EVENING_HHMM=2105 /bin/bash ~/quant-ledger/scripts/daily_evening.sh >> ~/quant-ledger/logs/cron_daily_evening.log 2>&1
50 12 * * 1-5 cd ~/quant-ledger && /bin/bash scripts/watchdog.sh evening_ledger >> logs/watchdog.log 2>&1
30 1 * * * cd ~/quant-ledger && /bin/bash scripts/watchdog.sh morning_build >> logs/watchdog.log 2>&1
30 3,5 * * 1-5 cd ~/quant-ledger && /bin/bash scripts/dart_intraday.sh >> logs/cron_dart_intraday.log 2>&1
15 7,8 * * 1-5 cd ~/quant-ledger && /bin/bash scripts/dart_intraday.sh >> logs/cron_dart_intraday.log 2>&1
41 6 * * 1-5 cd ~/quant-ledger && /bin/bash scripts/postclose_chain.sh close >> logs/cron_postclose_chain.log 2>&1
30 18 * * 5 cd ~/quant-ledger && /bin/bash scripts/backup_raw.sh >> logs/backup_raw.log 2>&1
30 19 * * 6 cd ~/quant-ledger && /bin/bash scripts/gc.sh --apply >> logs/gc.log 2>&1
0 18 * * 5 cd ~/quant-ledger && /bin/bash scripts/wics_weekly.sh >> logs/cron_wics_weekly.log 2>&1
0 1 * * 6 cd ~/quant-ledger && /bin/bash scripts/wics_weekly.sh --retry >> logs/cron_wics_weekly.log 2>&1
@reboot sleep 120; cd ~/quant-ledger && /bin/bash scripts/reboot_alert.sh >> logs/reboot_alert.log 2>&1
*/5 * * * * $HOME/frequent-app/tick.sh >> $HOME/logs/tick.log 2>&1
55 23 * * 0-4 $HOME/sample-app/run.sh open >> $HOME/logs/sample-app/open.log 2>&1
40 6 * * 1-5 $HOME/sample-app/run.sh close >> $HOME/logs/sample-app/close.log 2>&1
"""
LOCAL_CONF = """\
# 크론 줄에 앞 글자가 있으면 그 이름으로 부른다 | 빠지는 것
sample-app | 예시 앱 주문 | 그날 예시 주문이 나가지 않는다
"""


def boots(prev_first: str, prev_last: str, now_first: str) -> str:
    """`TZ=UTC journalctl --list-boots --no-pager` 모양(systemd 252 표). 앞 부팅 한 줄을 더 둔다."""
    return ("IDX BOOT ID                          FIRST ENTRY                 LAST ENTRY\n"
            " -2 0123456789abcdef0123456789abcdef Mon 2026-12-14 00:00:00 UTC Mon 2026-12-21 01:00:00 UTC\n"
            f" -1 1123456789abcdef0123456789abcdef Mon {prev_first} UTC Mon {prev_last} UTC\n"
            f"  0 2123456789abcdef0123456789abcdef Mon {now_first} UTC Mon {now_first} UTC\n")


def boot_list(*rows: tuple[int, str, str]) -> str:
    """부팅 여러 개 - (번호, 첫 기록, 마지막 기록)."""
    return ("IDX BOOT ID                          FIRST ENTRY                 LAST ENTRY\n"
            + "".join(f"{i:3d} {i + 5:x}123456789abcdef0123456789abcdef Mon {a} UTC Mon {b} UTC\n" for i, a, b in rows))


def utc(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC)


class Home:
    def __init__(self, root: Path) -> None:
        self.root = root
        for sub in ("data/raw", "data/calendar", "logs", "local"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        self.run_db = root / "data/raw/daily_run.db"
        con = sqlite3.connect(self.run_db)
        con.execute("""CREATE TABLE run (run_id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL,
                       source TEXT NOT NULL, started TEXT NOT NULL, ended TEXT, n_calls INTEGER,
                       n_rows INTEGER, status TEXT NOT NULL, detail TEXT)""")
        con.commit()
        con.close()
        (root / "logs/notify.log").write_text("", encoding="utf-8")
        (root / "local/reboot_alert.conf").write_text(LOCAL_CONF, encoding="utf-8")
        self.holidays([])

    def holidays(self, days: list[str]) -> None:
        (self.root / "data/calendar/kis_holidays_2026.json").write_text(
            json.dumps({"year": 2026, "holidays": days}), encoding="utf-8")

    def run(self, date: str, source: str, started: str, ended: str | None, status: str) -> None:
        con = sqlite3.connect(self.run_db)
        con.execute("INSERT INTO run(date, source, started, ended, status) VALUES (?,?,?,?,?)",
                    (date, source, started, ended, status))
        con.commit()
        con.close()

    def note(self, ts: str, level: str, title: str) -> None:
        with (self.root / "logs/notify.log").open("a", encoding="utf-8") as f:
            f.write(f"{ts} {level} {title} | 본문\n")

    def judge(self, boots_text: str | None, booted: str, crontab: str | None = CRONTAB) -> ra.Verdict:
        return ra.judge(home=self.root, boots_text=boots_text, crontab_text=crontab, booted=utc(booted))


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return Home(tmp_path / "ql")


def _normal_day_1228(h: Home) -> None:
    """12-28(월) 18:12 KST 전까지 정상으로 끝난 것들 - 아침 원장 · 아침 빌드 · 낮 공시 · 장 마감 수집."""
    h.run("20261224", "ledger_chain", "2026-12-27T21:00:05Z", "2026-12-27T22:30:00Z", "ok")
    h.note("2026-12-27T22:30:01Z", "info", "daily_ledger 완료")
    h.note("2026-12-27T23:10:02Z", "info", "daily_build 원장 락 대기")       # 시작 표시 - 끝이 아니다
    h.note("2026-12-28T00:41:00Z", "info", "daily_build 완료")
    h.run("20261228", "dart_intraday", "2026-12-28T08:15:03Z", "2026-12-28T08:21:00Z", "ok")
    h.run("20261228", "kiwoom_postclose", "2026-12-28T06:41:05Z", "2026-12-28T07:00:00Z", "ok")
    h.run("20261228", "postclose_stage", "2026-12-28T07:00:10Z", "2026-12-28T07:20:00Z", "ok")
    h.note("2026-12-28T07:20:05Z", "info", "장 마감 수집·stage 준비 16:20")


# ① 저녁 작업 도중 꺼짐(12-28 모양)
def test_evening_chain_cut_by_power_loss_is_reported_as_cut(home: Home) -> None:
    _normal_day_1228(home)
    home.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", None, "running")
    home.run("20261228", "dart", "2026-12-28T09:05:10Z", None, "running")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:12:30", "2026-12-28 09:20:05"),
                   "2026-12-28T09:20:05")
    assert v.alert
    assert "12-28(월) 18:12" in v.title and "18:20" in v.title
    assert "끊긴 작업" in v.body
    assert "저녁 공시와 엑셀" in v.body and "18:05" in v.body
    assert "도는 중이었다" in v.body                         # 실행 기록이 있어 '끊겼을 수 있음'이 아니다
    assert "못 끝낸 것: 공시 받기 · 저녁 엑셀 · 키움 수급과 공매도" in v.body
    for done in ("아침 원장 수집", "아침 빌드", "장 마감 수집", "낮 공시"):
        assert done not in v.body
    assert "못 돈 작업" not in v.body
    assert "다시 돌" not in v.body                            # 다시 돌리는 명령은 적지 않는다


def test_evening_steps_already_done_are_not_reported_as_lost(home: Home) -> None:
    """19:30 에 꺼지면 공시와 저녁 엑셀은 이미 끝났다 - 남은 키움만 적는다(엑셀을 두 번 보내지 않게)."""
    _normal_day_1228(home)
    home.run("20261228", "dart", "2026-12-28T03:00:00Z", "2026-12-28T03:20:00Z", "ok")   # 낮 - 저녁 시작 전
    home.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", None, "running")
    home.run("20261228", "dart", "2026-12-28T09:05:10Z", "2026-12-28T09:40:00Z", "ok")
    home.run("20261228", "postclose_excel", "2026-12-28T09:50:00Z", "2026-12-28T09:55:00Z", "ok")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 10:30:00", "2026-12-28 10:33:00"),
                   "2026-12-28T10:33:00")
    assert v.alert
    assert "끝낸 것: 공시 받기 · 저녁 엑셀." in v.body
    assert "못 끝낸 것: 키움 수급과 공매도 - 빠질 수 있다" in v.body


def test_evening_cut_before_any_step_lists_all_three(home: Home) -> None:
    """낮에 같은 날짜로 끝난 dart 런은 저녁 단계로 세지 않는다(체인 시작 뒤만 본다)."""
    _normal_day_1228(home)
    home.run("20261228", "dart", "2026-12-28T03:00:00Z", "2026-12-28T03:20:00Z", "ok")
    home.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", None, "running")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:12:30", "2026-12-28 09:20:05"),
                   "2026-12-28T09:20:05")
    assert "못 끝낸 것: 공시 받기 · 저녁 엑셀 · 키움 수급과 공매도" in v.body
    assert "끝낸 것: 공시" not in v.body.replace("못 끝낸 것", "")


UNNAMED_CRON = """\
0 21 * * * /bin/bash ~/quant-ledger/scripts/daily_ledger.sh >> ~/quant-ledger/logs/cron_daily_ledger.log 2>&1
10 23 * * * /bin/bash ~/quant-ledger/scripts/daily_build.sh >> ~/quant-ledger/logs/cron_daily_build.log 2>&1
0 0 * * * $HOME/other-app/job.sh >> $HOME/logs/other.log 2>&1
"""


def test_unnamed_cron_lines_alone_do_not_alert(home: Home) -> None:
    """이름을 정하지 않은 줄(다른 프로그램)은 혼자서 알림을 만들지 않고 info 줄에 수만 남긴다."""
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    home.note("2026-12-28T23:50:00Z", "info", "daily_build 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 23:58:00", "2026-12-29 00:05:00"),
                   "2026-12-29T00:05:00", crontab=UNNAMED_CRON)
    assert not v.alert, v.body
    assert "이름을 정하지 않은 작업 1개" in v.body
    assert "other-app" not in v.body
    assert len(v.unnamed) == 1 and "other-app" in v.unnamed[0]


def test_unnamed_cron_lines_are_counted_at_the_end_of_a_real_alert(home: Home) -> None:
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 23:58:00", "2026-12-29 00:05:00"),
                   "2026-12-29T00:05:00", crontab=UNNAMED_CRON)
    assert v.alert
    assert "아침 빌드" in v.body
    assert v.body.splitlines()[-1] == ("그 밖에 이름을 정하지 않은 작업 1개도 이때 걸렸다"
                                       "(목록은 logs/reboot_alert.log)")
    assert "other-app" not in v.body


def test_main_writes_unnamed_list_to_stderr_only(home: Home, capsys: pytest.CaptureFixture[str]) -> None:
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    (home.root / "b.txt").write_text(boots("2026-12-21 01:05:00", "2026-12-28 23:58:00", "2026-12-29 00:05:00"),
                                     encoding="utf-8")
    (home.root / "c.txt").write_text(UNNAMED_CRON, encoding="utf-8")
    rc = ra.main(["--home", str(home.root), "--boots", str(home.root / "b.txt"), "--crontab",
                  str(home.root / "c.txt"), "--booted", str(int(utc("2026-12-29T00:05:00").timestamp()))])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "other-app" in err and "other-app" not in out


# ② 아침 빌드 도중 꺼짐 - 실행 기록이 없어 notify.log 끝 표시로 본다
def test_morning_build_without_run_record_is_possibly_cut(home: Home) -> None:
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    home.note("2026-12-28T23:10:02Z", "info", "daily_build 원장 락 대기")
    v = home.judge(boots("2026-12-28 09:20:05", "2026-12-28 23:50:00", "2026-12-29 00:05:00"),
                   "2026-12-29T00:05:00")
    assert v.alert
    assert "아침 빌드" in v.body and "08:10" in v.body and "끊겼을 수 있음" in v.body
    assert "아침 원장 수집" not in v.body


# ③ 꺼진 사이에 시작 시각이 지나감
def test_start_times_passed_while_down_are_missed(home: Home) -> None:
    _normal_day_1228(home)
    home.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", None, "running")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:12:30", "2026-12-29 00:00:00"),
                   "2026-12-29T00:00:00")
    assert v.alert
    missed = v.body.split("못 돈 작업", 1)[1]
    assert "아침 원장 수집" in missed and "12-29(화) 06:00" in missed
    assert "아침 빌드" in missed and "12-29(화) 08:10" in missed
    assert "예시 앱 주문" in missed and "12-29(화) 08:55" in missed     # 저장소 밖 - local/ 이름
    assert "watchdog" not in v.body and "저녁 원장 보고" not in v.body  # 워치독 줄은 알리지 않는다
    assert "frequent" not in v.body and "tick" not in v.body            # 5분마다 도는 줄도


# ④ 아무것도 안 걸림 → 보내지 않음
def test_nothing_affected_is_not_an_alert(home: Home) -> None:
    _normal_day_1228(home)
    home.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", "2026-12-28T13:30:00Z", "ok")
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 14:00:00", "2026-12-28 14:10:00"),
                   "2026-12-28T14:10:00")
    assert not v.alert
    assert "12-28(월) 23:00" in v.title or "23:00" in v.body


# ⑤ 예전 부팅 때 남은 running 줄은 알리지 않는다
def test_running_rows_from_an_older_boot_are_not_reported(home: Home) -> None:
    home.run("20261218", "evening_chain", "2026-12-18T09:05:02Z", None, "running")   # 부팅 -2 때 끊긴 것
    home.run("20261218", "dart", "2026-12-18T09:05:10Z", None, "running")
    home.note("2026-12-28T07:20:05Z", "info", "장 마감 수집·stage 준비 16:20")
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 14:00:00", "2026-12-28 14:10:00"),
                   "2026-12-28T14:10:00")
    assert not v.alert, v.body


def test_a_run_restarted_after_boot_is_not_reported(home: Home) -> None:
    """켜진 뒤 사람이 같은 일을 다시 돌렸으면(같은 source · 같은 날짜 줄이 켜진 뒤 시작) 끊긴 줄로 세지 않는다."""
    home.note("2026-12-27T22:30:01Z", "info", "daily_ledger 완료")
    home.note("2026-12-28T00:41:00Z", "info", "daily_build 완료")
    home.note("2026-12-28T07:20:05Z", "info", "장 마감 수집·stage 준비 16:20")
    home.run("20261228", "dart_intraday", "2026-12-28T08:15:03Z", None, "running")
    home.run("20261228", "dart_intraday", "2026-12-28T08:24:00Z", None, "running")   # 켜진 뒤 다시 돌림
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 08:18:00", "2026-12-28 08:20:00"),
                   "2026-12-28T08:20:00")
    assert not v.alert, v.body


# ⑦ 주말 · 휴장일 - 평일 전용 크론은 못 돈 작업으로 세지 않는다
def test_weekday_only_jobs_are_not_missed_over_a_weekend(home: Home) -> None:
    home.note("2026-12-25T13:30:05Z", "info", "daily_evening 완료")
    # 12-26(토) 12:00 KST 꺼짐 → 12-28(월) 05:00 KST 켜짐
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-26 03:00:00", "2026-12-27 20:00:00"),
                   "2026-12-27T20:00:00")
    assert v.alert
    missed = v.body.split("못 돈 작업", 1)[1]
    assert "아침 원장 수집" in missed and "12-27(일) 06:00" in missed
    assert "주간 정리" in missed                                     # 일 04:30
    for weekday_only in ("저녁 공시와 엑셀", "장 마감 수집", "낮 공시"):
        assert weekday_only not in v.body


def test_weekday_holiday_skips_trading_day_jobs(home: Home) -> None:
    home.holidays(["20261225"])
    home.note("2026-12-24T13:30:05Z", "info", "daily_evening 완료")
    home.note("2026-12-23T22:30:05Z", "info", "daily_ledger 완료")
    home.note("2026-12-24T00:40:05Z", "info", "daily_build 완료")
    home.note("2026-12-24T07:20:05Z", "info", "장 마감 수집·stage 준비 16:20")
    # 12-24(목) 22:00 KST 꺼짐 → 12-25(금, 휴장) 20:00 KST 켜짐
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-24 13:00:00", "2026-12-25 11:00:00"),
                   "2026-12-25T11:00:00")
    missed = v.body.split("못 돈 작업", 1)[1]
    assert "아침 원장 수집" in missed and "아침 빌드" in missed
    for trading_only in ("저녁 공시와 엑셀", "장 마감 수집", "낮 공시"):
        assert trading_only not in v.body


# ⑧ UTC 와 KST 날짜가 갈리는 시각 - 06:00 KST 는 전날 21:00 UTC
def test_kst_date_is_used_across_the_utc_day_boundary(home: Home) -> None:
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    # 12-29(화) 05:50 KST 꺼짐 → 06:30 KST 켜짐 = 12-28 20:50Z → 21:30Z
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 20:50:00", "2026-12-28 21:30:00"),
                   "2026-12-28T21:30:00")
    assert v.alert
    assert "12-29(화) 05:50" in v.title and "06:30" in v.title
    missed = v.body.split("못 돈 작업", 1)[1]
    assert "아침 원장 수집 - 12-29(화) 06:00" in missed


# ⑨ 기록 파일을 못 읽음 → 조용히 넘어가지 않고 '확인 못 함'
def test_unreadable_run_log_is_reported_not_skipped(home: Home) -> None:
    home.run_db.unlink()
    (home.root / "data/raw/daily_run.db").mkdir()            # 열 수 없는 자리
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 14:00:00", "2026-12-28 14:10:00"),
                   "2026-12-28T14:10:00")
    assert v.alert
    assert "확인 못 함" in v.body and "실행 기록" in v.body


def test_unreadable_boot_list_says_down_time_unknown(home: Home) -> None:
    v = home.judge(None, "2026-12-28T14:10:00")
    assert v.alert
    assert "꺼진 시각 모름" in v.title
    assert "12-28(월) 23:10" in v.title                      # 켜진 시각은 안다
    assert "확인 못 함" in v.body


def test_unreadable_crontab_and_notify_log_are_reported(home: Home) -> None:
    (home.root / "logs/notify.log").unlink()
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 14:00:00", "2026-12-28 14:10:00"),
                   "2026-12-28T14:10:00", crontab=None)
    assert v.alert
    unknown = v.body.split("확인 못 함", 1)[1]
    assert "크론" in unknown and "notify.log" in unknown


def test_journal_last_entry_older_than_notify_log_uses_the_later_one(home: Home) -> None:
    """journald 는 몇 분씩 모아 쓴다 - notify.log 의 마지막 줄이 더 늦으면 그때까지 살아 있었다."""
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    home.note("2026-12-28T14:03:00Z", "warn", "다른 경고")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 14:00:00", "2026-12-28 14:10:00"),
                   "2026-12-28T14:10:00")
    assert "12-28(월) 23:03" in v.title


def test_local_job_near_the_cut_is_possibly_cut(home: Home) -> None:
    """저장소 밖 프로그램은 끝 표시가 없다 - 꺼지기 30분 안에 시작했으면 '끊겼을 수 있음'."""
    home.note("2026-12-28T13:30:05Z", "info", "daily_evening 완료")
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 23:58:00", "2026-12-29 00:30:00"),
                   "2026-12-29T00:30:00")
    cut = v.body.split("끊긴 작업", 1)[1].split("못 돈 작업", 1)[0]
    assert "예시 앱 주문" in cut and "끊겼을 수 있음" in cut


def test_cron_fields_follow_vixie_rules() -> None:
    line = ra.CronLine.parse("15-55/10 0 * * 1-5 run.sh")
    assert line is not None
    fires = line.fires(utc("2026-12-28T00:00:00"), utc("2026-12-28T01:00:00"))
    assert [f.strftime("%H:%M") for f in fires] == ["00:15", "00:25", "00:35", "00:45", "00:55"]
    sunday = ra.CronLine.parse("0 0 * * 7 run.sh")
    assert sunday is not None and sunday.fires(utc("2026-12-26T23:00:00"), utc("2026-12-27T01:00:00"))
    with pytest.raises(ValueError):
        ra.CronLine.parse("0 0 * jan * run.sh")


# ── 검토 반영(PR #796 독립 검토) ────────────────────────────────────────────
def _evening_cut_1228(h: Home) -> None:
    _normal_day_1228(h)
    h.run("20261228", "evening_chain", "2026-12-28T09:05:02Z", None, "running")
    h.run("20261228", "dart", "2026-12-28T09:05:10Z", None, "running")


def test_two_cuts_in_a_row_still_report_the_first_cut(home: Home) -> None:
    """중-1 ① 18:12 끊김 → 18:13 켜짐 → 알리기 전 18:14 다시 끊김 → 18:16 켜짐: 앞 부팅이 알림 줄을 남기지 못했으면
    그 앞 꺼짐까지 본다."""
    _evening_cut_1228(home)
    v = home.judge(boot_list((-2, "2026-12-21 01:05:00", "2026-12-28 09:12:30"),
                             (-1, "2026-12-28 09:13:40", "2026-12-28 09:14:30"),
                             (0, "2026-12-28 09:16:00", "2026-12-28 09:16:00")), "2026-12-28T09:16:00")
    assert v.alert
    assert "저녁 공시와 엑셀" in v.body and "도는 중이었다" in v.body
    assert "12-28(월) 18:12" in v.title and "18:16" in v.title
    assert "18:13" in v.body and "18:14" in v.body                 # 사이에 켜졌다 다시 꺼진 것도 적는다


def test_a_boot_that_already_alerted_is_not_reported_again(home: Home) -> None:
    """중-1 ② 앞 부팅이 이미 알렸으면(알림 줄이 notify.log 에 있음) 그 앞 꺼짐은 다시 보지 않는다."""
    _evening_cut_1228(home)
    home.note("2026-12-28T09:15:40Z", "crit", "서버가 꺼졌다 켜짐 - 12-28(월) 18:12 쯤 꺼짐 · 12-28(월) 18:13 켜짐")
    v = home.judge(boot_list((-2, "2026-12-21 01:05:00", "2026-12-28 09:12:30"),
                             (-1, "2026-12-28 09:13:40", "2026-12-28 09:16:30"),
                             (0, "2026-12-28 09:18:00", "2026-12-28 09:18:00")), "2026-12-28T09:18:00")
    assert not v.alert, v.body


def test_first_reboot_after_deploy_does_not_reach_old_cuts(home: Home) -> None:
    """중-1 ③ 처음 배포한 뒤의 첫 재부팅 - notify.log 에 알림 줄이 하나도 없어도 12시간 넘게 지난 옛 끊김은 보지 않는다."""
    _evening_cut_1228(home)
    home.note("2026-12-28T22:31:00Z", "info", "daily_ledger 완료")
    home.note("2026-12-29T00:41:00Z", "info", "daily_build 완료")
    v = home.judge(boot_list((-2, "2026-12-21 01:05:00", "2026-12-28 09:12:30"),
                             (-1, "2026-12-28 09:13:25", "2026-12-29 03:00:00"),
                             (0, "2026-12-29 03:05:00", "2026-12-29 03:05:00")), "2026-12-29T03:05:00")
    assert "저녁 공시와 엑셀" not in v.body and "18:05" not in v.body
    assert not v.alert, v.body


def test_a_long_middle_boot_still_reports_what_the_first_cut_stopped(home: Home) -> None:
    """2차 중-A ① 12-24 20:00 꺼짐(18:05 저녁 작업 도는 중) → 20:01 켜짐, 알리기 전 12-25 07:00 다시 꺼짐: 실행 기록을
    보는 범위는 가장 이른 꺼짐에서 잰다."""
    home.run("20261224", "evening_chain", "2026-12-24T09:05:02Z", None, "running")
    home.run("20261224", "dart", "2026-12-24T09:05:10Z", None, "running")
    v = home.judge(boot_list((-2, "2026-12-21 01:05:00", "2026-12-24 11:00:00"),
                             (-1, "2026-12-24 11:01:00", "2026-12-24 22:00:00"),
                             (0, "2026-12-24 22:02:00", "2026-12-24 22:02:00")), "2026-12-24T22:02:00")
    assert v.alert
    assert "12-24(목) 20:00" in v.title
    assert "저녁 공시와 엑셀 - 12-24(목) 18:05 시작" in v.body.split("끊긴 작업", 1)[1]


def test_a_boot_that_waited_over_twelve_hours_is_still_carried_over(home: Home) -> None:
    """2차 중-A ② 알림 줄이 전에 한 번이라도 있었으면(배포 뒤), 그 줄을 남긴 부팅까지 시간 한도 없이 거슬러 간다 -
    18:12 꺼짐 뒤 인터넷을 12시간 넘게 기다리다 다시 꺼져도 저녁 작업 끊김을 적는다."""
    _evening_cut_1228(home)
    home.note("2026-12-21T01:08:00Z", "info", "서버가 꺼졌다 켜짐 - 12-21(월) 10:00 쯤 꺼짐 · 12-21(월) 10:05 켜짐")
    v = home.judge(boot_list((-3, "2026-12-14 00:00:00", "2026-12-21 01:00:00"),
                             (-2, "2026-12-21 01:05:00", "2026-12-28 09:12:30"),
                             (-1, "2026-12-28 09:13:25", "2026-12-28 21:30:00"),
                             (0, "2026-12-28 21:32:00", "2026-12-28 21:32:00")), "2026-12-28T21:32:00")
    assert v.alert
    assert "12-28(월) 18:12" in v.title
    assert "저녁 공시와 엑셀 - 12-28(월) 18:05 시작" in v.body.split("끊긴 작업", 1)[1]


def test_first_deploy_looks_back_twelve_hours_from_the_last_cut(home: Home) -> None:
    """2차 경-A 알림 줄이 하나도 없으면(첫 배포) 마지막 꺼짐에서 12시간 안의 꺼짐만 본다 - 9 ~ 10시간 간격으로 이어진
    꺼짐을 끝없이 거슬러 가지 않는다."""
    v = home.judge(boot_list((-4, "2026-12-21 01:05:00", "2026-12-27 05:00:00"),
                             (-3, "2026-12-27 05:01:00", "2026-12-27 14:00:00"),
                             (-2, "2026-12-27 14:01:00", "2026-12-27 23:00:00"),
                             (-1, "2026-12-27 23:01:00", "2026-12-28 09:12:30"),
                             (0, "2026-12-28 09:14:00", "2026-12-28 09:14:00")), "2026-12-28T09:14:00")
    assert "12-28(월) 08:00 쯤 꺼짐" in v.title, v.title
    assert "12-27" not in v.body


def test_run_rows_older_than_twelve_hours_in_the_same_boot_are_not_reported(home: Home) -> None:
    """경-1 같은 부팅 안에서 이틀 전에 죽은 실행 기록은 「꺼질 때 도는 중」이 아니다. 시각에는 날짜를 붙인다."""
    home.run("20261226", "dart_intraday", "2026-12-26T08:15:00Z", None, "running")     # 이틀 전 - 볼 거리 밖
    home.run("20261228", "dart_intraday", "2026-12-28T08:15:00Z", None, "running")
    home.note("2026-12-28T07:20:05Z", "info", "장 마감 수집·stage 준비 16:20")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 08:30:00", "2026-12-28 08:35:00"),
                   "2026-12-28T08:35:00")
    cut = v.body.split("끊긴 작업", 1)[1]
    assert "낮 공시 나눠 받기 - 12-28(월) 17:15 시작" in cut
    assert "12-26" not in v.body


def test_manual_run_after_the_job_ended_is_not_named_after_the_job(home: Home) -> None:
    """경-2 아침 빌드가 끝난 뒤 손으로 돌린 수집이 꺼질 때 돌고 있었다 - 아침 빌드 이름을 붙이지 않는다."""
    home.note("2026-12-27T22:30:01Z", "info", "daily_ledger 완료")
    home.note("2026-12-28T00:41:00Z", "info", "daily_build 완료")
    home.run("20261228", "kiwoom_fetch", "2026-12-28T01:30:00Z", None, "running")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 01:40:00", "2026-12-28 01:45:00"),
                   "2026-12-28T01:45:00")
    assert v.alert
    assert "아침 빌드" not in v.body
    assert "예약 밖에서 손으로 시작한 작업(기록 이름 kiwoom_fetch) - 12-28(월) 10:30 시작" in v.body


def test_kis_extra_is_trading_day_only(home: Home) -> None:
    """경-4 KIS 추가 자료는 휴장일에 부르지 않고 끝난다."""
    home.holidays(["20261225"])
    con = sqlite3.connect(home.root / "data/raw/kis_extra.db")
    con.execute("CREATE TABLE run_log (run_id INTEGER PRIMARY KEY, started_utc TEXT NOT NULL, ended_utc TEXT, "
                "mode TEXT NOT NULL, args TEXT NOT NULL, summary TEXT)")
    con.commit()
    con.close()
    cron = "30,55 8 * * 1-5 /bin/bash ~/quant-ledger/scripts/kis_extra.sh >> ~/quant-ledger/logs/kx.log 2>&1\n"
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-25 08:00:00", "2026-12-25 10:00:00"),
                   "2026-12-25T10:00:00", crontab=cron)
    assert "KIS 추가 자료" not in v.body
    assert not v.alert, v.body


def test_boot_time_before_down_time_is_a_clock_problem(home: Home) -> None:
    """경-5 켜진 시각이 꺼진 시각보다 앞이면 시계가 틀렸다 - 틀린 시각으로 만든 끊김 · 못 돈 작업은 적지 않는다."""
    _evening_cut_1228(home)
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:12:30", "2026-12-28 09:13:25"),
                   "2026-12-27T09:13:25")
    assert v.alert
    assert "서버 시계가 맞지 않음" in v.body
    assert "끊긴 작업:" not in v.body and "못 돈 작업(" not in v.body


@pytest.mark.parametrize(("booted", "missed"), [("2026-12-28T09:04:50", True), ("2026-12-28T09:04:20", False)])
def test_a_start_in_the_boot_minute_counts_as_missed(home: Home, booted: str, missed: bool) -> None:
    """9 cron 은 켜진 그 분의 작업을 건너뛴다고 본다(12-28 실측: 켜짐 뒤 25초에 cron 시작) - 켜짐 + 30초까지 못 돈 작업."""
    _normal_day_1228(home)
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:00:00", booted[:10] + " " + booted[11:]), booted)
    assert ("저녁 공시와 엑셀" in v.body) is missed
    assert v.alert is missed


def test_unreadable_run_log_does_not_read_as_excel_not_sent(home: Home) -> None:
    """경-7 실행 기록 DB 를 못 읽으면 단계를 가를 수 없다 - 엑셀이 안 나갔다고 읽히지 않게 적는다."""
    _normal_day_1228(home)
    home.run_db.unlink()
    home.run_db.mkdir()
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 10:30:00", "2026-12-28 10:33:00"),
                   "2026-12-28T10:33:00")
    line = next(ln for ln in v.body.splitlines() if "저녁 공시와 엑셀" in ln)
    assert "엑셀이 나갔는지는 확인하지 못했다" in line
    assert "빠질 수 있다" not in line


def test_done_steps_after_boot_are_not_counted(home: Home) -> None:
    """켜진 뒤에 끝난 단계(손으로 다시 돌림)는 꺼질 때 끝낸 것으로 세지 않는다."""
    _evening_cut_1228(home)
    home.run("20261228", "postclose_excel", "2026-12-28T11:00:00Z", "2026-12-28T11:05:00Z", "ok")
    v = home.judge(boots("2026-12-21 01:05:00", "2026-12-28 09:12:30", "2026-12-28 09:20:05"),
                   "2026-12-28T09:20:05")
    assert "못 끝낸 것: 공시 받기 · 저녁 엑셀 · 키움 수급과 공매도" in v.body


# ── 경-3 끝 표시 정규식 ↔ 스크립트 notify 제목 ──────────────────────────────
_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
# 체인마다 끝 줄(그 job 의 end 에 맞아야 한다). 스크립트에 그대로 있어야 한다 - 제목이 바뀌면 여기서 깨진다
END_TITLES: dict[str, tuple[str, list[str]]] = {
    "아침 원장 수집": ("daily_ledger", ["daily_ledger 실패: X", "daily_ledger 중단 — 대상 거래일 산출 실패",
                                     "daily_ledger 완료", "daily_ledger 건너뜀(D=X 이미 수집 완료)"]),
    "아침 빌드와 아침 엑셀": ("daily_build", ["daily_build 실패: X", "daily_build 중단 — 대상 거래일 산출 실패",
                                         "daily_build 완료", "daily_build 건너뜀(D=X 확정판 완료)",
                                         "daily_build 확정 빌드 후처리 실패: X"]),
    "저녁 공시와 엑셀": ("daily_evening", ["daily_evening 실패:X", "daily_evening 중단 — 캘린더 판정 불가",
                                       "daily_evening 완료", "daily_evening 휴장 — 건너뜀",
                                       "daily_evening 이미 완료 — 건너뜀"]),
    "장 마감 수집": ("postclose_chain", ["장 마감 수집·stage 준비 X", "장 마감 체인 실패: X", "장 마감 체인 X — 건너뜀",
                                    "장 마감 체인 완료", "장 마감 체인 설정 오류 — X 거부", "장 마감 체인 꺼짐 — X 건너뜀",
                                    "장 마감 체인 이미 실행 중 — 건너뜀", "장 마감 체인 락 실패",
                                    "장 마감 체인 체인 락 열기 실패", "장 마감 체인 실패: 빌드 락 열기(rc=3)",
                                    "장 마감 체인 — 두 판 대조 불일치", "장 마감 체인 게이트 경고",
                                    "장 마감 체인 기록형 단계 실패: X", "장 마감 체인 — 오늘 공시 미반영(전 거래일 공시로)",
                                    "장 마감 체인 — 두 판 대조 건너뜀(fi 규칙 바뀐 첫날)",
                                    "장 마감 체인 완료 — 그날 장 마감 체인 런 없음"]),
    "주간 자료 백업": ("backup_raw", ["backup_raw 실패:X", "backup_raw 완료 X"]),
    "주간 정리": ("gc", ["gc 완료 X", "gc 건너뜀", "gc 실패"]),
    "주간 업종 분류 받기": ("wics_weekly", ["WICS 주간 스냅샷 dt=X L1 검산 불일치", "WICS 주간 스냅샷 dt=X 실패 rc=X",
                                       "WICS 주간 스냅샷 dt=X 재시도 뒤에도 빈 응답", "WICS 주간 스냅샷 dt=X 완료",
                                       "WICS 주간 스냅샷 dt=X 빈 응답 있음"]),
}
# 원장 락(scripts/raw_lock.sh)의 끝 줄 - 락을 쓰는 체인마다 `<이름> …` 으로 남는다
LOCK_END = ["{n} 원장 락 대기 중 날짜가 바뀜(시작 X → 지금 X) — 이번 실행 중단", "{n} 이미 대기 중인 실행 있음 — 이번 실행 건너뜀",
            "{n} 락 실패"]


def _titles(script: str) -> list[str]:
    """notify 제목을 펼친다 - 변수는 X, `${A:-기본}` 은 기본값과 X 둘, $LABEL 은 스크립트의 LABEL 값 전부."""
    text = (_SCRIPTS / f"{script}.sh").read_text(encoding="utf-8")
    labels = re.findall(r'\bLABEL="([^"$]+)"', text) or ["X"]
    skipped = re.findall(r'SKIPPED="([^"]+)"', text)
    out: list[str] = []
    for raw in re.findall(r'notify\.sh "?\$?\w*"? "([^"]*)"', text):
        cands = [raw.replace("$LABEL", lab) for lab in labels]
        if "SKIPPED" in raw:
            cands = [re.sub(r"\$\{SKIPPED:-[^}]*\}|\$SKIPPED", sk, c) for c in cands for sk in skipped] + (cands if "${SKIPPED:-" in raw else [])
        for c in cands:
            c = re.sub(r"\$\{\w+:-([^}]*)\}", r"\1", c)
            out.append(re.sub(r"\$\([^)]*\)|\$\{\w+\}|\$\w+", "X", c))
    return out


@pytest.mark.parametrize("name", list(END_TITLES))
def test_end_regex_matches_script_end_titles_and_not_middle_ones(name: str) -> None:
    script, ends = END_TITLES[name]
    job = next(j for j in ra.JOBS if j.name == name)
    assert job.end is not None
    titles = _titles(script)
    assert len(titles) >= len(ends)
    for t in ends:
        assert t in titles, f"{script}: 끝 줄 없음 {t!r}"
        assert re.search(job.end, t), f"{name}: 끝 줄이 끝으로 안 읽힘 {t!r}"
    for t in titles:
        if t not in ends:
            assert not re.search(job.end, t), f"{name}: 중간 줄이 끝으로 읽힘 {t!r}"
    if "raw_lock_acquire" in (_SCRIPTS / f"{script}.sh").read_text(encoding="utf-8"):
        lock = (_SCRIPTS / "raw_lock.sh").read_text(encoding="utf-8")
        assert "원장 락 대기 중 날짜가 바뀜" in lock and "이미 대기 중인 실행 있음" in lock
        for t in LOCK_END:
            assert re.search(job.end, t.format(n=script)), f"{name}: 원장 락 끝 줄 {t!r}"
        assert not re.search(job.end, f"{script} 원장 락 대기")

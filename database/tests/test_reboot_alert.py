"""daily.reboot_alert - 서버가 다시 켜졌을 때 끊긴 작업 · 못 돈 작업을 가린다.

임시 QL_HOME 에 실행 기록(`data/raw/daily_run.db`) · `logs/notify.log` · 휴장 달력 · `local/` 설정을 만들고,
`journalctl --list-boots` · `crontab -l` 출력은 글자로 준다. 시각 · 기록은 모두 지어낸 값이다(12-28 과 같은 모양).
크론 줄은 README 「crontab 복구용 원문」과 같은 꼴이고, 저장소 밖 프로그램은 지어낸 `sample-app` 이다.
"""
from __future__ import annotations

import datetime as dt
import json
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

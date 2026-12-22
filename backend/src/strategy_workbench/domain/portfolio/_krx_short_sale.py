"""한국거래소 공매도 금지 기간표와 금융주 금지 명단의 owner.

목표 비중 컴파일러가 롱숏 전략의 숏 후보를 거를 때만 읽는다. 엔진은 금지를 모르고 받은 목표
비중대로 체결한다. 판정일은 신호일이 아니라 체결일이다. 표의 금지와 해제는 모두 시행 전에
발표돼 체결일 기준으로 읽어도 미래 정보가 아니다.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum


class ShortSaleRule(StrEnum):
    ALLOWED = "allowed"
    FINANCIALS_BANNED = "financials_banned"
    # 코스피200·코스닥150 구성종목만 허용. 당시 구성종목 이력이 없어 전 종목 금지로 계산한다(N-92).
    INDEX_MEMBERS_ONLY = "index_members_only"
    ALL_BANNED = "all_banned"


# `(첫 적용일, 규칙)`. 다음 행의 첫 적용일 전날까지 이어진다. 주석은 금융위원회 보도자료 번호다
# (`https://www.fsc.go.kr/<번호>`).
KRX_SHORT_SALE_PERIODS: tuple[tuple[date, ShortSaleRule], ...] = (
    (date.min, ShortSaleRule.ALLOWED),
    # eng/pr010101/21964
    (date(2008, 10, 1), ShortSaleRule.ALL_BANNED),
    # no010103/24345
    (date(2009, 6, 1), ShortSaleRule.FINANCIALS_BANNED),
    # eng/pr010101/21964
    (date(2011, 8, 10), ShortSaleRule.ALL_BANNED),
    # eng/pr010101/21973
    (date(2011, 11, 10), ShortSaleRule.FINANCIALS_BANNED),
    # no010103/24524
    (date(2013, 11, 14), ShortSaleRule.ALLOWED),
    # no010101/74200. 2020-08-27 연장은 https://dealsite.co.kr/articles/64729,
    # 2021-02 연장은 no010101/75290
    (date(2020, 3, 16), ShortSaleRule.ALL_BANNED),
    # no010101/75290
    (date(2021, 5, 3), ShortSaleRule.INDEX_MEMBERS_ONLY),
    # no010101/81013
    (date(2023, 11, 6), ShortSaleRule.ALL_BANNED),
    # no010101/84216
    (date(2025, 3, 31), ShortSaleRule.ALLOWED),
)

# 금융주 금지 기간의 종목 명단. 공식 명단을 찾지 못해 현재 DART 업종코드 64·65·66 에서 비금융
# 지주회사 등을 뺀 근사다. 이름은 현재 이름이다. 공식 발표는 "금융주"라고만 하고 우선주를 따로
# 말하지 않는다. 같은 회사가 낸 주식이라 명단 회사의 우선주도 금지로 본다.
_FINANCIAL_TICKERS: frozenset[str] = frozenset(
    {
        "000060",  # 메리츠화재
        "000370",  # 한화손해보험
        "000400",  # 롯데손해보험
        "000470",  # 그린손해보험
        "000540",  # 흥국화재
        "000545",  # 흥국화재우
        "000547",  # 흥국화재2우B
        "000610",  # 제일화재
        "000810",  # 삼성화재
        "000815",  # 삼성화재우
        "001200",  # 유진투자증권
        "001270",  # 부국증권
        "001275",  # 부국증권우
        "001290",  # 상상인증권
        "001450",  # 현대해상
        "001500",  # 현대차증권
        "001510",  # SK증권
        "001515",  # SK증권우
        "001720",  # 신영증권
        "001725",  # 신영증권우
        "001750",  # 한양증권
        "001755",  # 한양증권우
        "002550",  # KB손해보험
        "003450",  # 현대증권
        "003457",  # 현대증권2우B
        "003460",  # 유화증권
        "003465",  # 유화증권우
        "003470",  # 유안타증권
        "003475",  # 유안타증권우
        "003530",  # 한화투자증권
        "003535",  # 한화투자증권우
        "003540",  # 대신증권
        "003545",  # 대신증권우
        "003547",  # 대신증권2우B
        "003690",  # 코리안리
        "004940",  # 외환은행
        "005270",  # 대구은행
        "005280",  # 부산은행
        "005830",  # DB손해보험
        "005940",  # NH투자증권
        "005945",  # NH투자증권우
        "006220",  # 제주은행
        "006350",  # 전북은행
        "006800",  # 미래에셋증권
        "006805",  # 미래에셋증권우
        "007200",  # 진흥저축은행
        "007330",  # 푸른저축은행
        "007800",  # 솔로몬저축은행
        "008560",  # 메리츠증권
        "010050",  # 우리종금
        "010460",  # 화인자산관리
        "012420",  # 메리츠종금
        "016360",  # 삼성증권
        "016420",  # NH농협증권
        "016560",  # 서울저축은행
        "016600",  # 큐캐피탈
        "016610",  # DB증권
        "019430",  # 넥서스투자
        "019550",  # SBI인베스트먼트
        "019570",  # GMI벤처
        "019590",  # 에스유앤피
        "021060",  # 한림창투
        "021080",  # 에이티넘인베스트
        "021880",  # 메이슨캐피탈
        "021960",  # KB캐피탈
        "023460",  # CNH
        "023760",  # 한국캐피탈
        "024100",  # 제일저축은행
        "024110",  # 기업은행
        "025340",  # 그린기술투자
        "025610",  # 한국저축은행
        "026540",  # 제일창투
        "027830",  # 대성창투
        "029780",  # 삼성카드
        "030210",  # 다올투자증권
        "030610",  # 교보증권
        "031920",  # 신민저축은행
        "032830",  # 삼성생명
        "033660",  # 우리금융캐피탈
        "034510",  # 무한투자
        "034830",  # 한국토지신탁
        "037620",  # 미래에셋증권
        "039490",  # 키움증권
        "041190",  # 우리기술투자
        "053000",  # 우리금융
        "055550",  # 신한지주
        "071050",  # 한국금융지주
        "071055",  # 한국금융지주우
        "071057",  # 한국금융지주2우B
        "078020",  # LS증권
        "082640",  # 동양생명
        "086790",  # 하나금융지주
        "088350",  # 한화생명
        "105560",  # KB금융
        "138040",  # 메리츠금융지주
        "138930",  # BNK금융지주
        "139130",  # iM금융지주
        "175330",  # JB금융지주
    }
)


def short_sale_rule(execution_on: date) -> ShortSaleRule:
    """체결일에 적용되는 공매도 규칙."""
    return next(rule for start, rule in reversed(KRX_SHORT_SALE_PERIODS) if start <= execution_on)


def bans_all_shorts(rule: ShortSaleRule) -> bool:
    return rule in (ShortSaleRule.ALL_BANNED, ShortSaleRule.INDEX_MEMBERS_ONLY)


def is_short_banned(rule: ShortSaleRule, security_id: str) -> bool:
    """`security_id` 는 `<티커>:<상장 구간 번호>` 다."""
    if rule is ShortSaleRule.FINANCIALS_BANNED:
        return security_id.partition(":")[0] in _FINANCIAL_TICKERS
    return bans_all_shorts(rule)

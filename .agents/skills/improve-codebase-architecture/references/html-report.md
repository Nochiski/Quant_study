# HTML 보고서 형식

구조 리뷰는 OS 임시 폴더의 혼자 열리는 HTML 파일 하나로 그린다. Tailwind 와 Mermaid 는 CDN 에서 받는다. 그래프 모양의 도식은 Mermaid 가 안정적으로 그리고, 더 편집된 그림(질량 도식 · 단면)은 손으로 만든 div 와 인라인 SVG 가 맡는다. 둘을 섞는다 — 전부 Mermaid 로 그리면 뻔해 보인다.

## 뼈대

```html
<!doctype html>
<html lang="ko">
  <head>
    <meta charset="utf-8" />
    <title>{{저장소 이름}} 구조 리뷰</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script type="module">
      import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.esm.min.mjs";
      mermaid.initialize({ startOnLoad: true, theme: "neutral", securityLevel: "loose" });
    </script>
    <style>
      /* Tailwind 로 깔끔히 안 되는 것만 작게 덧댄다:
         점선 seam, 손으로 그린 듯한 화살촉 등 */
      .seam { stroke-dasharray: 4 4; }
      .leak { stroke: #dc2626; }
      .deep { background: linear-gradient(135deg, #0f172a, #1e293b); }
    </style>
  </head>
  <body class="bg-stone-50 text-slate-900 font-sans">
    <main class="max-w-5xl mx-auto px-6 py-12 space-y-12">
      <header>...</header>
      <section id="candidates" class="space-y-10">...</section>
      <section id="top-recommendation">...</section>
    </main>
  </body>
</html>
```

## 머리

저장소 이름, 날짜, 짧은 범례: 실선 상자 = 모듈, 점선 = seam, 빨간 화살표 = 샘, 두꺼운 어두운 상자 = 깊은 모듈. 소개 문단 없이 바로 후보로 들어간다.

## 후보 카드

도식이 무게를 진다. 글은 적고 쉽게, codebase-design 어휘를 격식 없이 쓴다.

후보 하나가 `<article>` 하나다.

- **제목**: 짧게, 무엇을 깊게 만드는지 이름 붙인다(예: 「실행 설정 해소 경로 접기」).
- **배지 줄**: 추천 강도(`강함` = emerald, `살펴볼 만함` = amber, `추측` = slate)와 의존성 분류 태그(`프로세스 안` · `로컬 대역` · `ports & adapters` · `진짜 외부` — codebase-design 의 deepening).
- **파일**: 고정폭 목록, `font-mono text-sm`.
- **Before / After 도식**: 가운데 놓는 핵심. 두 칸을 나란히. 아래 패턴을 본다.
- **문제**: 한 문장. 무엇이 아픈가.
- **해법**: 한 문장. 무엇이 바뀌나.
- **이득**: 짧은 목록. 예: 「테스트가 인터페이스 하나를 지난다」, 「실행 설정 해소가 새지 않는다」, 「얕은 래퍼 4개를 지운다」.
- **정한 설계 결정과 부딪힘**(있으면): amber 색 상자 안에 한 줄.

설명 문단을 쓰지 않는다. 도식을 이해하는 데 문단이 필요하면 도식을 다시 그린다.

## 도식 패턴

후보에 맞는 패턴을 고르고 섞는다. 모든 도식을 똑같이 그리지 않는다 — 다양함도 목적의 일부다.

### Mermaid 그래프 (의존성 · 호출 흐름의 기본)

「X 가 Y 를, Y 가 Z 를 부르고, 엉킨 모습을 보라」가 요점이면 Mermaid `flowchart` · `graph` 를 쓴다. 갑자기 끼어든 느낌이 없게 Tailwind 카드로 감싼다. classDef 로 새는 간선은 빨갛게, 깊은 모듈은 어둡게 칠한다. 「before: 왕복 6번, after: 1번」에는 시퀀스 도식이 잘 맞는다.

```html
<div class="rounded-lg border border-slate-200 bg-white p-4">
  <pre class="mermaid">
    flowchart LR
      A[http_api 라우트] --> B[backtest_run]
      B --> C[artifact_local]
      C -.leak.-> D[equity_duckdb]
      classDef leak stroke:#dc2626,stroke-width:2px;
      class C,D leak
  </pre>
</div>
```

### 손으로 그린 상자와 화살표 (Mermaid 배치가 어긋날 때)

모듈은 테두리와 이름표가 있는 `<div>`, 화살표는 relative 컨테이너 위에 absolute 로 놓은 인라인 SVG `<line>` · `<path>`. after 도식을 안쪽이 흐릿한 두꺼운 테두리의 깊은 모듈 하나로 보이고 싶을 때 쓴다 — Mermaid 는 그 무게감을 못 낸다.

### 단면 (층층이 얕은 구조)

가로 띠(`h-12 border-l-4`)를 쌓아 호출이 지나는 층을 보인다. before: 아무것도 안 하는 얇은 층 6개. after: 모은 책임 이름이 붙은 두꺼운 띠 1개.

### 질량 도식 (「인터페이스가 구현만큼 넓다」)

모듈마다 사각형 둘 — 인터페이스 표면적 하나, 구현 하나. before: 인터페이스 사각형이 구현 사각형만큼 높다(얕음). after: 인터페이스는 낮고 구현은 높다(깊음).

### 호출 그래프 접기

before: 함수 호출 트리를 중첩 상자로. after: 같은 트리를 상자 하나로 접고, 이제 안쪽이 된 호출은 그 안에 흐리게.

## 스타일

- 기업 대시보드가 아니라 편집물처럼. 여백을 넉넉히. 제목에 serif 를 써도 된다(`font-serif` 가 stone · slate 와 잘 어울린다).
- 색은 아껴 쓴다: 강조색 하나(emerald 나 indigo)와 샘의 빨강, 경고의 amber.
- before/after 가 스크롤 없이 나란히 앉게 도식 높이를 약 320px 로.
- 도식 안 모듈 이름표는 `text-xs uppercase tracking-wider` 로 — UI 가 아니라 도식으로 읽히게.
- 스크립트는 Tailwind CDN 과 Mermaid ESM import 뿐이다. 나머지는 정적이다 — 앱 코드 없음, Mermaid 렌더링 말고는 상호작용 없음.

## 가장 먼저 할 것

큰 카드 하나. 후보 이름, 왜인지 한 문장, 그 카드로 가는 앵커 링크. 그것뿐이다.

## 말투

쉽고 짧게. 다만 구조의 명사와 동사는 codebase-design 어휘에서 그대로 가져온다. 짧게 쓴다고 말을 바꾸지 않는다.

**그대로 쓸 말**: 모듈 · 인터페이스 · 구현 · 깊이 · 깊은 · 얕은 · seam · adapter · leverage · 지역성.

**바꿔 쓰지 않을 말**: 컴포넌트 · 서비스 · 유닛(모듈 대신) · API · 시그니처(인터페이스 대신) · 경계(seam 대신) · 레이어 · 래퍼(모듈을 뜻할 때).

**어울리는 문장**:

- 「성과 지표 표시 모듈이 얕다: 인터페이스가 구현과 거의 같다.」
- 「결과 쓰기가 seam 너머로 샌다.」
- 「깊게: 인터페이스 하나, 테스트할 곳 하나.」
- 「adapter 둘이 seam 을 정당화한다: 운전은 worker 프로세스, 테스트는 같은 프로세스 스레드.」

**이득 목록**은 어휘로 이득을 말한다: 「지역성: 버그가 한 모듈에 모인다」, 「leverage: 인터페이스 하나, 호출처 N 곳」, 「인터페이스가 줄고 구현이 래퍼를 흡수한다」. 「유지보수가 쉬워진다」 · 「코드가 깔끔해진다」는 쓰지 않는다 — 어휘에 없는 말이라 제 몫을 못 한다.

얼버무리지 않고, 뜸 들이지 않고, 「짚고 넘어갈 점은…」 같은 말을 쓰지 않는다. 문장이 목록이 될 수 있으면 목록으로, 목록 항목을 지울 수 있으면 지운다. 어휘에 없는 말이 필요하면 새 말을 짓기 전에 어휘에 있는 말을 찾는다.

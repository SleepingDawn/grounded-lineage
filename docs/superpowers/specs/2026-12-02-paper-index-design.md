# 주제 통합 논문 색인과 근거 재사용 — 설계

날짜: 2026-12-02 · 상태: 초안(사용자 승인 전)

## 1. 의도와 이유

grounded-lineage는 조사마다 연구 루트(`SNU_RESEARCH_ROOT`) 아래에 주제 폴더를 만든다. 각 폴더의 `evidence/*.json`에 논문별 근거 기록이 있다. 지금은 이 기록이 주제 폴더 안에만 있고, 파일 이름도 주제마다 따로 정한 짧은 키(`rmg.json`)다. 그래서 다른 Claude 세션이 새 조사를 시작하면 이미 읽은 논문인지 알 수 없다. 결국 같은 논문을 다시 찾고, 받고, 읽는다.

사용자는 주제마다 `<Topic>.html` 하나만 읽는다. 나머지 산출물은 다른 Claude 세션이 쓰는 초안 저장소 역할을 한다. 이 설계의 목적은 **앞선 조사에서 읽은 내용을 다른 세션이 찾아서, 다시 읽지 않고 재사용**하게 하는 것이다. 재사용한 근거는 HTML에서 직접 읽은 근거와 **구별해서 표시**한다.

## 2. 목표 · 비목표 · 반목표

**목표**
- 연구 루트의 모든 주제를 훑어서, 논문(work) 단위로 묶은 통합 색인을 만든다.
- 세션이 DOI, arXiv ID, OpenAlex ID로 기존 기록을 찾을 수 있게 한다.
- 찾은 기록을 자기 주제로 가져오면 출처가 남게 하고, lint가 검사하게 한다.
- 근거 위치에 짧은 원문 앵커를 저장해서 사실 재사용의 정확도를 높인다. 이 앵커는 나중에 ReadCube 하이라이트를 만들 때도 쓴다.
- HTML(계보도 근거 패널, 보고서 참고문헌 라벨)에서 재사용 근거를 구별해 보여 준다.
- pilot과 스킬 문서에 두 절차를 넣는다. 조사를 시작할 때 색인을 확인하고, 끝날 때 색인을 다시 만든다.

**비목표**
- Obsidian 볼트나 Obsidian MCP는 만들지 않는다. 사람이 볼트를 열어 볼 일이 없기 때문이다. 다만 색인의 Markdown에 `[[…]]` 링크를 넣어서, 나중에 그 폴더를 Obsidian으로 열면 바로 쓸 수 있게 한다.
- ReadCube 하이라이트 생성은 이번 범위가 아니다. 앵커만 저장해 둔다. ReadCube 서지 등록과 메모는 지금처럼 유지하고, 사용 별점을 추가한다(5.9).
- 기록을 중앙 저장소로 옮기지 않는다. 진짜 기록은 계속 주제 폴더에 둔다.
- 재사용 시 판단을 자동으로 다시 내리지 않는다.
- 기존 기록에 앵커를 일괄로 채워 넣지 않는다.

**반목표** (기능은 돌아가도 이렇게 되면 실패다)
- 재사용 때문에 읽기 깊이 라벨이 올라간다. 예: 원래 "초록만 확인"이던 기록이 재사용 후 "본문 확인"으로 보인다.
- 보고서에서 이번 세션이 직접 읽지 않은 근거가 직접 읽은 것처럼 보인다.
- 색인이 원본 기록과 따로 수정되는 두 번째 원본이 되어 서로 어긋난다.
- 앵커가 없는 기존 주제 폴더가 lint에서 에러를 내거나 페이지 생성이 깨진다.
- 다른 주제의 판단 기준(criteria)이 새 질문에 그대로 쓰여서, 다른 질문의 met/not_met이 새 보고서의 근거가 된다.

## 3. 제약

- 연구 루트는 Dropbox 안에 있다. 여러 세션이 동시에 돌 수 있다. 색인 파일은 `_papers/` 안에서 한 파일씩, 같은 폴더의 임시 파일에 쓴 뒤 `os.replace`로 원자적으로 교체하고 `index.json`을 마지막에 쓴다(2026-12-02 변경: Dropbox rename 잠금 이후. 이전에는 임시 폴더 + 폴더 rename). 주제 폴더의 원본 기록은 색인 명령이 절대 수정하지 않는다.
- 데스크톱에서는 몇 초짜리 테스트만 돌린다. 전체 테스트는 DGX/Odin에서 돌린다(사용자 규칙).
- 저작권과 TDM 때문에 앵커는 짧게 둔다. 원문 그대로 한두 문장, 200자 이하로 하고, 길면 lint가 경고한다. 전문이나 긴 인용은 저장하지 않는다.
- 읽기 깊이 라벨은 `access`와 `read_mode`에서 계산한다(`evidence.derive_label`). 사람이 라벨을 직접 쓰지 않는다는 원칙을 유지한다.
- 논문 동일성 판정은 `handoff.identifiers` / `handoff.different_work`를 재사용한다. 기준은 DOI, arXiv, OpenAlex다.

## 4. 검토한 방식

| 방식 | 내용 | 장점 | 단점 |
|---|---|---|---|
| **A (선택)** | 주제 폴더는 그대로 두고, 통합 색인을 매번 새로 생성 | 기존 도구 변경 최소. 다시 만들면 되므로 어긋남이 없음. 동시 실행에 안전 | 조사 후 재생성 필요(pilot이 자동 실행) |
| B | 기록을 `_papers/<DOI>.json`으로 중앙화, 주제별 판단 칸 | 중복 없음 | 기존 폴더 전면 이전. lint/trace/page/verify 수정 필요. Dropbox 동시 쓰기 충돌 |
| C | 색인 없이 grep | 만들 것 없음 | 짧은 키 파일명이라 불안정. 판본과 라벨이 안 보임. 세션마다 방식이 달라짐 |

사용자는 A를 골랐다. 동시 실행에 안전하고, 기존 도구를 거의 건드리지 않으며, 색인이 틀어져도 다시 만들면 되기 때문이다.

## 5. 결정된 내용

### 5.1 원문 앵커 (`quote`)
- `criteria[].evidence[]`의 각 locator와 `results[]`의 각 항목에 선택 필드 `quote`를 추가한다. PDF나 HTML에 인쇄된 그대로의 짧은 구절이다.
- 이 필드는 선택이다. 없어도 lint 에러가 나지 않는다. 앞으로 `read_mode`가 `pages`/`sections`/`figure`인 locator에는 `quote`를 넣도록 `evidence-format.md`에 적는다.
- lint 규칙은 두 가지다. `quote`가 200자를 넘으면 경고한다. `read_mode: terms`인데 `quote`만으로 본문을 읽은 것처럼 보이는 경우는 라벨 계산에 영향을 주지 않는다. 즉 `quote`는 라벨에 쓰이지 않는다.
- `evidence verify`가 이미 PDF 페이지를 다시 읽으므로, `quote`가 그 페이지에 있는지도 확인하게 한다(공백과 하이픈 정규화 후 부분 일치).

### 5.2 통합 색인 생성: `scholarly-access-agent papers index`
- 입력은 연구 루트다(`--root`로 바꿀 수 있음). 루트의 하위 폴더 중 `evidence/`가 있는 폴더만 주제로 본다. `_papers/`와 숨김 폴더는 건너뛴다.
- 출력 위치는 `<root>/_papers/`다. 매번 모든 출력을 메모리에서 만든 뒤 파일마다 제자리에서 쓴다.
  (2026-12-02 변경: Dropbox rename 잠금 이후. 이전에는 `_papers.tmp-<pid>`에 전체를 쓰고 폴더째 rename으로 바꿨다. 실제 Dropbox 루트에서 새 폴더의 rename이 29초 넘게 WinError 5로 거부되는 일이 있었고, 짧은 rename 시험은 0–4초에 성공했으므로 더 오래 기다리는 것은 해법이 아니었다. 폴더 교체는 매번 약 718개 파일을 다시 써서 Dropbox 동기화를 일으켰고, 별점 기록을 옮겨 담아야 해서 기록을 잃을 뻔했다.)
  - 기존 파일과 바이트가 같으면 쓰지 않는다(수정 시각 유지). 다르면 같은 폴더의 `<파일>.tmp-<pid>-<n>`에 쓰고 `os.replace`로 교체한다. 잠금 오류만 파일당 약 29초 재시도하고, 끝내 실패하면 임시 파일을 지우고 어느 파일인지 밝혀 실패한다(CLI는 한 줄 메시지, 종료 코드 1).
  - `index.json`은 모든 Markdown 뒤에 마지막으로 쓴다. lookup과 stale 판정은 `index.json`만 읽으므로 이것이 커밋 지점이다. 내용이 `built_on`/`built_epoch` 말고 같고 그 `built_epoch` 뒤에 수정된 기록이 없으면 `index.json`도 다시 쓰지 않는다.
  - 이번 빌드가 만들지 않은 `works/*.md`, `topics/*.md`는 지운다(잠겨 있으면 경고만). `_papers/` 최상위의 다른 파일, 특히 `readcube_ratings.json`은 색인 명령이 읽지도 쓰지도 않는다.
  - 두 실행이 겹치면 Markdown 쓰기가 섞일 수 있다. 파일 하나의 교체는 원자적이고 `index.json`은 마지막에 쓴 실행 것이 남는다. 이것은 받아들인다.
  - 예전 방식의 잔여물 정리(한 번만 의미 있음, 실패해도 계속): `_papers/`가 없고 1시간 넘은 `_papers.old-*`가 있으면 가장 새것을 `_papers`로 되돌린다. `_papers/`에 별점 기록이 없으면 `_papers.old-*`/`_papers.tmp-*` 중 가장 새 기록을 복사해 넣는다(이미 있는 기록은 덮지 않는다). 그 뒤 1시간 넘은 그런 폴더를 지운다(아직 복사하지 못한 유일한 별점 기록을 가진 폴더는 남긴다). `_papers/`, `works/`, `topics/` 안의 1시간 넘은 `*.tmp-*` 파일도 지운다. 1시간 규칙은 예전 버전의 동시 실행을 건드리지 않기 위한 것이다.
  - `index.json`: 기계용 색인. work마다 다음을 담는다.
    - `ids`(doi/arxiv/openalex), `title`, `year`
    - `records[]`: 기록마다 `topic`, `stem`, `path`(루트 기준 상대 경로), `label`(derive_label), `level`(handoff.reading_level), `version_read`, `access`, `read_on`, `criteria`(기준 이름과 판단만), `results`(id, quantity, value, unit, condition, verified 여부), locator 수와 `quote`가 있는 locator 수, `reused_from`(재사용 기록이면)
  - 재사용 기록(`reused_from` 있음)은 색인에서 최초 원본 기록 아래에 붙인다. 원본처럼 따로 세지 않는다. 재사용 기록에 `copied`가 아닌 locator가 있으면 새로 읽은 부분이 있다는 표시(`adds_reading: true`)를 붙인다.
  - `works/<slug>.md`: work당 한 파일. frontmatter에 ids, title, year, 주제 목록, 최고 읽기 수준을 넣는다. 본문에는 주제별 판단과 locator(앵커 포함)를 넣고, 주제 노트를 `[[topics/<Topic>]]`로 링크한다.
  - `topics/<Topic>.md`: 주제당 한 파일. 그 주제의 work 목록을 `[[works/<slug>]]`로 링크하고, `<Topic>.html` 경로를 적는다.
  - `README.md`: 색인을 어떻게 쓰는지 한 단락. 다른 세션이 처음 읽는 파일이다.
- 같은 work 판정은 identifiers 교집합으로 한다. 판정 규칙: 같은 id 종류가 있는데 값이 다르면 다른 work다(`different_work`). 겹치는 id 종류가 없고 제목만 같으면 합치지 않는다. 이 경우는 `index.json`의 `warnings`에 "제목이 같지만 id가 다름"으로 남긴다.
- 읽을 수 없거나 lint 에러가 있는 기록도 색인에는 넣는다. 다만 `lint_errors` 수를 붙이고, 재사용 대상에서는 빠진다(5.4).
- `read_on`: 기록에 `read_on`(YYYY-MM-DD) 필드가 있으면 그 값을 쓴다. 없으면 파일 수정 시각을 쓰고 `read_on_source: "mtime"`으로 표시한다. 새 기록에는 `read_on`을 쓰도록 `evidence-format.md`에 적는다.

### 5.3 조회: `scholarly-access-agent papers lookup`
- 입력: 하나 이상의 id(DOI, arXiv, OpenAlex, DOI URL), 또는 `--file ids.txt`.
- 출력: JSON. id마다 일치하는 work와 그 records를 낸다. 정렬은 읽기 수준이 높은 순, 그다음 `read_on`이 최신인 순이다. 일치하는 게 없으면 `found: false`.
- 색인이 없거나, 어떤 주제의 evidence 파일이 색인보다 새로우면 경고를 내고, `--rebuild`를 주면 먼저 다시 만든다.

### 5.4 재사용: `scholarly-access-agent papers reuse`
- 사용법: `papers reuse <source Topic>/<stem> --into <target topic folder> [--stem <new stem>]`
- 동작은 원본 기록을 대상 주제의 `evidence/<stem>.json`에 복사하고 다음 처리를 하는 것이다.
  - `reused_from`을 추가한다: `{topic, stem, read_on, copied_on, source_sha256, label, via}`.
    - `source_sha256`은 원본 파일 바이트의 해시다.
    - `label`은 복사 시점에 원본에서 계산한 읽기 깊이 라벨의 스냅샷이다.
    - `topic`/`stem`은 항상 **최초 원본**을 가리킨다. 원본 자체가 재사용 기록이면, `papers reuse`가 그 기록의 `reused_from`을 따라가서 최초 원본에서 복사한다. 거쳐 간 기록은 `via: ["<Topic>/<stem>", …]`에 남긴다. (빌더 확인 후 결정, 작성자 판단)
  - 원본의 `criteria`는 **제자리에 그대로 둔다.** 각 criterion에 `"inherited": true`를 붙이고, 그 안의 locator마다 `"copied": true`를 붙인다. locator가 `criteria[].evidence[]` 안에만 있으므로, 이렇게 해야 `derive_label`, lint, `trace`, `verify`가 수정 없이 동작한다. (빌더 확인 후 결정, 작성자 판단. criteria를 옮기면 locator가 사라져 라벨이 떨어지고 lint 에러가 났다.)
  - `inherited` criterion은 앞선 주제의 질문에 대한 판단이다. 새 질문의 근거로 인용하지 않는다(5.5). 원본의 `results`는 그대로 둔다. 이것이 사실 재사용이다.
  - `source_file`이 있으면 대상 주제 폴더 기준 상대 경로로 고친다(예: `../<source Topic>/pdfs/x.pdf`). 그래야 `evidence verify`가 원본 PDF를 찾는다.
- 대상 파일이 이미 있으면 거부한다. `--force`는 없다.
- 원본에 lint 에러가 있으면 거부한다.

### 5.5 재사용 기록의 판단 규칙 (세션이 따르는 규칙, 스킬 문서에 기록)
- **사실**(방법, 조건, `results`, locator와 앵커)은 다시 읽지 않고 쓴다.
  - 예외: `results` 중 `verified_by`가 없는 값을 보고서에 인용하려면, 먼저 `evidence verify`로 확인한다. `source_file` PDF가 없어서 확인할 수 없으면 그 수치는 인용하지 않는다.
- **판단**은 새 질문의 기준으로 기록한다. 새 criterion은 `inherited` criterion 옆에 추가한다.
  - 새 기준이 `inherited` criterion과 같은 질문이면, 그 criterion에서 `inherited`를 빼고 `"reused": true`로 바꾼다. 판단과 locator(`copied` 유지)는 그대로 둔다. 같은 질문인지는 세션이 판단하고, 그 이유를 `reason`에 덧붙인다.
  - 기준이 다르면, 앵커와 locator가 가리키는 페이지나 섹션만 읽고 새 criterion과 새 locator를 쓴다. 새 locator에는 `copied`를 붙이지 않는다. 직접 읽은 것이므로 `reused` 표시도 하지 않는다.
  - 보고서와 `trace`는 `inherited` criterion의 판단을 이번 질문의 근거로 쓰지 않는다. 그 locator의 사실(방법, 조건)만 인용할 수 있다.
- **읽기 깊이**는 원래 기록에서 물려받는다. 새로 읽은 locator가 있으면 계산 규칙대로 라벨이 올라갈 수 있다.
- **`access` 변경:** 원본이 `abstract_only`였는데 이번 세션이 PDF를 받아 페이지를 읽었다면, `access`와 `read_via`를 바꿔도 된다. 단 `copied`가 아닌 locator가 그 읽기를 뒷받침해야 한다(5.6).

### 5.6 lint 추가 규칙 (`evidence lint`)
- `reused_from`이 있으면 원본 파일이 존재해야 한다. 없으면 경고를 내고, 원본 없이도 재사용 기록 자체는 유효하다.
- 원본의 현재 해시가 `source_sha256`과 다르면 "원본이 갱신됨"으로 경고한다.
- `"reused": true`나 `"inherited": true`인 criterion은 `reused_from`이 있는 기록에만 올 수 있다. 그 안의 locator는 모두 `copied: true`여야 한다. 어기면 에러다.
- **라벨 상한 (에러):** 기준은 `reused_from.label` 스냅샷이다. 원본 파일이 없거나 바뀌어도 이 스냅샷으로 판단한다.
  - 기록의 현재 라벨이 스냅샷보다 높으면, `copied`가 아닌 locator만으로 라벨을 다시 계산한다. 그 값도 현재 라벨 이상이어야 통과한다.
  - 다시 계산할 때는 기록의 현재 `access`/`read_via`를 쓴다.
  - 결과적으로 `access`만 `fulltext_pdf`로 바꾸고 새로 읽은 locator가 없으면 에러가 된다.
  (빌더 확인 후 결정, 작성자 판단)

### 5.7 HTML 표시
- 계보도 근거 패널(`lineage/page.py` `node_evidence` → `page.js`)
  - 재사용 기록이면 "앞선 조사 기록 재사용 · <source Topic> · <read_on>" 줄을 추가한다.
  - `reused: true`인 판단과 `copied: true`인 locator 옆에 "재사용" 표시를 붙인다.
  - `inherited` criterion은 "앞선 조사의 판단 (기준: …)"이라는 별도 묶음으로 접어서 보여 준다.
  - 모서리 배지는 같은 라벨 색을 쓰되, 재사용이면 외곽선 형태로 구별한다.
- 보고서 참고문헌: `evidence labels` 출력에 `origin` 열(`direct` / `reused:<Topic>`)을 추가한다. 보고서를 쓰는 에이전트는 라벨 뒤에 "· 재사용(<Topic>)"을 붙인다. `report trace`는 재사용 기록도 일반 기록처럼 추적한다.
- 문구는 한국어로 하고, 기존 패널의 어조를 따른다.

### 5.8 스킬과 pilot 절차
- `snu-library-scholarly-access`(`research-workflow.md`):
  - 후보 논문을 받거나 읽기 전에 `papers lookup --file`로 한 번에 조회한다. 기록이 있으면 `papers reuse`를 먼저 하고 5.5 규칙을 따른다.
  - 조회 결과와 재사용 수를 검색 로그에 남긴다.
- `research-pilot`:
  - 각 플레이북의 읽기 단계 앞에 조회 단계를 넣는다. 끝 단계(ReadCube 등록 옆)에서 `papers index`를 실행한다.
  - "재사용으로 읽지 않은 편수"는 실행 중 **측정한 값**이다. 단계 원장(`run.jsonl`)과 최종 보고서의 방법 노트에 기록한다. 사전 비용 예측(`cost estimate`, 예행)은 바꾸지 않는다. 예행은 검색과 조회를 하지 않으므로 이 수를 알 수 없기 때문이다. (빌더 확인 후 결정, 작성자 판단)
- `evidence-format.md`: `quote`, `read_on`, `reused_from`, `reused`, `copied` 필드를 설명한다.
- `research-topic-scout`: 신규성 검토 때 색인을 조회해서, 다른 주제에서 이미 읽은 관련 논문을 후보에 포함한다.

### 5.9 ReadCube 등록 시 사용 별점
사용자는 앱의 별점 칸에서 별점을 보기를 원한다. 태그로 대신하는 방식은 고려했지만 사용자가 원하지 않았다.

**별점의 의미.** 논문의 질이 아니라 **조사에서 어떻게 쓰였는지**를 나타낸다. 기록에서 자동으로 계산하고, 사람이 매기지 않는다. (작성자 제안)

| 별점 | 조건 |
|---|---|
| 5 | 본문 확인, 그리고 핵심 근거: `lineage.json`의 `key` 노드이거나 `verdict`/`trends`에 인용됨 |
| 4 | 본문 확인, 그리고 보고서에 인용됨(`report trace`의 인용 키) |
| 3 | 발췌 확인으로 인용됨 |
| 2 | 인용 맥락만 또는 초록만으로 인용됨 |
| 1 | 등록만 되고 근거로 인용되지 않음 |

- 여러 주제에서 쓰인 논문은 가장 높은 값을 쓴다.
- 재사용 기록은 그 주제에서 인용됐으면 같은 규칙으로 센다. 읽기 깊이는 물려받은 라벨이다.
- 계산은 `papers index`가 한다. work마다 `usage_rating`과 근거(어느 주제, 어떤 조건)를 `index.json`에 넣는다.

**현재 MCP의 한계.** 현재 readcube-mcp(커밋 c801120으로 고정, 비공식)에는 별점을 쓰는 도구가 없다. 별점은 항목의 `user_data`에 있다. 메모와 태그는 쓸 수 있지만 별점은 안 되고, `batch_update_metadata`는 article/ext_ids만 고친다. 별점이 없는 항목의 `user_data`에는 별점 키가 아예 없어서, 필드 이름과 값 범위를 아직 모른다.

**구현 순서**
1. **필드 확인.** 사용자가 앱에서 테스트 컬렉션("Claude API Test")의 항목 하나에 별점을 매긴다. 그 항목을 `get_paper`로 읽어 필드 이름과 값 범위를 확인한다. 앱 별점이 0–5인지, 반 별이 있는지도 여기서 확인한다.
2. **readcube-mcp 확장.** `readcube_set_rating(collection_id, item_id, rating)` 도구를 추가한다. 메모·태그와 같은 쓰기 경로(`client._write`)와 검증 장부 방식을 따른다.
   - 수정은 이 저장소에 패치 파일로 보관한다. 설치기가 고정 커밋을 받은 뒤 패치를 적용한다.
   - 고정 커밋을 올릴 때 패치가 적용되지 않으면 설치기가 별점 기능 없이 진행하고 경고한다. (작성자 판단)
3. **실제 쓰기 검증.** 테스트 컬렉션에서 쓰기, 다시 읽기, 원래대로 되돌리기를 확인한다. 기존 쓰기 도구와 같은 방식으로 이 기능을 VERIFIED로 만든다. 설치기의 검증 단계에도 넣는다.
4. **등록 절차.** `readcube.md`의 등록 단계 뒤에 별점 단계를 추가한다.

**사용자 별점 보호.** 스킬이 매긴 별점은 `<root>/_papers/readcube_ratings.json`에 기록한다(item_id → 값, 날짜).
- 다음 등록 때는 앱의 현재 별점이 비어 있거나 이 기록의 값과 같을 때만 갱신한다. 둘 다 아니면 사용자가 직접 바꾼 것이므로 건드리지 않고, 보고에 "사용자 별점 유지" 수를 남긴다.
- 기존 라이브러리 항목 중 이번 조사에 쓰이지 않은 항목에는 별점을 매기지 않는다.
- `capabilities`에서 이 기능이 VERIFIED가 아니면 별점 단계를 건너뛰고, 건너뛴 이유를 보고한다.

## 6. 빌더에게 맡기는 것
- 모듈 배치: `src/scholarly_access_agent/papers.py` 하나로 할지 패키지로 할지, CLI 연결 방식(`cli.py`의 `evidence` 위임 방식을 따름).
- slug 규칙(DOI 기반, 파일시스템 안전, 충돌 시 접미사).
- `index.json` 세부 키 이름. 위에 적은 정보가 다 들어가면 된다.
- 앵커 대조의 정규화 세부(유니코드, 합자, 하이픈 줄바꿈).
- 테스트 구성. 임시 연구 루트 fixture로 몇 초 안에 끝나는 단위 테스트를 만든다. 데스크톱에서는 새 테스트와 관련 테스트만 돌린다.
- MCP 서버(`mcp/server.py`)에 lookup을 노출할지 여부. 이번에는 CLI만으로 충분하다.

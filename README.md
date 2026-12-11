# LENS - LG Employee Norm Support

행동강령·윤리규범·부패방지 규정·세무 정책 문서를 기반으로 답하는 임직원용 RAG 챗봇입니다. 직원이 자신의 상황을 입력하면 관련 조항과 지금 할 일을 출처와 함께 안내합니다.

**[웹 데모 열기](https://sojeongshin.github.io/lg-norm-guide/)** (데모 모드: Claude를 호출하지 않고 미리 작성한 답변을 보여줍니다)

| | |
|---|---|
| 프로젝트 | LG전자 AX School 팀 프로젝트 (2026.10) |
| 역할 | 팀 리더, LLM 프롬프트 설계, GitHub Actions 배포 |
| 기술 | Python, Streamlit, Claude API, MarkItDown, GitHub Actions |

## 주요 작업

### 문서 변환으로 토큰 사용 효율화
- 규정 PDF를 그대로 넣지 않고 MarkItDown으로 Markdown 변환해 토큰 사용을 줄였습니다.
- 행동강령은 2단 편집이라 기본 변환에서 좌우 단의 문장이 섞였습니다. 단을 나눠 읽는 변환기를 MarkItDown에 추가해 원문 순서를 지켰습니다.
- 매 요청에 똑같이 들어가는 규칙과 문서 전체에는 1시간 프롬프트 캐싱을 적용했습니다.

### PRD와 입출력 형식·예시로 프롬프트 설계
- 문서에 있는 조항만 근거로 답하고, 문서에 없는 금액 한도·기한·절차는 쓰지 않도록 했습니다.
- 관련 조항이 없으면 억지로 답하지 않고 담당 부서에 문의하도록 안내합니다.
- 답변은 JSON 스키마로 받습니다. 인용한 출처는 실제 조항과 대조합니다.

### 질문과 관련된 조항 검색
- 문서를 조항 단위로 나누고, 문자 bigram TF-IDF와 문서 우선순위 가중치로 문서별 상위 3개 조항을 찾습니다.
- 찾은 조항을 우선 참고 근거로 Claude에 함께 전달합니다.

### 자동 배포와 캐시 문제 해결
- `main`에 push하면 GitHub Actions가 웹 데모를 GitHub Pages에 배포합니다.
- 배포 후에도 이전 버전이 로드되는 캐시 문제가 있어, 앱 파일을 `no-store`로 요청해 해결했습니다.

## 실행

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

API 키가 없으면 데모 모드로 실행됩니다. 실제 Claude 답변을 받으려면 실행 전에 환경변수를 설정합니다. 키는 코드에 넣지 않습니다.

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

| 모드 | 답변 방식 |
|---|---|
| 데모 (키 없음, 웹 데모) | 샘플 상황 6개는 조항을 근거로 미리 작성한 답변을, 그 외 입력은 검색된 조항 원문을 보여줍니다. |
| Claude (키 있음) | 규정 문서와 검색된 조항을 근거로 Claude가 답변합니다. |

모델과 추론 수준은 `CLAUDE_MODEL`(기본 `claude-opus-5-5`), `CLAUDE_EFFORT`(기본 `low`)로 바꿀 수 있습니다.

규정 PDF가 바뀌면 다음 명령으로 다시 변환합니다.

```bash
pip install "markitdown[pdf]"
python scripts/convert_docs.py
```

## 구성

| 파일 | 내용 |
|---|---|
| `app.py` | Streamlit 화면 |
| `rag.py` | 문서 분할, 조항 검색, 프롬프트, Claude API 호출 |
| `demo.py` | 데모 모드 답변 |
| `corpus/*.md` | `데이터/*.pdf`를 Markdown으로 변환한 규정 문서 |
| `scripts/convert_docs.py` | 규정 PDF를 Markdown으로 변환 (MarkItDown) |
| `site/index.html` | 브라우저에서 앱을 실행하는 웹 데모 (stlite) |
| `.github/workflows/pages.yml` | 웹 데모 자동 배포 |

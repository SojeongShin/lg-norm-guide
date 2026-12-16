"""LENS - LG Employee Norm Support (규범 가이드 챗봇) - Streamlit 단일 화면.

실행: streamlit run app.py
ANTHROPIC_API_KEY가 없으면 데모 모드(API 미사용)로 동작한다.
"""

import base64
import html
import os
import re
import sys
import time

import streamlit as st
import streamlit.components.v1 as components

try:
    import anthropic
except ImportError:  # 브라우저(stlite) 배포본은 데모 모드 전용
    anthropic = None

import demo
import rag

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
try:
    st.set_page_config(page_title="LENS - LG Employee Norm Support",
                       page_icon=os.path.join(ASSETS, "favicon.png"), layout="centered")
except Exception:  # 이미지 아이콘을 못 읽는 환경이면 이모지로 대체
    st.set_page_config(page_title="LENS - LG Employee Norm Support", page_icon="🔍", layout="centered")


def _data_uri(name: str) -> str:
    with open(os.path.join(ASSETS, name), "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


LOGO_SYMBOL = _data_uri("lens-symbol.png")

# (버튼에 보이는 말, 챗봇에 묻는 상황, 참고할 규정)
SAMPLES = [
    ("거래처에서 고가의 명절 선물을 받았어요",
     "거래처 담당자가 명절에 20만 원 상당의 고가 선물을 집으로 보냈어요. 받아도 되나요?",
     ["anticorruption", "ethics", "conduct"]),
    ("돈을 주면 통관을 빨리 해주겠대요",
     "해외 통관이 몇 주째 막혀 있는데, '통관 컨설턴트'라는 사람이 소액만 주면 내일 바로 풀어준다고 합니다.",
     ["anticorruption", "conduct"]),
    ("세금을 줄이려고 법인 간 가격을 바꾸재요",
     "해외 법인 간 거래가격을 세금을 줄이는 쪽으로 조정하자는 제안을 받았습니다.",
     ["tax", "ethics"]),
    ("전 직장 동료가 미공개 제품 일정을 물어봐요",
     "전 직장 동료가 우리 회사 미공개 제품의 출시 일정을 물어봅니다.",
     ["conduct", "ethics"]),
    ("협력사를 심사하는데 친척 회사가 지원했어요",
     "제가 협력사 선정 심사를 맡았는데, 친척이 운영하는 회사가 지원했습니다.",
     ["ethics", "anticorruption", "conduct"]),
    ("회식비 영수증을 잃어버렸어요",
     "팀 회식비를 개인 카드로 결제했는데 영수증을 잃어버렸어요. 어떻게 처리하나요?",
     ["tax"]),
]

# 글꼴: 챗봇의 안내는 고딕(IBM Plex Sans KR), 규정 원문은 명조(Gowun Batang)로 구분한다.
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Gowun+Batang&family=IBM+Plex+Sans+KR:wght@400;500;700&display=swap');
:root {--ink:#2B1C21; --muted:#6A5A60; --crimson:#A50034; --glass:#EDF3F8; --line:#E0D9DC}
.stApp, .stApp p, .stApp li, .stApp label, .stApp button, .stApp textarea, .stApp input,
.stApp h1, .stApp h2, .stApp h3 {font-family:'IBM Plex Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif; word-break:keep-all}
.stApp [data-testid="stMainBlockContainer"], .stApp .block-container {max-width:46rem; padding-top:4rem; padding-bottom:4rem}
.stApp [data-testid="stHeader"] {background:transparent}

.brand {display:flex; align-items:center; gap:.6rem; margin:0 0 1.75rem}
.brand img {height:2.75rem; width:auto}
.brand b {font-size:1.35rem; color:var(--crimson); letter-spacing:.02em}
.brand span {color:var(--muted); font-size:.95rem}

.stApp h1.ask {font-size:2.25rem; font-weight:700; line-height:1.3; letter-spacing:-.02em; padding:0; margin:0 0 .5rem; color:var(--ink)}
.stApp p.lead {font-size:1.1rem; line-height:1.65; color:var(--muted); margin:0 0 .75rem}
.stApp h2.sec {font-size:1.35rem; font-weight:700; line-height:1.4; letter-spacing:-.01em; padding:0; margin:2.25rem 0 .5rem; color:var(--ink)}
.stApp p.note {font-size:.92rem; line-height:1.6; color:var(--muted); margin:.25rem 0 0}

.stApp .stTextArea textarea {font-size:1.1rem; line-height:1.6}
.stApp [data-testid="InputInstructions"] {display:none}
.st-key-scroll {position:absolute; height:0; overflow:hidden}
.st-key-pick {margin-top:.5rem}
.st-key-restart [data-testid="stHorizontalBlock"] {flex-wrap:nowrap; gap:.5rem}
.st-key-restart [data-testid="stColumn"] {flex:0 0 auto !important; width:auto !important; min-width:0 !important}
.stApp .stButton button {min-height:2.9rem; border-radius:.5rem}
.stApp .stButton button p {font-size:1rem}
.st-key-samples .stButton, .st-key-samples button,
.st-key-samples [class*="st-key-sample_"], .st-key-suggest, .st-key-suggest .stButton, .st-key-suggest button {width:100% !important}
.st-key-go button p {font-size:1.1rem; font-weight:700}
.st-key-samples button, .st-key-suggest button {justify-content:flex-start; text-align:left; border-color:var(--line); padding:.6rem .9rem}
.st-key-samples button > *, .st-key-suggest button > * {width:100%; justify-content:flex-start}
.st-key-samples button p, .st-key-suggest button p {text-align:left; line-height:1.45}

.asked {border-left:4px solid var(--line); padding:.1rem 0 .1rem 1rem; margin:0 0 .75rem; font-size:1.1rem; line-height:1.65; color:var(--ink)}

/* 할 일 말풍선: LENS 로고(말풍선 + 돋보기)가 직접 말해 주는 모양 */
.speaker {display:flex; align-items:center; gap:.75rem; margin:1.75rem 0 .6rem}
.speaker img {height:4rem; width:auto}
.stApp .speaker h1 {font-size:2rem; font-weight:700; letter-spacing:-.02em; padding:0; margin:0; color:var(--ink)}
[class*="st-key-todo_"] {background:var(--glass); border-radius:.25rem 1.25rem 1.25rem 1.25rem; padding:1.25rem 1.4rem}
[class*="st-key-todo_"] label > div:not([data-testid]) {margin-top:.45rem}
[class*="st-key-todo_"] label p {font-size:1.15rem !important; line-height:1.55 !important; font-weight:500}
.stApp .nobasis {font-size:1.1rem; line-height:1.65; margin:0 0 .75rem}

.rule {border-top:1px solid var(--line); padding:1rem 0 .25rem}
.stApp .rule h3 {font-size:1.12rem; font-weight:700; line-height:1.45; padding:0; margin:0}
.stApp .rule .doc {font-size:.92rem; color:var(--muted); margin:.1rem 0 .6rem}
.stApp .rule .act {font-size:1.05rem; line-height:1.7; font-weight:500; margin:0 0 .5rem}
.stApp .rule .sum {font-size:1rem; line-height:1.7; color:var(--muted); margin:0 0 .25rem}
.stApp .orig-title {font-size:.95rem; font-weight:700; margin:.5rem 0 .25rem}
.stApp .orig {border-left:3px solid var(--line); padding-left:.9rem; margin:0 0 1rem}
.stApp .orig p {font-family:'Gowun Batang', 'AppleMyungjo', 'Batang', serif; font-size:1rem; line-height:1.8; margin:0 0 .3rem; color:var(--ink)}
.stApp .orig p.b1, .stApp .orig p.b2 {padding-left:1rem; text-indent:-.8rem}
.stApp .orig p.b2 {padding-left:2rem}
@media (max-width:640px) {
  .stApp h1.ask {font-size:1.8rem} .stApp .speaker h1 {font-size:1.65rem} .speaker img {height:3.25rem}
  .st-key-go [data-testid="stElementContainer"], .st-key-go .stButton, .st-key-go button {width:100% !important}
  .brand {margin-bottom:1.25rem} [class*="st-key-todo_"] {padding:1rem}
}
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def load_bot():
    try:  # requirements-kure.txt를 설치한 로컬 앱은 KURE-v1로, 웹 데모는 글자 검색으로 조항을 찾는다
        from search_kure import KureCorpus
    except ImportError:
        return rag.GuideBot(rag.Corpus())
    return rag.GuideBot(KureCorpus())


bot = load_bot()
corpus = bot.corpus
has_key = anthropic is not None and bool(os.environ.get("ANTHROPIC_API_KEY"))

ss = st.session_state
ss.setdefault("turns", [])     # [{"question", "result", "retrieved", "meta"}]
ss.setdefault("history", [])   # Claude messages (user/assistant 교대)
ss.setdefault("question", "")  # 첫 질문. 값이 있으면 답변 화면을 보여준다
ss.setdefault("picked", [])    # 사용자가 고른 규정 (비어 있으면 전체)
ss.setdefault("active_cats", [])
ss.setdefault("pending", False)     # 첫 질문에 아직 답하지 않았으면 True
ss.setdefault("need_input", False)
ss.setdefault("situation", "")
ss.setdefault("cats", [])
ss.setdefault("demo_mode", True)
ss.setdefault("sample_idx", None)  # 첫 질문이 샘플과 일치하면 그 번호 (추천 후속 질문 연결)


def start(question: str, cats: list[str]):
    ss.turns, ss.history, ss.sample_idx = [], [], None
    ss.question, ss.picked = question, list(cats)
    ss.active_cats = list(cats) or list(rag.DEFAULT_ORDER)
    ss.pending, ss.need_input = True, False


def start_typed():
    if ss.situation.strip():
        start(ss.situation.strip(), ss.cats)
    else:
        ss.need_input = True


def start_sample(i: int):
    start(SAMPLES[i][1], SAMPLES[i][2])


def back(keep: bool):
    """질문 화면으로 돌아간다. keep이면 적었던 상황을 그대로 남긴다."""
    ss.situation, ss.cats = (ss.question, ss.picked) if keep else ("", [])
    ss.turns, ss.history, ss.question, ss.pending = [], [], "", False


# ---------------------------------------------------------------- 처리 ---
def run_query(question: str, followup: bool) -> bool:
    """질문에 답해 ss.turns에 추가한다. 오류로 답하지 못하면 화면에 알리고 False를 돌려준다."""
    cats = ss.active_cats
    retrieved = corpus.search(question if not followup else ss.turns[0]["question"] + " " + question, cats)
    user_turn = rag.build_user_turn(question, cats, retrieved, followup)
    status = st.empty()
    t0 = time.time()
    if not followup:
        ss.sample_idx = demo.match_sample(question, [s[1] for s in SAMPLES])

    def run_demo():
        with st.spinner("규정을 확인하는 중…"):
            if sys.platform != "emscripten":  # 브라우저(Pyodide)에서는 대기 생략
                time.sleep(1.2)
            result = demo.answer(corpus, question, [s[1] for s in SAMPLES], cats, retrieved, followup,
                                 ss.sample_idx)
        ss.turns.append({"question": question, "result": result, "retrieved": retrieved, "followup": followup,
                         "meta": "데모 모드로 답변 (API 미호출)"})

    if ss.demo_mode or not has_key:
        run_demo()
        return True

    def progress(n):
        status.info(f"답변을 작성하는 중… ({n:,}자 생성, {time.time() - t0:.0f}초)")

    status.info("규정을 확인하는 중…")
    try:
        result, content, usage = bot.ask(ss.history, user_turn, progress)
    except anthropic.AuthenticationError:
        status.empty()
        run_demo()
        ss.turns[-1]["warning"] = "API 키가 올바르지 않아 데모 답변을 보여드립니다."
        return True
    except anthropic.RateLimitError:
        status.error("요청이 많아 잠시 제한되었습니다. 잠시 후 다시 시도해 주세요.")
        return False
    except anthropic.APIConnectionError:
        status.error("네트워크 오류로 Claude API에 연결하지 못했습니다.")
        return False
    except anthropic.APIStatusError as e:
        status.error(f"API 오류 ({e.status_code}): {e.message}")
        return False
    except Exception as e:  # 파싱 실패·거절 등
        status.error(f"답변 생성 실패: {e}")
        return False
    status.empty()
    ss.history += [{"role": "user", "content": user_turn}, {"role": "assistant", "content": content}]
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    ss.turns.append({"question": question, "result": result, "retrieved": retrieved, "followup": followup,
                     "meta": f"응답 {time.time() - t0:.1f}초 · 캐시 읽기 {cache_read:,} 토큰 · "
                             f"입력 {usage.input_tokens:,} · 출력 {usage.output_tokens:,}"})
    return True


def scroll_top(view: str):
    """화면이 바뀌면 맨 위부터 보여준다. Streamlit은 이전 스크롤 위치를 그대로 두기 때문이다."""
    script = (f"<script>/* {hash(view)} */"
              "const main = window.parent.document.querySelector('[data-testid=\"stMain\"]');"
              "if (main) main.scrollTo(0, 0);</script>")
    with st.container(key="scroll"):
        if hasattr(st, "iframe"):
            st.iframe(script, height=1)
        else:  # st.iframe이 없는 이전 버전
            components.html(script, height=1)


# ---------------------------------------------------------------- 질문 화면 ---
def render_ask():
    st.markdown("<h1 class='ask'>어떤 상황인가요?</h1>"
                "<p class='lead'>겪은 일을 그대로 적어 주세요. 사내 규정에서 근거를 찾아 지금 할 일을 알려드립니다.</p>",
                unsafe_allow_html=True)
    st.text_area("상황", key="situation", height=120, label_visibility="collapsed",
                 placeholder="예: 거래처 담당자가 명절 선물을 집으로 보냈어요. 받아도 되나요?")
    if ss.need_input:
        st.warning("상황을 먼저 적어 주세요. 아래 예시를 골라도 됩니다.")
    with st.container(key="go"):
        st.button("할 일 확인하기", type="primary", on_click=start_typed)
    st.markdown("<p class='note'>개인 이름이나 거래처명은 빼고 적어 주세요.</p>", unsafe_allow_html=True)
    with st.container(key="pick"), st.expander("참고할 규정 고르기 (선택)"):
        st.multiselect("고르지 않으면 4종을 모두 확인합니다. 먼저 고른 규정을 더 중요하게 봅니다.",
                       options=list(rag.CATEGORIES), format_func=lambda c: rag.CATEGORIES[c], key="cats",
                       placeholder="규정 선택")

    st.markdown("<h2 class='sec'>비슷한 상황이 있나요?</h2>", unsafe_allow_html=True)
    with st.container(key="samples"):
        for row in range(0, len(SAMPLES), 2):
            for i, col in zip((row, row + 1), st.columns(2)):
                col.button(SAMPLES[i][0], key=f"sample_{i}", on_click=start_sample, args=(i,))
    if ss.demo_mode or not has_key:
        st.markdown("<p class='note'>데모 버전입니다. 위 예시에는 준비된 답변을, 직접 적은 상황에는 "
                    "관련 규정 원문을 보여줍니다.</p>", unsafe_allow_html=True)


# ---------------------------------------------------------------- 답변 화면 ---
def original_html(text: str) -> str:
    """규정 원문(Markdown)을 문단과 글머리표로 바꾼다."""
    out = []
    for line in text.splitlines():
        m = re.match(r"( *)- (.+)", line)
        if m:
            out.append(f"<p class='b{2 if m.group(1) else 1}'>• {html.escape(m.group(2))}</p>")
        elif line.strip():
            out.append(f"<p>{html.escape(line)}</p>")
    return "".join(out)


def render_sources(sources: list[str]):
    with st.expander(f"규정 원문 {len(sources)}개 보기"):
        for src in sources:
            chunk = corpus.match_source(src)
            if not chunk:
                st.warning(f"{src}: 원문과 대조하지 못했습니다. 규정을 직접 확인해 주세요.")
                continue
            korean = f"<p class='note'>한글 요약: {html.escape(chunk.summary_ko)}</p>" if chunk.summary_ko else ""
            st.markdown(f"<p class='orig-title'>{html.escape(chunk.citation)}</p>{korean}", unsafe_allow_html=True)
            st.markdown(f"<div class='orig'>{original_html(chunk.text)}</div>", unsafe_allow_html=True)


def render_rules(title: str, cards: list[dict]):
    if not cards:
        return
    st.markdown(f"<h2 class='sec'>{title}</h2>", unsafe_allow_html=True)
    for c in cards:
        action = f"<p class='act'>{html.escape(c['action'])}</p>" if c["action"].strip() else ""
        doc = rag.CATEGORIES.get(c["category"], c["category"])
        doc = "" if c["clause_title"].startswith(doc) else f"<p class='doc'>{html.escape(doc)}</p>"
        st.markdown(f"<div class='rule'><h3>{html.escape(c['clause_title'])}</h3>{doc}"
                    f"{action}<p class='sum'>{html.escape(c['summary'])}</p></div>", unsafe_allow_html=True)
        if c["sources"]:
            render_sources(c["sources"])


def render_todo(ti: int, r: dict, title: str):
    st.markdown(f"<div class='speaker'><img src='{LOGO_SYMBOL}' alt=''><h1>{title}</h1></div>",
                unsafe_allow_html=True)
    with st.container(key=f"todo_{ti}"):
        if not r["has_basis"]:
            st.markdown(f"<p class='nobasis'>{html.escape(r['no_basis_message'])}</p>", unsafe_allow_html=True)
        for i, item in enumerate(r["checklist"]):
            st.checkbox(item, key=f"chk-{ti}-{i}")
    st.markdown("<p class='note'>참고용 안내입니다. 최종 판단은 준법사무국 등 담당 부서에 확인하세요.</p>",
                unsafe_allow_html=True)


def render_turn(ti: int, turn: dict):
    r = turn["result"]
    if turn.get("warning"):
        st.warning(turn["warning"])
    if r.get("search_only"):  # 데모 모드에서 준비된 답변이 없는 질문
        found = r["has_basis"]
        render_todo(ti, r, "관련 규정을 찾았어요" if found else "관련 규정을 찾지 못했어요")
        if found:
            notice = r.get("demo_notice", "데모에서는 AI 해석 없이 검색된 규정 원문만 보여줍니다.")
            st.markdown(f"<p class='note'>{html.escape(notice)}</p>", unsafe_allow_html=True)
        render_rules("찾은 규정", r["cards"])
        if r.get("similar"):
            with st.expander("혹시 관련 있을 수 있는 규정 보기"):
                for c in r["similar"]:
                    st.markdown(f"<div class='rule'><h3>{html.escape(c['clause_title'])}</h3>"
                                f"<p class='sum'>{html.escape(c['summary'])}</p></div>", unsafe_allow_html=True)
        return

    render_todo(ti, r, "지금 할 일" if r["has_basis"] else "규정에는 없는 내용이에요")
    order = {c: i for i, c in enumerate(ss.active_cats)}
    cards = sorted(r["cards"], key=lambda c: order.get(c["category"], 99))
    render_rules("이렇게 안내하는 이유", [c for c in cards if c["relevance"] == "direct"])
    render_rules("함께 참고할 규정", [c for c in cards if c["relevance"] == "indirect"])
    none = [rag.CATEGORIES.get(c["category"], c["category"]) for c in cards if c["relevance"] == "none"]
    if none and r["has_basis"]:
        st.markdown(f"<p class='note'>관련 조항이 없는 규정: {html.escape(', '.join(none))}</p>", unsafe_allow_html=True)


def render_answer():
    st.markdown(f"<div class='asked'>{html.escape(ss.question)}</div>", unsafe_allow_html=True)
    with st.container(key="restart"):
        edit, new = st.columns(2)
        edit.button("상황 고치기", on_click=back, args=(True,))
        new.button("새로 묻기", on_click=back, args=(False,))

    if ss.pending:
        ss.pending = False
        run_query(ss.question, followup=False)
    if not ss.turns:  # 오류로 답변을 받지 못한 경우
        st.button("다시 확인하기", on_click=start, args=(ss.question, ss.picked))
        return

    for ti, turn in enumerate(ss.turns[:-1]):  # 지난 답변은 할 일만 접어 두고 최근 답변을 바로 보여준다
        with st.expander("첫 답변 다시 보기" if ti == 0 else f"지난 질문: {turn['question']}"):
            st.markdown("\n".join(f"- {html.escape(item)}" for item in turn["result"]["checklist"])
                        or html.escape(turn["result"]["no_basis_message"]))
    last = ss.turns[-1]
    if last["followup"]:
        st.markdown(f"<div class='asked'>{html.escape(last['question'])}</div>", unsafe_allow_html=True)
    render_turn(len(ss.turns) - 1, last)

    # 샘플로 시작한 상담이면 대표 후속 질문을 버튼으로 제안 (아직 묻지 않았을 때만)
    suggested = demo.FOLLOWUPS[ss.sample_idx][0] if ss.sample_idx is not None else None
    st.markdown("<h2 class='sec'>이어서 물어보기</h2>", unsafe_allow_html=True)
    if suggested and all(t["question"] != suggested for t in ss.turns):
        if st.button(suggested, key="suggest"):
            if run_query(suggested, followup=True):
                st.rerun()

    with st.container():  # 화면 아래에 고정하면 Streamlit이 답변 끝으로 스크롤하므로 본문 안에 둔다
        follow = st.chat_input("이어서 궁금한 점을 적어 주세요")
    if follow:
        if run_query(follow, followup=True):
            st.rerun()


# ---------------------------------------------------------------- 설정 ---
def render_settings():
    st.markdown("<div style='height:1.5rem'></div>", unsafe_allow_html=True)
    with st.expander("설정과 작동 방식"):
        st.toggle("데모 모드 (API 미사용, 무료)", key="demo_mode", disabled=not has_key,
                  help="끄면 Claude API를 호출해 답변합니다(유료).")
        if not has_key:
            st.caption("ANTHROPIC_API_KEY가 없어 데모 모드로만 동작합니다.")
        counts = ", ".join(f"{name} {len(corpus.by_category(cat))}개" for cat, name in rag.CATEGORIES.items())
        st.caption(f"규정 4종을 조항 단위로 나눠 검색합니다({corpus.search_name}): {counts}")
        st.caption(f"모델 {rag.MODEL}, effort {rag.EFFORT}. 규정 전체를 시스템 프롬프트에 넣고 프롬프트 캐싱을 적용합니다.")
        if ss.turns:
            st.caption(ss.turns[-1]["meta"])
            st.caption("검색된 조항과 점수: " + ", ".join(
                f"{ch.citation} {score:.2f}" for ch, score in ss.turns[-1]["retrieved"]))


# 답변 화면에서는 로고가 할 일 옆에 나오므로 머리글에서는 뺀다
logo = "" if ss.question else f"<img src='{LOGO_SYMBOL}' alt=''>"
st.markdown(f"<div class='brand'>{logo}<b>LENS</b><span>LG 임직원 규정 안내</span></div>",
            unsafe_allow_html=True)
if ss.question:
    render_answer()
else:
    render_ask()
render_settings()
scroll_top(f"{ss.question}/{len(ss.turns)}")

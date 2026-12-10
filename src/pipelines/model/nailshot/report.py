"""실험 보고서 (요청마다 엑셀, outputs/nailshot/reports)."""
import json
import os
import threading
import time
from datetime import datetime

from nailshot.config import REPORT_DIR
from nailshot.tracing import share_run, tracing_on


def seen_tip(seen, finger, want):
    """판정 결과 한 손가락 -> 팁 번호 (같은 디자인 팁 중에 want 가 있으면 want 로 봐요). 0 = 안 보임 · 불일치."""
    v = (seen or {}).get(finger)
    if isinstance(v, (list, tuple)):
        nums = [int(x) for x in v if int(x or 0) > 0]
        return want if want in nums else (nums[0] if nums else 0)
    return int(v or 0)


def box_iou_dice(a, b):
    """두 상자 [x0, y0, x1, y1] -> (IoU, Dice)."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    sa = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    sb = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = sa + sb - inter
    return (inter / union if union > 0 else 0.0), (2 * inter / (sa + sb) if sa + sb > 0 else 0.0)


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return p, r, f


def finger_f1(pairs):
    """[(기대 팁 번호, luna 가 본 팁 번호)] (0 = 판단 안 함 제외) -> (정확도, 손가락(팁 번호)별 F1 dict, 매크로 F1)."""
    pairs = [(e, g) for e, g in pairs if g]
    if not pairs:
        return None, {}, None
    acc = sum(1 for e, g in pairs if e == g) / len(pairs)
    per = {}
    for c in sorted({e for e, _ in pairs}):
        tp = sum(1 for e, g in pairs if e == c and g == c)
        fp = sum(1 for e, g in pairs if e != c and g == c)
        fn = sum(1 for e, g in pairs if e == c and g != c)
        per[c] = prf(tp, fp, fn)[2]
    vals = [v for v in per.values() if v is not None]
    return acc, per, (sum(vals) / len(vals) if vals else None)


# ---------------------------------------------------------------------------------------------- 실험 보고서 (엑셀)
# 요청(업로드 1번)마다 reports/실험보고서_<시각>.xlsx 를 자동으로 저장하고, reports/실험보고서_누적.xlsx 도 새로 써요.
#   시트: 요약 · 세트별 결과(고른 레퍼런스 · 총 걸린 시간 · 비용) · 단계별 비용 · 시간(luna / Image-2 호출마다) · 단계 합계
# 비용 · 시간은 CostTracker 가 기록하는 순간 지금 스레드에 묶인 보고서로 같이 들어가요 (run_bind).
REPORT_RUNS = os.path.join(REPORT_DIR, "runs.jsonl")      # 누적 보고서용 원본 기록 (실행마다 1줄)

_RUN_BIND = {}                                             # 스레드 번호 -> (보고서, 세트 번호 또는 None)


def run_bind(report, item=None):
    if report is not None:
        _RUN_BIND[threading.get_ident()] = (report, item)


def run_unbind():
    _RUN_BIND.pop(threading.get_ident(), None)


def run_note(**fields):
    """지금 스레드가 맡은 세트의 보고서 칸을 채워요 (예: 동그란 사진 레퍼런스)."""
    rb = _RUN_BIND.get(threading.get_ident())
    if rb and rb[1] is not None:
        rb[0].item(rb[1], **fields)


def _stage_name(label, model):
    lab = str(label or "")
    if lab.startswith("(평가"):
        return lab.strip("()").replace("평가: ", "평가 · ") + " (luna)"
    named = {"(디자인 인식)": "디자인 인식 · 손 고르기 (luna)", "(세트 나누기)": "세트 나누기 (luna)",
             "(가격 읽기)": "가격 읽기 (luna)", "(팁 다시 확인)": "팁 다시 확인 (luna)",
             "(배너 계획서)": "배너 계획서 (luna)", "(세트 확인)": "세트 확인 (luna)",
             "(팁 축 재기)": "팁 축 재기 (luna)", "(인스타 게시물)": "인스타 게시물 작성 (luna)",
             "(가격표 수정 확인)": "가격표 수정 확인 (luna)", "(프롬프트 수정)": "결과 수정 (Image-2)"}
    if lab in named:
        return named[lab]
    if model == "tip-paste":
        return "팁 붙이기 (프로그램, 요금 없음)"
    if lab.startswith("guide:"):
        return "동그란 사진 (Image-2)"
    if lab.startswith("scene-fix:"):
        return _stage_check(lab)
    if lab.startswith("scene:"):
        return "장면 사진 네일 · 배경 (Image-2)"
    if lab.startswith("배너:"):
        return "배너 (Image-2)"
    return "네일 입히기 (Image-2)"


def run_report_used():
    """지금 스레드의 보고서 숫자를 누가 쓰는지: 엑셀로 저장하는 보고서(실험 서버)이거나 Langfuse 가 켜져 있으면 True.
    서비스 서빙(보고서 메모리에만 · Langfuse 키 없음)이면 False. 보고서에 묶이지 않은 호출은 예전처럼 True."""
    rb = _RUN_BIND.get(threading.get_ident())
    if not rb:
        return True
    return bool(getattr(rb[0], "saved", True)) or tracing_on()


def run_check(rows, **fields):
    """지금 스레드가 맡은 세트의 자동 검수 기록 (손가락별 줄 + 세트 칸)."""
    rb = _RUN_BIND.get(threading.get_ident())
    if rb and rb[1] is not None:
        rb[0].add_checks(rb[1], rows, **fields)


def check_metrics(items, checks):
    """자동 검수 지표: 승인 1장당 비용 · 손가락별 실패율 (후보 기준 / 최종 기준)."""
    done = [it for it in items if it.get("자동 검수")]
    if not done:
        return {}
    ok = sum(1 for it in done if it.get("자동 검수") == "통과")
    usd = sum(float(it.get("세트 비용(USD)") or 0) for it in done)
    krw = sum(float(it.get("세트 비용(원)") or 0) for it in done)
    out = {"[검수] 검수한 세트": len(done), "[검수] 승인(통과)": ok,
           "[검수] 승인률": _r3(ok / len(done)),
           "[검수] 승인 1장당 비용(USD)": round(usd / ok, 5) if ok else None,
           "[검수] 승인 1장당 비용(원)": round(krw / ok, 1) if ok and krw else None,
           "[검수] 후보 생성 수": sum(int(it.get("후보 수") or 0) for it in done),
           "[검수] 다시 그리기 수": sum(int(it.get("다시 그리기") or 0) for it in done)}
    for ko in ("엄지", "검지", "중지", "약지", "새끼"):
        first = [c for c in checks if c.get("손가락") == ko and str(c.get("단계", "")).startswith("후보")]
        last = [c for c in checks if c.get("손가락") == ko and c.get("최종")]
        if first:
            out[f"[검수] {ko} 실패율(후보)"] = _r3(sum(1 for c in first if not c.get("통과")) / len(first))
        if last:
            out[f"[검수] {ko} 실패율(최종)"] = _r3(sum(1 for c in last if not c.get("통과")) / len(last))
    return out


def _stage_check(lab):
    return "장면 손톱 다시 그리기 (Image-2)" if str(lab).startswith("scene-fix:") else None


def run_step(label, model, seconds=None, quality="", size="", tokens_in=None, tokens_out=None, usd=None):
    rb = _RUN_BIND.get(threading.get_ident())
    if rb:
        rb[0].step(rb[1], _stage_name(label, model), model, seconds, quality, size, tokens_in, tokens_out, usd)


def _r3(v):
    return None if v is None else round(float(v), 3)


class RunReport:
    def __init__(self, meta, krw=0.0):
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.started = datetime.now()
        self.id = self.started.strftime("%Y%m%d_%H%M%S")
        self.meta, self.krw = dict(meta), float(krw or 0)
        self.steps, self.items = [], {}
        self.ev_detect, self.ev_crop, self.ev_finger = [], [], []      # 자동 평가 (luna 심사)
        self.ev_check = []                                             # 자동 검수 (후보 · 다시 그리기마다 손가락별)
        self.saved = True                                              # 엑셀로 저장하는 보고서 (서빙 BannerJob 은 False)

    def add_checks(self, i, rows, **fields):
        with self.lock:
            self.ev_check.extend({"세트": i + 1, **r} for r in rows)
        if fields:
            self.item(i, **fields)

    def add_detect(self, photo, res):
        if res:
            with self.lock:
                p, r, f = prf(res["tp"], res["fp"], res["fn"])
                self.ev_detect.append({"사진": photo, "찍은 점(찾은 팁)": res["markers"], "luna가 센 팁": res["real"],
                                       "맞게 찾음(TP)": res["tp"], "엉뚱하게 찾음(FP)": res["fp"],
                                       "놓침(FN)": res["fn"], "정밀도": _r3(p), "재현율": _r3(r), "F1": _r3(f),
                                       "luna 메모": res["notes"]})

    def add_crops(self, i, res):
        if res:
            with self.lock:
                for c in res:
                    self.ev_crop.append({"세트": i + 1, "팁": c["tip"], "상자 IoU": _r3(c["iou"]),
                                         "Dice": _r3(c["dice"]), "잘림": c["cut_off"], "옆 팁 섞임": c["other_tip"]})
            ious = [c["iou"] for c in res if c["iou"] is not None]
            self.item(i, **{"오리기 IoU 평균": _r3(sum(ious) / len(ious)) if ious else None,
                            "잘린 팁 수": sum(1 for c in res if c["cut_off"])})

    def add_fingers(self, i, seen, n_tips):
        if not seen:
            return
        names = ["thumb", "index", "middle", "ring", "little"]
        ko = ["엄지", "검지", "중지", "약지", "새끼"]
        pairs = []
        with self.lock:
            for k, nm in enumerate(names[:n_tips]):
                g = seen_tip(seen, nm, k + 1)            # 같은 디자인 팁이 여럿이면 맞는 번호로
                self.ev_finger.append({"세트": i + 1, "손가락": ko[k], "넣어야 할 팁": k + 1,
                                       "luna가 본 팁": g if g else "판단 안 함",
                                       "맞음": ("" if not g else g == k + 1)})
                pairs.append((k + 1, g))
        acc, _, mf1 = finger_f1(pairs)
        self.item(i, **{"손가락 배정 정확도": _r3(acc)})

    def eval_summary(self):
        tp = sum(d["맞게 찾음(TP)"] for d in self.ev_detect)
        fp = sum(d["엉뚱하게 찾음(FP)"] for d in self.ev_detect)
        fn = sum(d["놓침(FN)"] for d in self.ev_detect)
        p, r, f = prf(tp, fp, fn) if self.ev_detect else (None, None, None)
        ious = [c["상자 IoU"] for c in self.ev_crop if c["상자 IoU"] is not None]
        dices = [c["Dice"] for c in self.ev_crop if c["Dice"] is not None]
        pairs = [(e["넣어야 할 팁"], e["luna가 본 팁"] if isinstance(e["luna가 본 팁"], int) else 0) for e in self.ev_finger]
        acc, per, mf1 = finger_f1(pairs)
        out = {"[평가] 팁 찾기 정밀도": _r3(p), "[평가] 팁 찾기 재현율": _r3(r), "[평가] 팁 찾기 F1": _r3(f),
               "[평가] 팁 오리기 IoU 평균": _r3(sum(ious) / len(ious)) if ious else None,
               "[평가] 팁 오리기 Dice 평균": _r3(sum(dices) / len(dices)) if dices else None,
               "[평가] 잘린 팁 수": sum(1 for c in self.ev_crop if c["잘림"] is True) if self.ev_crop else None,
               "[평가] 손가락 배정 정확도": _r3(acc)}
        if any(v is not None for v in out.values()):
            out["[평가] 정답 기준"] = "luna 심사 (사람 정답 아님)"
        return out

    def step(self, item, stage, model, seconds, quality, size, tin, tout, usd):
        with self.lock:
            self.steps.append({"시각": datetime.now().strftime("%H:%M:%S"),
                               "세트": "전체" if item is None else item + 1, "단계": stage, "모델": model,
                               "품질": quality or "", "크기": size or "",
                               "걸린 시간(초)": None if seconds is None else round(float(seconds), 1),
                               "입력 토큰": tin, "출력 토큰": tout,
                               "비용(USD)": None if usd is None else round(float(usd), 5),
                               "비용(원)": None if usd is None or not self.krw else round(float(usd) * self.krw, 1)})

    def item(self, i, **fields):
        with self.lock:
            self.items.setdefault(i, {"세트": i + 1}).update(fields)

    # ------------------------------------------------------------------ 저장
    REPORT_SETTING_KEYS = ("장면 원본 비율(original_ratio)", "자연스러움 레벨(natural_level)",
                           "동그란 사진 원본 비율(guide_original_ratio)", "동그란 사진 자연스러움(guide_natural_level)")   # 세트별 결과에도 넣는 설정

    def rows(self):
        steps = list(self.steps)
        items = []
        for i in sorted(self.items):
            it = dict(self.items[i])
            for k in self.REPORT_SETTING_KEYS:          # 실험 때의 설정 -> 세트마다 (누적 시트에서 비교하기 쉽게)
                if k in self.meta:
                    it.setdefault(k, self.meta[k])
            mine = [s for s in steps if s["세트"] == i + 1]
            usd = sum(s["비용(USD)"] or 0 for s in mine)
            it["luna 호출"] = sum(1 for s in mine if "luna" in s["단계"])
            it["Image-2 호출"] = sum(1 for s in mine if "Image-2" in s["단계"])
            it["세트 비용(USD)"] = round(usd, 5)
            it["세트 비용(원)"] = round(usd * self.krw, 1) if self.krw else None
            it["총 걸린 시간(초)"] = round((it.get("팁 나누기 · 확인 시간(초)") or 0) + (it.get("생성 시간(초)") or 0), 1)
            order = ["세트", "원본 사진", "세트 설명", "고른 레퍼런스", "레퍼런스 고른 방법", "동그란 사진 레퍼런스", "상태",
                     "총 걸린 시간(초)", "팁 나누기 · 확인 시간(초)", "생성 시간(초)", "luna 호출", "Image-2 호출",
                     "세트 비용(USD)", "세트 비용(원)", "자동 검수", "후보 수", "고른 후보", "다시 그리기",
                     "실패 손가락(최종)", "색 차이 ΔE(최종)", "오리기 IoU 평균", "잘린 팁 수", "손가락 배정 정확도",
                     "장면 원본 비율(original_ratio)", "자연스러움 레벨(natural_level)",
                     "동그란 사진 원본 비율(guide_original_ratio)", "동그란 사진 자연스러움(guide_natural_level)"]
            items.append({**{k: it[k] for k in order if k in it}, **{k: v for k, v in it.items() if k not in order}})
        total = sum(s["비용(USD)"] or 0 for s in steps)
        summary = {"실험 번호": self.id, "시작": self.started.strftime("%Y-%m-%d %H:%M:%S"),
                   **self.meta,
                   "총 걸린 시간(초)": round(time.time() - self.t0, 1),
                   "세트 수": len(items),
                   "완료": sum(1 for it in items if it.get("상태") == "완료"),
                   "실패": sum(1 for it in items if str(it.get("상태", "")).startswith("실패")),
                   "luna 호출": sum(1 for s in steps if "luna" in s["단계"]),
                   "Image-2 호출": sum(1 for s in steps if "Image-2" in s["단계"]),
                   "총 비용(USD)": round(total, 5),
                   "총 비용(원)": round(total * self.krw, 1) if self.krw else None,
                   **self.eval_summary(), **check_metrics(items, self.ev_check)}
        agg = {}
        for s in steps:
            a = agg.setdefault(s["단계"], {"단계": s["단계"], "호출 수": 0, "시간 합계(초)": 0.0, "비용 합계(USD)": 0.0})
            a["호출 수"] += 1
            a["시간 합계(초)"] += s["걸린 시간(초)"] or 0
            a["비용 합계(USD)"] += s["비용(USD)"] or 0
        for a in agg.values():
            a["평균 시간(초)"] = round(a["시간 합계(초)"] / a["호출 수"], 1)
            a["평균 비용(USD)"] = round(a["비용 합계(USD)"] / a["호출 수"], 5)
            a["시간 합계(초)"] = round(a["시간 합계(초)"], 1)
            a["비용 합계(USD)"] = round(a["비용 합계(USD)"], 5)
            a["비용 합계(원)"] = round(a["비용 합계(USD)"] * self.krw, 1) if self.krw else None
        return summary, items, steps, list(agg.values())

    def share(self):
        """Langfuse 로 숫자만 보내요 (키가 있을 때만). 엑셀 저장(save)과 따로라 서빙 API 로 돌린 생성도 기록돼요."""
        if tracing_on():
            summary, items, steps, _ = self.rows()
            share_run(self.id, summary, items, steps)

    def save(self):
        """reports/ 에 이번 실험 엑셀 + 누적 엑셀. 실패해도 생성 결과에는 영향 없어요."""
        try:
            os.makedirs(REPORT_DIR, exist_ok=True)
            summary, items, steps, agg = self.rows()
            path = os.path.join(REPORT_DIR, f"실험보고서_{self.id}.xlsx")
            write_xlsx(path, [("요약", [{"항목": k, "값": v} for k, v in summary.items()]),
                              ("세트별 결과", items), ("단계별 비용·시간", steps), ("단계 합계", agg),
                              ("평가-팁 찾기", self.ev_detect), ("평가-팁 오리기", self.ev_crop),
                              ("평가-손가락 배정", self.ev_finger), ("검수-손가락", self.ev_check)])
            with open(REPORT_RUNS, "a", encoding="utf-8") as f:
                f.write(json.dumps({"summary": summary, "items": items, "steps": steps, "ev_detect": self.ev_detect,
                                    "ev_crop": self.ev_crop, "ev_finger": self.ev_finger,
                                    "ev_check": self.ev_check}, ensure_ascii=False,
                                   default=str) + "\n")
            print(f"  실험 보고서 저장: reports/{os.path.basename(path)}")
            self.save_total()
        except Exception as e:
            print(f"  ! 실험 보고서를 저장하지 못했어요: {type(e).__name__}: {e}")

    @staticmethod
    def total_eval(runs):
        """모든 실험을 합친 평가 지표 1줄."""
        det = [x for r in runs for x in r.get("ev_detect", [])]
        crop = [x for r in runs for x in r.get("ev_crop", [])]
        fin = [x for r in runs for x in r.get("ev_finger", [])]
        tp = sum(d.get("맞게 찾음(TP)", 0) for d in det)
        fp = sum(d.get("엉뚱하게 찾음(FP)", 0) for d in det)
        fn = sum(d.get("놓침(FN)", 0) for d in det)
        p, r_, f = prf(tp, fp, fn) if det else (None, None, None)
        ious = [c["상자 IoU"] for c in crop if c.get("상자 IoU") is not None]
        dices = [c["Dice"] for c in crop if c.get("Dice") is not None]
        acc, per, mf1 = finger_f1([(e["넣어야 할 팁"], e["luna가 본 팁"] if isinstance(e["luna가 본 팁"], int) else 0)
                                   for e in fin])
        return {"실험 수": len(runs), "평가한 사진": len(det), "팁 찾기 정밀도": _r3(p), "팁 찾기 재현율": _r3(r_),
                "팁 찾기 F1": _r3(f), "평가한 팁(오리기)": len(crop),
                "팁 오리기 IoU 평균": _r3(sum(ious) / len(ious)) if ious else None,
                "팁 오리기 Dice 평균": _r3(sum(dices) / len(dices)) if dices else None,
                "평가한 손가락": sum(1 for e in fin if isinstance(e["luna가 본 팁"], int)),
                "손가락 배정 정확도": _r3(acc),
                "정답 기준": "luna 심사 (사람 정답 아님)"}

    @staticmethod
    def save_total():
        runs = []
        with open(REPORT_RUNS, encoding="utf-8") as f:
            for line in f:
                try:
                    runs.append(json.loads(line))
                except Exception:
                    pass
        tag = lambda r, rows: [{"실험 번호": r["summary"].get("실험 번호"), **x} for x in rows]
        path = os.path.join(REPORT_DIR, "실험보고서_누적.xlsx")
        try:
            write_xlsx(path, [("실험 목록", [r["summary"] for r in runs]),
                              ("세트별 결과", [x for r in runs for x in tag(r, r.get("items", []))]),
                              ("단계별 비용·시간", [x for r in runs for x in tag(r, r.get("steps", []))]),
                              ("평가-팁 찾기", [x for r in runs for x in tag(r, r.get("ev_detect", []))]),
                              ("평가-팁 오리기", [x for r in runs for x in tag(r, r.get("ev_crop", []))]),
                              ("평가-손가락 배정", [x for r in runs for x in tag(r, r.get("ev_finger", []))]),
                              ("평가 누적", [RunReport.total_eval(runs)]),
                              ("검수-손가락", [x for r in runs for x in tag(r, r.get("ev_check", []))]),
                              ("검수 누적", [{"실험 수": len(runs), **check_metrics(
                                  [x for r in runs for x in r.get("items", [])],
                                  [x for r in runs for x in r.get("ev_check", [])])}])])
        except PermissionError:
            print("  ! 실험보고서_누적.xlsx 가 엑셀에서 열려 있어 새로 쓰지 못했어요 (이번 실험 파일은 저장됐어요)")


def _xl_col(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _xl_cell(ref, v, style=0):
    from xml.sax.saxutils import escape
    st = f' s="{style}"' if style else ""
    if v is None or v == "":
        return f'<c r="{ref}"{st}/>'
    if isinstance(v, bool):
        v = "예" if v else "아니요"
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{st}><v>{v}</v></c>'
    t = escape(str(v)).replace("\n", "&#10;")
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{t}</t></is></c>'


def _xl_sheet(rows):
    """[dict 행] -> 시트 XML (첫 줄 = 굵은 제목, 첫 줄 고정)"""
    heads = list(dict.fromkeys(k for r in rows for k in r))
    widths = [max([len(str(h))] + [len(str(r.get(h, "") or "")) for r in rows]) for h in heads]
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{min(60, max(8, w * 1.6 + 2)):.1f}" customWidth="1"/>'
                   for i, w in enumerate(widths))
    out = ['<row r="1">' + "".join(_xl_cell(f"{_xl_col(i)}1", h, 1) for i, h in enumerate(heads)) + "</row>"]
    for n, r in enumerate(rows, start=2):
        out.append(f'<row r="{n}">' + "".join(_xl_cell(f"{_xl_col(i)}{n}", r.get(h)) for i, h in enumerate(heads)) + "</row>")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>'
            + (f"<cols>{cols}</cols>" if cols else "") + "<sheetData>" + "".join(out) + "</sheetData></worksheet>")


def write_xlsx(path, sheets):
    """[(시트 이름, [dict 행])] -> .xlsx (외부 패키지 없이). 첫 줄 = 굵은 제목, 숫자는 숫자 칸, 첫 줄 고정."""
    import zipfile
    from xml.sax.saxutils import escape
    xml_sheets = [_xl_sheet(rows) for _, rows in sheets]
    names = [escape(n[:31]) for n, _ in sheets]
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(len(sheets))) + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{n}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                             for i in range(len(sheets)))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   "</Relationships>")
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font>'
                   '<font><b/><sz val="11"/><name val="맑은 고딕"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FFF3E8EE"/><bgColor indexed="64"/></patternFill></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
                   "</styleSheet>")
        for i, x in enumerate(xml_sheets):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", x)
    os.replace(tmp, path)

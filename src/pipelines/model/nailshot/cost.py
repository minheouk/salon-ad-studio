"""토큰 · 비용 기록 (logs/nailshot_usage_log.csv)."""
import csv
import json
import os
import threading
from datetime import datetime

from nailshot.config import PRICES_FILE, USAGE_LOG
from nailshot.report import run_step


# ----------------------------------------------------------------------------------------------
# 비용 계산 / 기록
# ----------------------------------------------------------------------------------------------
def _f(obj, name, default=None):
    """OpenAI 응답 값 읽기. SDK 가 모르는 항목은 dict 로 오기도 해서 둘 다 받아요."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        v = obj.get(name, default)
    else:
        v = getattr(obj, name, default)
    return default if v is None else v


LOG_FIELDS = ["time", "hand", "model", "quality", "complexity", "size", "seconds",
              "text_in", "image_in", "text_out", "image_out", "total_tokens", "image_usd",
              "analysis_model", "analysis_in", "analysis_out", "analysis_usd", "usd", "krw"]


class CostTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.reload_prices()
        self.today = {"date": "", "count": 0, "usd": 0.0}
        self.total = {"count": 0, "usd": 0.0}
        today = datetime.now().strftime("%Y-%m-%d")
        self.today["date"] = today
        self._load_totals(today)

    @staticmethod
    def _keep_old_log():
        """예전 형식(열이 다름)이면 이름을 바꿔 보관하고 새로 시작 -> 보관한 파일 목록"""
        if not os.path.isfile(USAGE_LOG):
            return []
        try:
            with open(USAGE_LOG, encoding="utf-8-sig", newline="") as f:
                header = next(csv.reader(f), [])
            if header == LOG_FIELDS:
                return []
            old = USAGE_LOG.replace(".csv", datetime.now().strftime("_old_%Y%m%d_%H%M%S.csv"))
            os.replace(USAGE_LOG, old)
            print(f"usage_log.csv 형식이 바뀌어 예전 기록은 {os.path.basename(old)} 로 보관했어요 (누적에는 포함)")
            return [old]
        except Exception:
            return []

    def _load_totals(self, today):
        os.makedirs(os.path.dirname(USAGE_LOG), exist_ok=True)
        for path in self._keep_old_log() + [USAGE_LOG]:   # 껐다 켜도 누적이 이어지게
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        usd = float(row.get("usd") or 0)
                        self.total["count"] += 1
                        self.total["usd"] += usd
                        if (row.get("time") or "").startswith(today):
                            self.today["count"] += 1
                            self.today["usd"] += usd
            except Exception as e:
                print("usage_log.csv 를 읽지 못했어요 (새로 기록해요):", e)

    def reload_prices(self):
        try:
            with open(PRICES_FILE, encoding="utf-8") as f:
                p = json.load(f)
            self.prices, self.krw = p.get("models", {}), float(p.get("usd_krw", 0) or 0)
            self.text_prices = p.get("text_models", {})
        except Exception as e:
            print("prices.json 을 읽지 못해서 비용은 토큰만 보여 줘요:", e)
            self.prices, self.krw, self.text_prices = {}, 0.0, {}

    @staticmethod
    def _lookup(table, model):
        if model in table:
            return table[model]
        keys = [k for k in table if model.startswith(k)]
        return table[max(keys, key=len)] if keys else None

    def price_for(self, model):
        return self._lookup(self.prices, model)

    def text_cost(self, usage, model):
        """디자인 인식(Responses API) 사용량 -> dict(토큰, usd)."""
        inp = int(_f(usage, "input_tokens", 0))
        out = int(_f(usage, "output_tokens", 0))
        cached = int(_f(_f(usage, "input_tokens_details"), "cached_tokens", 0))
        reasoning = int(_f(_f(usage, "output_tokens_details"), "reasoning_tokens", 0))
        p = self._lookup(self.text_prices, model)
        usd = None if p is None else ((inp - cached) * p["input"] + cached * p.get("cached_input", p["input"])
                                      + out * p["output"]) / 1_000_000
        return {"model": model, "input": inp, "cached": cached, "output": out, "reasoning": reasoning, "usd": usd}

    def image_cost(self, usage, model):
        """이미지 호출(images.edit) 사용량 -> (토큰 dict, usd 또는 None). 기록은 하지 않아요 (Langfuse 공유에도 써요)."""
        t = {"text_in": 0, "image_in": 0, "text_out": 0, "image_out": 0, "total_tokens": 0}
        if usage is not None:
            ind = _f(usage, "input_tokens_details")
            outd = _f(usage, "output_tokens_details")
            if ind:
                t["text_in"], t["image_in"] = int(_f(ind, "text_tokens", 0)), int(_f(ind, "image_tokens", 0))
            else:
                t["image_in"] = int(_f(usage, "input_tokens", 0))
            if outd:
                t["text_out"], t["image_out"] = int(_f(outd, "text_tokens", 0)), int(_f(outd, "image_tokens", 0))
            else:
                t["image_out"] = int(_f(usage, "output_tokens", 0))
            t["total_tokens"] = int(_f(usage, "total_tokens", 0)) or sum(t.values())
        p = self.price_for(model)
        image_usd = None
        if p and usage is not None:
            image_usd = (t["text_in"] * p.get("text_in", 0) + t["image_in"] * p.get("image_in", 0)
                         + t["text_out"] * p.get("text_out", 0) + t["image_out"] * p.get("image_out", 0)) / 1_000_000
        return t, image_usd

    def record(self, usage, model, quality, complexity, size, seconds, hand, analysis=None):
        """usage(OpenAI 응답) -> 토큰/비용 dict. 기록하고 누적도 올려요."""
        t, image_usd = self.image_cost(usage, model)
        p = self.price_for(model)
        # 인식 비용은 인식할 때 따로 기록했어요. 여기서는 '이번 결과에 든 비용' 표시용으로만 더해요.
        an_usd = (analysis or {}).get("billed_usd")
        usd = image_usd
        with self.lock:
            today = datetime.now().strftime("%Y-%m-%d")
            if self.today["date"] != today:
                self.today = {"date": today, "count": 0, "usd": 0.0}
            self.today["count"] += 1; self.total["count"] += 1
            self.today["usd"] += usd or 0; self.total["usd"] += usd or 0
            row = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "hand": hand, "model": model,
                   "quality": quality, "complexity": complexity or "", "size": size, "seconds": round(seconds, 1),
                   **t, "image_usd": "" if image_usd is None else round(image_usd, 5),
                   "analysis_model": "", "analysis_in": "", "analysis_out": "", "analysis_usd": "",
                   "usd": "" if usd is None else round(usd, 5),
                   "krw": "" if usd is None or not self.krw else round(usd * self.krw, 1)}
            new = not os.path.isfile(USAGE_LOG)
            try:
                with open(USAGE_LOG, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
                    if new:
                        w.writeheader()
                    w.writerow(row)
            except PermissionError:
                print("  ! usage_log.csv 가 엑셀에서 열려 있어 기록하지 못했어요. 엑셀을 닫아 주세요.")
            run_step(hand, model, seconds, quality, size, t["text_in"] + t["image_in"], t["text_out"] + t["image_out"],
                     image_usd if usage is not None else (0.0 if model == "tip-paste" else None))
            shown = None if usd is None else usd + (an_usd or 0)      # 이번 결과 비용 = 생성 + (이 사진 첫 사용이면) 인식
            info = {**t, "model": model, "quality": quality, "complexity": complexity or "",
                    "usd": shown, "krw": shown * self.krw if shown is not None and self.krw else None,
                    "image_usd": image_usd, "analysis_usd": an_usd if analysis else None,
                    "priced": p is not None, "today": self.summary()["today"]}
        return info

    def record_analysis_only(self, an, hand, label="(인식만, 생성 안 함)"):
        """인식만 하고 생성은 안 한 경우(네일 없는 사진 등)도 비용은 나가니 기록해요. 배너 계획서 비용도 여기로."""
        usd = an.get("usd")
        run_step(hand, an.get("model", ""), an.get("seconds"), an.get("reasoning_effort", ""), "", an.get("input"),
                 an.get("output"), usd)
        with self.lock:
            today = datetime.now().strftime("%Y-%m-%d")
            if self.today["date"] != today:
                self.today = {"date": today, "count": 0, "usd": 0.0}
            self.today["usd"] += usd or 0; self.total["usd"] += usd or 0
            row = {k: "" for k in LOG_FIELDS}
            row.update({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "hand": hand, "model": label,
                        "analysis_model": an.get("model", ""), "analysis_in": an.get("input", ""),
                        "analysis_out": an.get("output", ""), "analysis_usd": "" if usd is None else round(usd, 5),
                        "usd": "" if usd is None else round(usd, 5),
                        "krw": "" if usd is None or not self.krw else round(usd * self.krw, 1)})
            new = not os.path.isfile(USAGE_LOG)
            try:
                with open(USAGE_LOG, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
                    if new:
                        w.writeheader()
                    w.writerow(row)
            except PermissionError:
                print("  ! usage_log.csv 가 엑셀에서 열려 있어 기록하지 못했어요. 엑셀을 닫아 주세요.")

    def summary(self):
        k = self.krw
        def pack(d):
            return {"count": d["count"], "usd": round(d["usd"], 4), "krw": round(d["usd"] * k) if k else None}
        return {"today": pack(self.today), "total": pack(self.total), "usd_krw": k}


def fmt_cost(usd, krw):
    if usd is None:
        return "가격표에 없는 모델 (prices.json 에 추가하세요)"
    return f"${usd:.4f}" + (f" (약 {krw:,.0f}원)" if krw is not None else "")

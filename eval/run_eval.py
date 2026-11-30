"""评测：python eval/run_eval.py（需先建库；输出 eval/report.json 并打印四项指标）"""
import json, time, sys
sys.path.insert(0, ".")
from app.rag import answer

qs = json.load(open("eval/questions.json", encoding="utf-8"))
rows, hit, cite_ok, refuse_ok, lat = [], 0, 0, 0, []
for q in qs:
    t = time.time(); r = answer(q["question"]); dt = round(time.time() - t, 2); lat.append(dt)
    slugs = [s["url"].split("/")[-1].replace(".html", "") for s in r["sources"]]
    exp = (q.get("expected_slug") or "").removesuffix(".md") or None
    is_hit = (exp in slugs) if exp else None
    kw = q.get("keywords", [])
    kw_ok = sum(1 for k in kw if k in r["answer"]) >= max(1, len(kw) - 1) if kw else None
    refused = len(r["sources"]) == 0
    if exp: hit += bool(is_hit); cite_ok += bool(kw_ok)
    else: refuse_ok += bool(refused)
    rows.append({"q": q["question"], "expected": exp, "got": slugs, "hit": is_hit, "kw_ok": kw_ok, "refused": refused, "latency_s": dt, "answer": r["answer"][:300]})
    print(q["question"][:30], "hit=", is_hit, "refused=", refused, dt)
n_in = sum(1 for q in qs if q.get("expected_slug")); n_out = len(qs) - n_in
summary = {"recall_at_4": f"{hit}/{n_in}", "keyword_pass": f"{cite_ok}/{n_in}", "refusal": f"{refuse_ok}/{n_out}", "avg_latency_s": round(sum(lat) / len(lat), 2)}
print(summary)
json.dump({"summary": summary, "rows": rows}, open("eval/report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

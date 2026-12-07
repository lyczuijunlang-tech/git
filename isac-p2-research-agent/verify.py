"""Evaluate the deployed API against manually located Li author-manuscript pages."""
import json
import sys
from urllib.request import Request, urlopen

CASES = [
    ("system architecture", 3), ("signal model transmit precoding", 3),
    ("What are the resource constraints?", 4), ("resources and constraints", 4),
    ("performance metrics", 4), ("observation model", 5),
    ("检测的 observation model", 5), ("tracking parameters", 6),
    ("vehicle-level resource allocation tracking", 6), ("tracking procedure", 7),
    ("optimization problem tracking", 7), ("system-level resource allocation", 8),
    ("implementation feasibility and complexity analysis", 9), ("实现复杂度 complexity analysis", 9),
    ("system level evaluation", 11), ("system level evaluation 系统评估", 11),
    ("无线 V2V 同时支持什么？", 1), ("prescribed false-alarm probability", 1),
    ("网络层带宽价格 bandwidth price", 1), ("algorithm conclusion", 13),
]

def call(base, question, **options):
    req = Request(base + "/api/research", json.dumps({"question": question, **options}).encode(),
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=60) as response:
        return json.load(response)

if __name__ == "__main__":
    base, paper = sys.argv[1:3]
    compound = call(base, "Li 与 P2 分别优化什么？对照 Fig. 8(a) 能否证明跟踪更准？", paper=paper)
    audit = compound["audits"]["8a"]
    assert audit["cycles"] == 401 and abs(audit["relative_reduction_pct"]-5.9119) < .001
    assert len(compound["comparison"]) == 7 and "RMSE" in compound["conclusion"]
    sample = call(base, "Fig. 8(a)", demo=True, start=1, end=1)["audits"]["8a"]
    assert sample["cycles"] == 1 and sample["mean_ttc_wcrb"] == .9
    assert "缺少" in call(base,"五方案 Fig. 8(a)")["audits"]["版本"]["message"]
    for subfigure in ("b", "c"):
        assert set(call(base, f"Fig. 8({subfigure})")["audits"]) == {f"8{subfigure}"}
    assert set(call(base, "图 8")["audits"]) == {"图号"}
    assert set(call(base, "请复算实验", mode="audit")["audits"]) == {"图号"}
    assert len(call(base,"Fig. 7")["audits"]["7"]["scenarios"]) == 3
    summary = {}
    for method in ("keyword","hybrid"):
        misses, pages_checked = [], 0
        for question, page in CASES:
            response = call(base, question, paper=paper, method=method)
            pages = [e["page"] for e in response["evidence"].values()]
            pages_checked += sum(1 <= p <= 15 for p in pages)
            if page not in pages:
                misses.append({"question":question,"expected_page":page,"returned":pages})
        summary[method] = {"top5_hits": len(CASES)-len(misses), "cases":len(CASES),
                           "valid_page_references":pages_checked,"misses":misses}
    print(json.dumps(summary, ensure_ascii=False, indent=2))

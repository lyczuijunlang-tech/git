"""Exercise two locally deployed workflows with user-provided open PDFs."""
import argparse
import base64
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen


BASE = "http://127.0.0.1:8790"
BRISC = {"doi": "10.1145/3831662.3844168", "title": "BRISC: A Dataset of Channel Measurements at 5 GHz With a Reflective Intelligent Surface", "year": 2026}
POWER = {"doi": "10.1109/mic.2024.3376772", "title": "Open Experimental Measurements of Sub-6GHz Reconfigurable Intelligent Surfaces", "year": 2024}
LI = {"doi": "10.1109/tvt.2026.3698251", "title": "Distributed ISAC Resource Allocation for V2V Detection and Tracking", "year": 2026}


def post(route, payload):
    req = Request(BASE + "/api/" + route, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urlopen(req, timeout=155) as response:
        return json.load(response)


def direction(idea):
    existing = next((item for item in post("directions",{"action":"list"})["items"] if item["idea"] == idea), None)
    return post("directions",{"action":"get","id":existing["id"]}) if existing else post("directions",{"action":"create","idea":idea})


def attach(topic, paper, path):
    saved = post("directions",{"action":"save_paper","id":topic,"paper":paper})
    data = {"action":"upload","id":topic,"doi":paper["doi"],"name":path.name,
            "content":base64.b64encode(path.read_bytes()).decode(),"title":paper["title"]}
    state = post("directions",data)
    duplicate = post("directions",data)
    assert duplicate["revision"] == state["revision"]
    assert len([p for p in state["papers"] if p["doi"] == paper["doi"]]) == 1
    item = next(p for p in state["papers"] if p["doi"] == paper["doi"])
    link = item["file"]["url"]
    with urlopen(BASE + link, timeout=15) as response:
        assert response.headers.get_content_type() == "application/pdf" and response.read(5) == b"%PDF-"
    return state


def run_plan(workspace,note):
    return post("plan",{"id":workspace["id"],"revision":workspace["revision"],"note":note})


def ris_report(path,workspace):
    report = workspace["report"]
    lines = ["# 场景 A · RIS 公开实测数据与一周验证计划",workspace["idea"],f"## 计划版本 {workspace['revision']}",
             "### 长期条件", *["- "+x for x in report["constraints"]],"### 检索",
             *["- "+x for x in report["search"]["queries"]],f"- 出版年份 {report['search']['years']}",
             f"- Crossref 本轮返回 {len(report['search']['papers'])} 条书目",
             "### 证据后计划", *["- "+x for x in report["plan"]["steps"]],
             "### 本轮变化", *["- "+x for x in report["changes"]]]
    for paper in report["review"]:
        if paper["doi"] not in (BRISC["doi"],POWER["doi"]):
            continue
        lines.append("### " + paper["title"])
        for name, check in paper["checks"].items():
            evidence = report["evidence"].get(check.get("ref"), {})
            link = check.get("url") or evidence.get("url")
            page = evidence.get("page")
            lines.append(f"- {name} · {check['status']} · {check['detail']}" +
                         (f" · PDF 第 {page} 页" if page else "") +
                         (f" · [{check.get('ref','来源')}]({BASE + link if link.startswith('/') else link})" if link else ""))
            if check.get("sample"):
                sample = check["sample"]
                lines.append(f"  - [已核验的样本地址]({sample['url']})")
    lines += ["### 未决问题", *["- "+x for x in report.get("open_questions",[])]]
    path.write_text("\n\n".join(lines)+"\n",encoding="utf-8")


def references(topic):
    gold = [
        (BRISC, "BRISC 80 MHz OFDM CSI", 2, r"80\s*MHz"),
        (BRISC, "BRISC nine transmitter positions geometry", 3, r"(?i)positions?"),
        (POWER, "Rossanese receiver writes RSRP", 5, r"RSRP"),
        (POWER, "RIS power dataset sample fields table", 7, r"(?i)power|RSRP"),
    ]
    metrics = {}
    for method in ("keyword","hybrid"):
        hits = support = 0
        for paper, q, page, anchor in gold:
            result = post("research",{"direction":topic,"doi":paper["doi"],"question":q,"method":method})
            pages = [piece for piece in result["evidence"].values() if piece["page"] == page]
            hits += bool(pages)
            support += any(re.search(anchor,piece["text"]) for piece in pages)
        metrics[method] = {"top5_gold_page":hits,"anchored_snippet":support,"questions":len(gold)}
    return metrics


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for arg in ("brisc","power","li","out"):
        cli.add_argument("--"+arg,type=Path,required=True)
    args = cli.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    ris = direction("RIS 演示 · 有限校准位置下的 RIS 宽带信道预测。我没有硬件，只能使用公开实测数据。")
    initial = run_plan(ris,"先检索有限位置宽带信道预测和公开实测 CSI。")
    assert initial["report"]["search"]["papers"], initial["report"]["issues"]
    found = {paper["doi"]:paper for paper in initial["report"]["search"]["papers"]}
    if not {BRISC["doi"],POWER["doi"]} <= set(found):
        selected = run_plan(initial,f"继续找这两篇候选。“{BRISC['title']}”“{POWER['title']}”")
        found.update((paper["doi"],paper) for paper in selected["report"]["search"]["papers"])
    assert {BRISC["doi"],POWER["doi"]} <= set(found), "Target papers were not found by Crossref"
    ris = attach(ris["id"],found.get(BRISC["doi"],BRISC),args.brisc)
    ris = attach(ris["id"],found.get(POWER["doi"],POWER),args.power)
    revised = run_plan(ris,"只看近三年，给我一个一周内可执行的验证方案。")
    report = revised["report"]
    assert report["search"]["years"][1]-report["search"]["years"][0] == 2 and len(revised["constraints"]) >= 3
    assert any(record["tool"] == "围绕缺项补检正文" for record in report["trace"])
    review = {paper["doi"]:paper["checks"] for paper in report["review"] if paper["fulltext"]}
    for doi in (BRISC["doi"],POWER["doi"]):
        assert review[doi]["measurement"].get("ref"), review[doi]["measurement"]
    ris_report(args.out/"RIS-场景A.md",revised)
    quality = references(ris["id"])
    p2 = direction("车载 ISAC P2 · 本地阶段版实验复算与 Li 文献对照")
    assert not any(p["doi"] == BRISC["doi"] for p in p2["papers"])
    p2 = attach(p2["id"],LI,args.li)
    q = "Li 等人的分层资源分配和我的 P2 分别优化什么？Fig. 8(a) 的 5.91% 能证明跟踪更准吗？"
    p2_result = post("research",{"direction":p2["id"],"doi":LI["doi"],"question":q})
    audit = p2_result["audits"]["8a"]
    assert audit["cycles"] == 401 and abs(audit["relative_reduction_pct"]-5.9119)<.0001
    fields = {item["field"]:item for item in p2_result["comparison"]}
    for field,page in (("优化变量",7),("目标函数",7),("约束",5)):
        ref = p2_result["evidence"][fields[field]["paper_ref"]]
        assert ref["page"] == page and ref.get("locator"), (field,ref)
    fig7 = post("research",{"question":"Fig. 7"})["audits"]["7"]
    assert len(fig7["scenarios"]) == 3 and all(row["ao_steps"] == 140 for row in fig7["scenarios"])
    (args.out/"P2-场景B.md").write_text(p2_result["markdown"],encoding="utf-8")
    print(json.dumps({"crossref_results":len(found),"collected_from_search":sorted({BRISC["doi"],POWER["doi"]} & set(found)),
                      "ris_id":ris["id"],"p2_id":p2["id"],"years":report["search"]["years"],"checks":review,
                      "independent_retrieval":quality,"cycles":audit["cycles"],"reduction":audit["relative_reduction_pct"],
                      "fig7":len(fig7["scenarios"])},ensure_ascii=False,indent=2))

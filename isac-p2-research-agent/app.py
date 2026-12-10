import base64
import hashlib
import io
import json
import os
import re
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from langchain_core.documents import Document
from langgraph.graph import START, END, StateGraph
from pypdf import PdfReader
from typing import TypedDict
from evidence import audit_fig7, audit_fig8, load_cards, pdf_title, rank, tokens
from discovery import DiscoveryError, model_ids
from directions import direction_documents, paper_pdf, workspaces
from expert import review as expert_review
from p2_evidence import LI_ACCEPTED_SHA256, li_body_fields, project_evidences
from planning import plan

DATA = Path(os.environ.get("INDEX_DIR", "/index"))
P2 = Path(os.environ.get("P2_DIR", "/p2"))
VERSION = "p2-stage-40s-v1"
LI_TITLE = "distributed isac resource allocation for v2v detection and tracking"
LI_ABSTRACT = {
    "场景": "分布式 V2V 通信、未联网车辆检测及联网车辆跟踪。",
    "优化变量": "分布式联合分配功率和带宽。",
    "约束": "未联网车辆检测采用给定虚警概率。",
    "求解方法": "车辆侧先处理检测，再使用 BCD 分配跟踪资源；网络侧以带宽价格协调。",
    "评价指标": "跟踪使用基于 EKF 的后验 CRB。",
}
FIELDS = {
    "场景": ("vehicular v2v scenarios network 车载", "SUMO 单 ego 与四个目标", 225),
    "优化变量": ("power bandwidth optimization allocation 功率 带宽", "P2 优化总感知时间 Ts 与功率 Ps，P1 优化目标驻留时间", 652),
    "目标函数": ("minimize objective optimization tracking PCRB", "使用可行候选的 P1 加权 CRB 值评价 P2", 652),
    "约束": ("constraint detection false alarm rate bandwidth", "通信 QoS、能量、峰值功率约束", 601),
    "风险建模": ("time to collision TTC collision urgency", "距离除以径向闭合速度得到 TTC，权重按倒数归一化；全部无闭合目标时使用等权", 276),
    "求解方法": ("block coordinate descent BCD bisection bandwidth price", "交替优化 Ts、Ps，每个候选调用 P1", 773),
    "评价指标": ("posterior Cramér Rao PCRB EKF detection", "加权 CRB 是下界型指标，实际 RMSE 需估计结果", 540),
}


def database():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "papers.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS papers (id TEXT PRIMARY KEY, filename TEXT UNIQUE, metadata TEXT, pages TEXT, pdf BLOB)")
    return db


def papers():
    with database() as db:
        return [dict(id=i, **json.loads(m)) for i, m in db.execute("SELECT id,metadata FROM papers ORDER BY filename")]


def ingest(p):
    blob = base64.b64decode(p["pdf"], validate=True)
    if not blob.startswith(b"%PDF-"):
        raise ValueError("请选择 PDF 文件")
    digest = hashlib.sha256(blob).hexdigest()
    with database() as db:
        match = db.execute("SELECT metadata FROM papers WHERE id=?", (digest,)).fetchone()
        if match:
            return dict(id=digest, **json.loads(match[0]))
        try:
            reader = PdfReader(io.BytesIO(blob))
            pages = [" ".join((page.extract_text() or "").split()) for page in reader.pages]
            title = pdf_title(reader)
        except Exception as exc:
            raise DiscoveryError("PDF 无法读取，请检查加密状态或重新导出。") from exc
        if not any(pages):
            raise ValueError("该 PDF 没有可提取的文字，请先 OCR")
        meta = {k: str(p.get(k, "")).strip()[:500] for k in ("title", "authors", "year", "doi")}
        filename = Path(str(p["filename"])).name
        meta.update(title=meta["title"] or title or Path(filename).stem, pages=len(pages), scope="PDF 全文")
        db.execute("INSERT OR REPLACE INTO papers VALUES (?,?,?,?,?)",
                   (digest, filename, json.dumps(meta), json.dumps(pages), blob))
    return dict(id=digest, **meta)


def chunks(paper):
    with database() as db:
        rows = db.execute("SELECT id,metadata,pages FROM papers WHERE id=?", (paper,)) if paper else db.execute("SELECT id,metadata,pages FROM papers")
        docs = []
        for digest, metadata, pages in rows:
            for page, text in enumerate(json.loads(pages), 1):
                for offset in range(0, len(text), 1000):
                    docs.append(Document(page_content=text[max(0, offset-160):offset+1000], metadata={
                        "id": f"{digest[:16]}-{page}-{offset}", "title": json.loads(metadata)["title"],
                        "page": page, "url": f"/api/paper/{digest}#page={page}", "scope": "PDF 全文",
                    }))
    return docs


ALIASES = {"优化": "optimization resource allocation minimize", "功率": "power", "带宽": "bandwidth",
           "跟踪": "tracking", "下界": "bound pcrb crb", "约束": "constraint",
           "虚警": "false alarm", "分层": "hierarchical bcd", "感知": "sensing"}


def retrieve(query, docs, hybrid=True):
    cards = [dict(id=d.metadata["id"], title=d.metadata["title"], fields={"原文": d.page_content}, doc=d) for d in docs]
    exact = rank(query, cards, 20)
    if not hybrid:
        return [c["doc"] for c in exact[:5]]
    expanded = query + " " + " ".join(v for k,v in ALIASES.items() if k in query)
    wanted = tokens(expanded)
    vectors = [(c, tokens(c["doc"].page_content)) for c in cards]
    scores = [(len(wanted & terms) / max(1, len(wanted)*len(terms))**0.5, c) for c,terms in vectors]
    semantic = [c for score,c in sorted(scores, key=lambda x: -x[0]) if score][:20]
    merged = {}
    for channel in (exact, semantic):
        for i,c in enumerate(channel, 1):
            key = c["id"]
            merged[key] = (merged.get(key, (0,None))[0] + 1/(60+i), c["doc"])
    return [d for _,d in sorted(merged.values(), key=lambda x: -x[0])[:5]]


class State(TypedDict, total=False):
    request: dict
    result: dict


def research(state):
    p = state["request"]
    q = str(p.get("question", "")).strip()
    if not q:
        raise ValueError("请填写研究问题")
    direction = p.get("direction")
    identifier = p.get("doi") or p.get("paper_id")
    docs = direction_documents(direction,identifier) if direction else chunks(p.get("paper"))
    result = dict(version=VERSION, question=q, trace=["文献检索"], evidence={}, comparison=[], audits={})
    if p.get("mode") == "expert":
        if not direction:
            raise DiscoveryError("请先选择研究方向。")
        digest = p.get("digest")
        if digest:
            docs = [doc for doc in docs if doc.metadata.get("sha256") == digest]
        workspace = workspaces({"action":"get","id":direction})
        if not digest and not identifier:
            distinct = {doc.metadata["sha256"] for doc in docs}
            if len(distinct) > 1:
                raise DiscoveryError("请选择一篇论文或一份资料进行评阅。")
        result["expert"],result["evidence"] = expert_review(p,workspace,docs,q)
        result.update(version=workspace["field"],trace=["专业评阅","核对原文引用"],catalog=[],
                      conclusion=result["expert"]["method"])
        return {"result":result}
    def cite(doc):
        key = doc.metadata["id"]
        result["evidence"][key] = dict(doc.metadata, text=doc.page_content)
        return key
    for doc in retrieve(q, docs, p.get("method") != "keyword"):
        cite(doc)
    result["catalog"] = [{k:c[k] for k in ("title","source","scope")} for c in rank(q, load_cards(), 3)]
    comparing = any(x in q for x in ("对比","比较","对照","区别","分别","分层"))
    compare = p.get("mode") == "compare" or (comparing and (not direction or "p2" in q.casefold()))
    if compare:
        result["trace"].extend(["P2 模型定位", "逐字段补充检索"])
        li_page = next((d for d in docs if (d.metadata.get("sha256") == LI_ACCEPTED_SHA256 or
                        LI_ACCEPTED_SHA256 in (d.metadata.get("url") or "")) and LI_TITLE in d.metadata["title"].casefold()
                        and d.metadata["page"] == 1 and "false-alarm" in d.page_content.casefold()
                        and "bandwidth" in d.page_content.casefold() and "pcrb" in d.page_content.casefold()), None)
        project_docs = project_evidences(P2 / "实验/model.py", VERSION)
        body = li_body_fields(docs)
        for label,(query, conclusion, _) in FIELDS.items():
            project = cite(project_docs[label]) if label in project_docs else None
            if label in body:
                curated, evidence = body[label]
                paper = cite(evidence)
            else:
                hits = retrieve(query, docs)
                curated = LI_ABSTRACT.get(label) if li_page is not None and label not in ("优化变量","目标函数","约束") else None
                paper = cite(li_page) if curated else (cite(hits[0]) if hits and label != "风险建模" else None)
            result["comparison"].append(dict(field=label, project=conclusion if project else "当前材料未找到",
                project_ref=project, paper=curated or ("候选原文，需核对该字段" if paper else "当前材料未找到"),
                paper_ref=paper))
    if direction and comparing and not compare:
        groups = {}
        for doc in docs:
            if doc.metadata.get("kind") == "local_pdf":
                groups.setdefault(doc.metadata.get("sha256"), []).append(doc)
        result["literature"] = []
        for group in list(groups.values())[:8]:
            entries = []
            for label, (query, _, _) in FIELDS.items():
                hits = retrieve(query + " " + q, group)
                entries.append({"field": label, "ref": cite(hits[0]) if hits else None,
                                "status": "候选原文，待核实" if hits else "当前材料未找到"})
            result["literature"].append({"title":group[0].metadata["title"],"fields":entries})
    fig7 = bool(re.search(r"(?:fig\.?\s*|图\s*)7\b", q, re.I))
    fig8_matches = re.findall(r"(?:fig\.?\s*|图\s*)8\s*(?:[（(]\s*([a-z])\s*[）)]|([a-z])\b)?", q, re.I)
    subfigures = {(a or b).lower() for a, b in fig8_matches}
    fig8 = "a" in subfigures
    if fig7 or fig8_matches or p.get("mode") == "audit":
        result["trace"].append("CSV 实验核验")
        if re.search(r"五方案|5\s*方案|IPIR|正式版", q, re.I):
            result["audits"]["版本"] = {"message":"缺少所请求版本的 CSV，当前挂载为 40 s 两方案阶段版。"}
        else:
            folder = Path(__file__).parent / "demo" if p.get("demo") else P2 / "结果"
            if "" in subfigures or (not fig7 and not fig8_matches):
                result["audits"]["图号"] = {"message":"请明确选择 Fig. 7 或 Fig. 8(a)。"}
            for panel in sorted(subfigures - {"", "a"}):
                result["audits"][f"8{panel}"] = {"message":f"Fig. 8({panel}) 尚无对应的核验工具。"}
            for figure, run in (("7", audit_fig7), ("8a", lambda f: audit_fig8(f, int(p.get("start") or 0), int(p["end"]) if p.get("end") not in ("",None) else None))):
                if (figure=="7" and fig7) or (figure=="8a" and fig8):
                    try:
                        data = run(folder)
                        data.update(version="synthetic-demo" if p.get("demo") else VERSION, figure=figure,
                            sha256=hashlib.sha256((folder/data["source"]).read_bytes()).hexdigest())
                        if figure == "8a":
                            data["relative_reduction_formula"] = "100 × (mean_no_ttc_wcrb − mean_ttc_wcrb) / mean_no_ttc_wcrb"
                        result["audits"][figure] = data
                    except (OSError, ValueError, TypeError) as e:
                        result["audits"][figure] = {"message": str(e)}
    result["conclusion"] = ("Fig. 8(a) 比较的是平均 wCRB。实际跟踪 RMSE 需要估计结果和真值。" if "8a" in result["audits"]
                            else "请用原文候选片段核对符号、定义和适用范围。")
    return {"result":result}


def finalize(state):
    r = state["result"]
    for row in r["comparison"]:
        for key in ("project_ref","paper_ref"):
            if row[key] and row[key] not in r["evidence"]:
                raise ValueError("引用失效")
    for paper in r.get("literature",[]):
        for row in paper["fields"]:
            if row["ref"] and row["ref"] not in r["evidence"]:
                raise ValueError("引用失效")
    r["trace"].append("引用 ID 核对")
    report = [f"# ISAC P2 研究核验", f"版本 {r['version']}", r["question"], r["conclusion"]]
    report.extend(f"- {x['field']} · P2 {x['project']} [{x['project_ref'] or '—'}] · 论文 {x['paper']} [{x['paper_ref'] or '—'}]" for x in r["comparison"])
    if review := r.get("expert"):
        report[0] = "# 专业论文评阅"
        for item in review["topics"]:
            report.append(f"- {item['dimension']} · {item['recommendation']} " + " ".join(f"[{ref}]" for ref in item["refs"]))
        for item in review["observations"]:
            report.append(f"- {item['dimension']} · {item['judgment']} · {item['suggestion']} [{item['ref']}]")
        report += review["issues"]
    for paper in r.get("literature",[]):
        report.append(f"## {paper['title']}")
        report.extend(f"- {x['field']} · {x['status']} [{x['ref'] or '—'}]" for x in paper["fields"])
    report += ["## 实验核验", "```json", json.dumps(r["audits"],ensure_ascii=False,indent=2), "```", "## 证据"]
    for key, e in r["evidence"].items():
        report.append(f"- [{key}] {e['title']} {e.get('url','')}\n  {e['text']}")
    r["markdown"] = "\n\n".join(report)
    return {"result":r}


g = StateGraph(State)
g.add_node("research",research)
g.add_node("finalize",finalize)
g.add_edge(START,"research")
g.add_edge("research","finalize")
g.add_edge("finalize",END)
GRAPH = g.compile()


class Handler(BaseHTTPRequestHandler):
    def reply(self, obj, status=200, media="application/json"):
        body = obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",media)
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.reply({"status":"ready"})
        elif self.path == "/papers":
            self.reply(papers())
        elif re.fullmatch(r"/paper/[a-f0-9]{64}",self.path):
            with database() as db:
                row = db.execute("SELECT pdf FROM papers WHERE id=?", (self.path.rsplit("/",1)[1],)).fetchone()
            self.reply(row[0], media="application/pdf") if row else self.reply({"message":"文件不存在"},404)
        elif match := re.fullmatch(r"/directions/([a-f0-9]{32})/files/([a-f0-9]{64})",self.path):
            blob = paper_pdf(*match.groups())
            self.reply(blob, media="application/pdf") if blob else self.reply({"message":"文件不存在"},404)
        else:
            self.reply({"message":"接口不存在"},404)

    def do_POST(self):
        size = int(self.headers.get("Content-Length","0"))
        if not 0 < size <= 48*1024*1024:
            return self.reply({"message":"请求为空或过大"},413)
        try:
            p = json.loads(self.rfile.read(size))
            if self.path in ("/models", "/directions", "/plan"):
                try:
                    func = {"/models": model_ids, "/directions": workspaces, "/plan": plan}[self.path]
                    self.reply(func(p))
                except DiscoveryError as error:
                    self.reply({"message": str(error)}, 400)
                except Exception:
                    self.reply({"message": "模型或论文服务响应异常，请检查配置后重试。"}, 502)
            elif self.path == "/papers":
                self.reply(ingest(p))
            elif self.path == "/research":
                self.reply(GRAPH.invoke({"request":p})["result"])
            else:
                self.reply({"message":"接口不存在"},404)
        except (ValueError, KeyError, TypeError, OSError) as e:
            self.reply({"message":str(e)},400)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0",8000),Handler).serve_forever()

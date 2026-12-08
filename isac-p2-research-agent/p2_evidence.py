"""Body-level anchors for the verified Li manuscript and stage P2 snapshot."""

import ast
import hashlib
import re

from langchain_core.documents import Document


LI_ACCEPTED_SHA256 = "8b6869d68dd2a8128dfbf67ba17f62023f5753787b6c820aa3752006f5fd3531"
P2_MODEL_SHA256 = "b4030dd5c631435512a02bfffb29ed99db2bb1b868e436b8d511eb0625def771"

LI_BODY = {
    "优化变量": (
        7, "IV-C，式 (26a)–(26b)", ("decision variables", "(26a)"),
        "车辆侧跟踪子问题联合优化链路发射功率向量 pᵢ,ₙ 和链路带宽向量 bᵢ,ₙ。",
    ),
    "目标函数": (
        7, "IV-C，式 (26a)", ("sum of the traces", "(26a)"),
        "对每辆联网车辆，最小化它的全部跟踪链路的 PCRB 矩阵迹之和。",
    ),
    "约束": (
        5, "II-E，式 (10b)–(10h)", ("(10b)", "(10h)", "minimum detection reliability"),
        "功率和带宽受链路、车辆和系统层预算约束；每条通信链路须达到速率门限，未联网车辆检测须达到最低检测概率。",
    ),
}

PROJECT_SPANS = {
    "场景": ("select_four_targets", 37),
    "优化变量": ("CandidateEvaluator.evaluate", 28),
    "目标函数": ("CandidateEvaluator.evaluate", 28),
    "约束": ("constraint_margins", 30),
    "风险建模": ("compute_ttc_weights", 28),
    "求解方法": ("alternating_optimize_system", 95),
    "评价指标": ("solve_p1", 50),
}


def li_body_fields(docs):
    """Return only claims backed by matching body text from the pinned manuscript."""
    manuscript = re.compile(rf"(?:^|/){LI_ACCEPTED_SHA256}(?:#|$)", re.I)
    result = {}
    for index, (label, (page, locator, anchors, conclusion)) in enumerate(LI_BODY.items()):
        for doc in docs:
            meta = doc.metadata
            if meta.get("page") != page:
                continue
            digest = meta.get("sha256") or meta.get("digest")
            known = (
                digest == LI_ACCEPTED_SHA256
                or manuscript.search(meta.get("url") or "")
            )
            if not known:
                continue
            text = " ".join(doc.page_content.casefold().split())
            if all(anchor in text for anchor in anchors):
                # Each claim has a stable citation even when its span overlaps another claim.
                evidence = Document(
                    page_content=doc.page_content,
                    metadata=dict(meta, id=f"{meta['id']}-li-{page}-{index}",
                                  scope="同行评审作者接收稿正文", locator=locator),
                )
                result[label] = (f"{conclusion}（第 {page} 页，{locator}）", evidence)
                break
    return result


def project_evidences(model_path, version):
    """Locate the actual named functions behind the curated stage-model claims."""
    if not model_path.is_file():
        return {}
    raw = model_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != P2_MODEL_SHA256:
        return {}
    code = raw.decode("utf-8-sig")
    lines = code.splitlines()
    tree = ast.parse(code)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            functions.update(
                (f"{node.name}.{method.name}", method)
                for method in node.body if isinstance(method, ast.FunctionDef)
            )
    result = {}
    for label, (name, count) in PROJECT_SPANS.items():
        node = functions.get(name)
        if node is None:
            continue
        first = node.lineno
        last = min(node.end_lineno, first + count - 1)
        result[label] = Document(
            page_content="\n".join(lines[first - 1:last]),
            metadata={
                "id": f"p2-{first}",
                "title": f"实验/model.py:{first} · {name}",
                "scope": version,
                "path": "第三阶段P2最终版/实验/model.py",
                "locator": name,
                "lines": [first, last],
                "sha256": digest,
            },
        )
    return result

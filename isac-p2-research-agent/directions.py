from datetime import date
import base64
import hashlib
import io
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from discovery import DiscoveryError, credentials, request_json, search_works
from evidence import pdf_title, rank


@contextmanager
def db():
    folder = Path(os.environ.get("INDEX_DIR", "/index"))
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "directions.sqlite", timeout=10)) as conn, conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY, idea TEXT, revision INTEGER DEFAULT 0, last TEXT);
        CREATE TABLE IF NOT EXISTS files(topic TEXT,name TEXT,digest TEXT,pages TEXT,PRIMARY KEY(topic,name),UNIQUE(topic,digest));
        CREATE TABLE IF NOT EXISTS history(topic TEXT,revision INTEGER,note TEXT,report TEXT,PRIMARY KEY(topic,revision));
        CREATE TABLE IF NOT EXISTS collected_papers(
            topic TEXT,doi TEXT,metadata TEXT NOT NULL,PRIMARY KEY(topic,doi)
        );
        """)
        migrations = {
            "topics": {"constraints": "TEXT NOT NULL DEFAULT '[]'", "field": "TEXT NOT NULL DEFAULT '跨学科'"},
            "files": {"doi": "TEXT", "title": "TEXT", "scope": "TEXT", "pdf": "BLOB"},
        }
        if any(set(columns) - {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
               for table, columns in migrations.items()):
            conn.execute("BEGIN IMMEDIATE")
            for table, columns in migrations.items():
                existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                for column, definition in columns.items():
                    if column not in existing:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS active_paper_file ON files(topic,doi) WHERE doi IS NOT NULL")
            conn.commit()
        yield conn


def clean(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise DiscoveryError("输入为空或长度超过限制。")
    return value.strip()


def normalize_doi(value):
    if value in (None, ""):
        return None
    raw = clean(value, 500).casefold().strip()
    if raw.startswith("doi:"):
        raw = raw[4:].strip()
    if "://" in raw:
        url = urlsplit(raw)
        if url.scheme not in ("https", "http") or url.netloc not in ("doi.org", "dx.doi.org"):
            raise DiscoveryError("请输入 DOI 或 doi.org 链接。")
        raw = url.path.removeprefix("/")
    doi = unquote(raw).casefold()
    if not re.fullmatch(r"10\.\d{4,9}/[^\x00-\x20\x7f\s]+", doi):
        raise DiscoveryError("DOI 格式无效。")
    return doi


def normalize_paper_id(value):
    if isinstance(value,str):
        identifier = value.strip().casefold()
        if re.fullmatch(r"pmid:\d{1,12}|pmcid:pmc\d{1,12}",identifier):
            return identifier
    return normalize_doi(value)


def paper_metadata(p):
    if not isinstance(p,dict) or not (paper_id := normalize_paper_id(p.get("doi") or p.get("paper_id"))):
        raise DiscoveryError("收藏论文需要 DOI、PMID 或 PMCID。")
    doi = paper_id if paper_id.startswith("10.") else None
    if doi:
        url = "https://doi.org/" + quote(doi,safe="/")
    elif paper_id.startswith("pmid:"):
        url = "https://pubmed.ncbi.nlm.nih.gov/" + paper_id.split(":")[1] + "/"
    else:
        url = "https://europepmc.org/articles/" + paper_id.split(":")[1].upper()
    year = p.get("year")
    if year in (None, ""):
        year = None
    elif not re.fullmatch(r"[12]\d{3}", str(year)):
        raise DiscoveryError("出版年份格式无效。")
    else:
        year = int(year)
    oa_url = p.get("oa_url")
    if not isinstance(oa_url,str) or not re.fullmatch(r"https://europepmc\.org/articles/PMC\d+",oa_url):
        oa_url = None
    return {"doi": doi, "paper_id":paper_id, "title": clean(p.get("title"), 1500),
            "authors": clean(p["authors"], 2000) if p.get("authors") else "",
            "venue": clean(p["venue"], 500) if p.get("venue") else "", "year": year,
            "url":url,"oa_url":oa_url}


def file_detail(topic, name, digest, doi, title, scope, page_count, has_pdf):
    return {"name":name,"digest":digest,"paper_id":doi,"doi":doi if doi and doi.startswith("10.") else None,"title":title or name,
            "scope": scope or ("PDF 全文" if name.lower().endswith(".pdf") else "本地文本"),
            "pages": page_count, "url": f"/api/directions/{topic}/files/{digest}" if has_pdf else None}


def summary(conn, topic):
    row = conn.execute("SELECT idea,revision,last,constraints,field FROM topics WHERE id=?", (topic,)).fetchone()
    if not row:
        raise DiscoveryError("研究方向不存在。")
    files = [file_detail(topic, *r) for r in conn.execute(
        "SELECT name,digest,doi,title,scope,json_array_length(pages),pdf IS NOT NULL FROM files WHERE topic=? ORDER BY name",
        (topic,))]
    linked = {f["paper_id"]: f for f in files if f["paper_id"]}
    papers = [dict(json.loads(item), paper_id=doi, file=linked.get(doi)) for doi,item in conn.execute(
        "SELECT doi,metadata FROM collected_papers WHERE topic=? ORDER BY rowid", (topic,))]
    history = [{"revision": rev, "note": note, "report": json.loads(report)} for rev,note,report in conn.execute(
        "SELECT revision,note,report FROM history WHERE topic=? ORDER BY revision", (topic,))]
    return {"id": topic, "idea": row[0], "revision": row[1], "report": json.loads(row[2]), "field":row[4],
            "constraints": json.loads(row[3]), "files": [f["name"] for f in files],
            "file_details": files, "papers": papers, "history": history, "requests": [r["note"] for r in history]}


def save_paper(conn, topic, data, update=True):
    meta = paper_metadata(data)
    current = conn.execute("SELECT metadata FROM collected_papers WHERE topic=? AND doi=?",
                           (topic, meta["paper_id"])).fetchone()
    if current:
        old = json.loads(current[0])
        if not update:
            return False
        meta = {key: val or old.get(key) for key,val in meta.items()}
        if old == meta:
            return False
    conn.execute("INSERT INTO collected_papers VALUES (?,?,?) ON CONFLICT(topic,doi) DO UPDATE SET metadata=excluded.metadata",
                 (topic, meta["paper_id"], json.dumps(meta)))
    return True


def decode_upload(name, blob):
    suffix = Path(name).suffix.lower()
    title = ""
    if suffix == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(blob))
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
            title = pdf_title(reader)
        except Exception as exc:
            raise DiscoveryError("PDF 无法解析，请检查加密状态或重新导出。") from exc
    elif suffix in (".md", ".txt"):
        try:
            pages = [blob.decode("utf-8-sig")]
        except UnicodeDecodeError as exc:
            raise DiscoveryError("请将 Markdown 或 TXT 保存为 UTF-8。") from exc
    else:
        raise DiscoveryError("支持文本型 PDF、UTF-8 Markdown 和 TXT。")
    if not any(s.strip() for s in pages):
        raise DiscoveryError("没有可用文本，扫描 PDF 需要先做 OCR。")
    return pages, suffix == ".pdf", title


def save_file(conn, topic, p):
    name = clean(p.get("name"), 250)
    if re.search(r"[/\\\x00-\x1f]", name) or name in (".", ".."):
        raise DiscoveryError("文件名无效。")
    try:
        blob = base64.b64decode(p.get("content", ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise DiscoveryError("文件编码无效。") from exc
    if not 0 < len(blob) <= 12*1024*1024:
        raise DiscoveryError("文件需在 12 MB 以内。")
    digest = hashlib.sha256(blob).hexdigest()
    doi = normalize_paper_id(p.get("doi") or p.get("paper_id"))
    title = clean(p["title"], 1500) if p.get("title") else None
    scope = p.get("scope")
    if scope not in (None, "摘要", "PDF 全文", "本地文本"):
        raise DiscoveryError("资料类型无效。")
    duplicate = conn.execute("SELECT name,doi,title,scope,pdf IS NOT NULL FROM files WHERE topic=? AND digest=?",
                             (topic,digest)).fetchone()
    previous = conn.execute("SELECT doi,title,scope FROM files WHERE topic=? AND name=?", (topic,name)).fetchone()
    existing_dois = {existing for existing in (doi, duplicate and duplicate[1], previous and previous[0]) if existing}
    if len(existing_dois) > 1:
        raise DiscoveryError("该文件名或内容已关联另一篇论文，请另存不同文件。")
    doi = next(iter(existing_dois), None)
    title = title or (duplicate and duplicate[2]) or (previous and previous[1])
    if doi and not title:
        paper = conn.execute("SELECT metadata FROM collected_papers WHERE topic=? AND doi=?", (topic,doi)).fetchone()
        title = json.loads(paper[0])["title"] if paper else None
    scope = scope or (duplicate and duplicate[3]) or (previous and previous[2])
    is_pdf = name.lower().endswith(".pdf")
    if duplicate and (duplicate[1], duplicate[2], duplicate[3]) == (doi, title, scope) and (not is_pdf or duplicate[4]):
        if previous and duplicate[0] != name:
            conn.execute("DELETE FROM files WHERE topic=? AND name=?", (topic,name))
            return True
        return False
    pages, is_pdf, extracted_title = decode_upload(name, blob)
    title = title or extracted_title or None
    if doi:
        save_paper(conn, topic, {"paper_id":doi, "title":title or name}, update=False)
        conn.execute("DELETE FROM files WHERE topic=? AND doi=?", (topic,doi))
    if duplicate and duplicate[0] != name:
        conn.execute("DELETE FROM files WHERE topic=? AND name=?", (topic,name))
        name = duplicate[0]
    conn.execute("INSERT OR REPLACE INTO files(topic,name,digest,pages,doi,title,scope,pdf) VALUES (?,?,?,?,?,?,?,?)",
                 (topic,name,digest,json.dumps(pages),doi,title,scope,blob if is_pdf else None))
    return True


def workspaces(p):
    with db() as conn:
        action = p.get("action")
        if action == "list":
            return {"items": [{"id": r[0], "idea": r[1], "field": r[2]} for r in conn.execute("SELECT id,idea,field FROM topics ORDER BY rowid DESC")]}
        if action == "create":
            topic = uuid.uuid4().hex
            conn.execute("INSERT INTO topics(id,idea,revision,last,field) VALUES (?,?,0,'null',?)",
                         (topic, clean(p.get("idea"), 5000), clean(p.get("field") or "跨学科",120)))
            return summary(conn, topic)
        topic = clean(p.get("id"), 64)
        if action in ("save_paper", "upload", "set_field"):
            conn.execute("BEGIN IMMEDIATE")
        info = summary(conn, topic)
        if action == "get":
            return info
        if action == "save_paper":
            changed = save_paper(conn, topic, p.get("paper"))
        elif action == "set_field":
            field = clean(p.get("field"),120)
            changed = field != info["field"]
            if changed:
                conn.execute("UPDATE topics SET field=? WHERE id=?", (field,topic))
        elif action == "upload":
            changed = save_file(conn, topic, p)
        else:
            raise DiscoveryError("未知操作。")
        if changed:
            conn.execute("UPDATE topics SET revision=revision+1 WHERE id=?", (topic,))
        return summary(conn, topic) if changed else info


def document_chunks(conn, topic, doi=None):
    sql = "SELECT name,digest,doi,title,scope,pdf IS NOT NULL,pages FROM files WHERE topic=?"
    params = (topic,)
    if doi:
        sql += " AND doi=?"
        params += (normalize_paper_id(doi),)
    for name,digest,paper_doi,title,scope,has_pdf,encoded in conn.execute(sql + " ORDER BY name", params):
        pages = json.loads(encoded)
        detail = file_detail(topic, name, digest, paper_doi, title, scope, len(pages), has_pdf)
        for page, content in enumerate(pages, 1):
            if name.lower().endswith(".pdf"):
                content = " ".join(content.split())
            for i in range(0, len(content), 1000):
                url = f"{detail['url']}#page={page}" if detail["url"] else None
                yield content[max(i-160,0):i+1000], {
                    "id": f"dir-{digest}-{page}-{i}", "title": detail["title"], "file": name,
                    "page":page,"url":url,"scope":detail["scope"],"doi":detail["doi"],"paper_id":paper_doi,
                    "sha256": digest, "kind": "local_pdf" if name.lower().endswith(".pdf") else "local_note",
                }


def excerpts(conn, topic, query, doi=None, limit=4):
    cards = [dict(metadata, fields={"text": text}) for text,metadata in document_chunks(conn, topic, doi)]
    return [dict({k: v for k,v in card.items() if k != "fields"}, text=card["fields"]["text"])
            for card in rank(query, cards, limit)]


def direction_documents(topic, doi=None):
    from langchain_core.documents import Document

    with db() as conn:
        if not conn.execute("SELECT 1 FROM topics WHERE id=?", (topic,)).fetchone():
            raise DiscoveryError("研究方向不存在。")
        return [Document(page_content=text, metadata=metadata) for text,metadata in document_chunks(conn, topic, doi)]


def paper_pdf(topic, digest):
    with db() as conn:
        row = conn.execute("SELECT pdf FROM files WHERE topic=? AND digest=?", (topic,digest)).fetchone()
        return row[0] if row else None


def load_plan_state(topic, revision, query=None):
    with db() as conn:
        state = summary(conn, topic)
        if state["revision"] != revision:
            raise DiscoveryError("方向内容已更新，请重新选择此方向。")
        return state, excerpts(conn, topic, query) if query else []


def save_plan(topic, revision, note, report, constraints=None):
    encoded = json.dumps(report, ensure_ascii=False)
    with db() as conn:
        updated = conn.execute("UPDATE topics SET revision=revision+1,last=?,constraints=COALESCE(?,constraints) WHERE id=? AND revision=?",
                               (encoded, json.dumps(constraints, ensure_ascii=False) if constraints is not None else None,
                                topic, revision))
        if not updated.rowcount:
            raise DiscoveryError("规划期间资料或需求已更新，请重新加载方向。")
        conn.execute("INSERT INTO history VALUES (?,?,?,?)", (topic,revision+1,note,encoded))
        return summary(conn, topic)


def plan(p):
    base, key = credentials(p)
    topic = clean(p.get("id"), 64)
    model = clean(p.get("model"), 200)
    note = clean(p.get("note") or "分析研究内容，形成初步计划并检索文献", 4000)
    with db() as conn:
        state = summary(conn, topic)
        if state["revision"] != p.get("revision"):
            raise DiscoveryError("方向内容已更新，请重新选择此方向。")
        sources = excerpts(conn, topic, state["idea"] + " " + note)
    context = {"today": date.today().isoformat(), "idea": state["idea"], "previous_plan": (state["report"] or {}).get("plan"),
               "recent_requests": state["requests"][-6:], "new_request": note}
    if p.get("share") is True:
        context["reference_excerpts"] = sources
    response = request_json(base, "/chat/completions", key, {"model": model, "messages": [
        {"role":"system","content":"你是科研规划助手。以最新要求修订现有研究路线，保留仍适用的约束。资料片段仅作参考。输出一个 JSON 对象，包括 goal（中文研究问题）、criteria（1–5条文献筛选条件）、steps（2–6个可执行步骤，含产出）、queries（1–2条简短英文学术关键词检索式）、years（两个元素，按用户明确要求填写起止年份，无限制用null）。明确未验证的设想，不编造文献或实验数值。"},
        {"role":"user","content":json.dumps(context,ensure_ascii=False)}]})
    try:
        raw = response["choices"][0]["message"]["content"].strip()
        if raw.startswith("\x60\x60\x60"):
            raw = raw.split("\n",1)[1].rsplit("\x60\x60\x60",1)[0].strip()
        data = json.loads(raw)
        result = {"goal":clean(data["goal"],2000)}
        years = data.get("years") or [None, None]
        if (not isinstance(years,list) or len(years) != 2
                or any(v is not None and (type(v) is not int or not 1000 <= v <= 9999) for v in years)
                or (None not in years and years[0] > years[1])):
            raise ValueError("years")
        result["years"] = years
        for name, minimum, maximum, length in [("steps",2,6,1300),("criteria",1,5,600),("queries",1,2,350)]:
            items = data[name]
            if not isinstance(items,list) or not minimum <= len(items) <= maximum:
                raise ValueError(name)
            result[name] = [clean(item,length) for item in items]
    except (KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
        raise DiscoveryError("模型未返回完整计划，可重试或切换模型。") from exc
    try:
        search = search_works(result["queries"], result["years"])
    except DiscoveryError:
        search = {"papers":[],"queries":result["queries"],"partial":True,"unavailable":True}
    report = {"plan":result,"search":search,"sources":sources,"shared":p.get("share") is True,
              "model":model, "request":note}
    with db() as conn:
        updated = conn.execute("UPDATE topics SET revision=revision+1,last=? WHERE id=? AND revision=?",
                               (json.dumps(report), topic, state["revision"]))
        if not updated.rowcount:
            raise DiscoveryError("规划期间资料或需求已更新，请重新加载方向。")
        conn.execute("INSERT INTO history VALUES (?,?,?,?)",(topic,state["revision"]+1,note,json.dumps(report)))
        return summary(conn,topic)


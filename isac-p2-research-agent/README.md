# ISAC Research Copilot

面向通信研究的文献、证据和实验核验工具。Spring Boot 提供 Vue 页面和同源 HTTP API，Python 服务用 LangChain 文档、LangGraph 工作流及 SQLite 管理可复核的研究方向。车载 ISAC P2 是其中一个专用案例。

```powershell
docker compose up --build -d
```

打开 [本地网页](http://127.0.0.1:8790)。默认只读挂载相邻的 `第三阶段P2最终版`，也可用 `P2_DIR` 指定本地快照。PDF 和分页文本保存到 Docker 命名卷。可在界面导入 [Li 等人的作者接收稿](https://eprints.gla.ac.uk/387620/3/387620.pdf)，然后载入复合问题。索引按内容 SHA-256 去重，同名更新会替换原记录。

阶段版 Fig. 8(a) 使用 40 s 两方案 CSV，Fig. 7 展示单周期 AO 轨迹。五方案或 IPIR 请求会提示所需版本。合成示例 CSV 仅供测试，选择后结果标记为 `synthetic-demo`。Fig. 8(a) 相对下降率以无 TTC 的平均 wCRB 为分母，实际 RMSE 需要估计结果与真值。

混合检索使用关键词权重与本地词项稀疏向量余弦排名，通过 RRF 融合。中英文术语扩展来自内置词典。Li 接收稿的优化变量和目标函数可定位到正文第 7 页式 (26)，约束定位到第 5 页式 (10b)–(10h)。正文结论绑定已核对稿件的哈希，通用 PDF 的其他字段展示候选原文。P2 结论标注已核对快照的代码函数与行号。

从诊断 API 获取入库论文 ID 后，运行 `python verify.py http://127.0.0.1:8790 <论文ID>`。本机对 Li 等人的 15 页作者稿实测 20 题，预先标注的参考页 Top-5 命中数为关键词 16、混合 17。混合检索漏掉资源约束（第 4 页）、车辆级跟踪（第 6 页）和跟踪优化问题（第 7 页）。页码处于 PDF 范围内的检查各通过 100 条，语义相关性以标注页命中计。

## 按研究方向规划与检索

打开页面的“按研究内容找论文”，填写兼容 Chat Completions 的服务商 API Base URL 和新 API Key。点击“读取可用模型”选择 ID；不提供 /models 的服务可直接手填模型 ID。DeepSeek 预填 https://api.deepseek.com 与 deepseek-flash。密钥只保留到本页刷新或清除绑定，更换地址会清空旧密钥。

选择“新建方向”，输入 idea，点击“创建方向”。展开方向知识库可上传有文本层的 PDF 和 UTF-8 编码的 Markdown、TXT，每份最多 12 MB。输入本轮要求，点击“制定计划并检索论文”。搜索出的 DOI 可收藏并关联全文，之后从同一入口问答和打开 PDF 原页。研究约束、历次要求、收藏、原文、历史计划保存在现有 index 命名卷。旧方向中只保存了可检索文本的 PDF，可重新上传相同文件恢复原页链接。可以用引号包住具体论文题名以便按标题检索。

无密钥时可使用本地检索与规划。绑定模型后，模型根据 idea、本轮要求和长期约束给出检索式与可选建议；仅勾选授权时才会发送命中的本地片段。实际书目由 Crossref 返回，按 DOI 归并。正文核对区分测量证据、作者数据入口和文件访问结果，有缺项时补检一次。当前可通过 Zenodo 及已核对的作者仓库读取数据文件样本，完整下载和数据质量仍需按计划确认。未找到证据的条件显示为“待核实”。

开发验证可运行 python -m unittest -v test_directions test_directions_upgrade test_planning_upgrade test_p2_evidence。真实两场景可运行 verify_workflows.py，传入 BRISC、Rossanese、Li 的本地 PDF 路径和输出目录。使用公开合成 CSV 时，在界面勾选“使用合成示例 CSV”，并明确查询 Fig. 8(a)。重建服务时沿用现有 index 卷。

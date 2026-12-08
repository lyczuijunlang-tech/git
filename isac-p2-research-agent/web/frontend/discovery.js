const defaultBase = 'https://api.deepseek.com'
const defaultModel = 'deepseek-flash'
const activeDirectionKey = 'isac-research-direction'
const checkLabels = {
  measurement: '是否使用实测数据', data_entry: '作者是否提供数据入口', access: '当前能否获取文件',
  calibration: '测量与校准位置', split: '训练与测试划分', signal: '是否适用复数 CSI 预测', year: '年份条件'
}

function readUpload(file) {
  if (file.size > 12 * 1024 * 1024) throw Error('每份资料限 12 MB')
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(Error('读取文件失败'))
    reader.readAsDataURL(file)
  })
}

export default {
  props: ['api', 'researchBusy'],
  emits: ['direction', 'research-paper'],
  data: () => ({
    base: defaultBase, key: '', model: defaultModel, models: [],
    topic: '', items: [], chosen: '', workspace: null, note: '', share: false, uploads: [],
    pendingPaper: null, busy: false, error: '', status: '', version: '', constraintText: '', constraintsEdited: false
  }),
  computed: {
    report() {
      if (!this.version) return this.workspace?.report
      return this.workspace?.history?.find(h => String(h.revision) === this.version)?.report
    },
    found() { return this.report?.search },
    sources() { return this.report?.sources || [] },
    reviews() { return this.report?.review || [] },
    saved() { return this.workspace?.papers || [] },
    hasModel() { return Boolean(this.base.trim() && this.key.trim() && this.model.trim()) },
    canPlan() { return !this.key.trim() || this.hasModel }
  },
  async mounted() {
    try {
      await this.refresh()
      const previous = localStorage.getItem(activeDirectionKey)
      if (this.items.some(item => item.id === previous)) {
        this.chosen = previous
        await this.select()
      }
    } catch (e) { this.error = e.message }
  },
  methods: {
    async execute(action) {
      this.error = ''
      this.busy = true
      try { await action() }
      catch (e) { this.error = e.message }
      finally { this.busy = false }
    },
    async refresh() {
      this.items = (await this.api('/directions', {action: 'list'})).items
    },
    directionAction(action, fields = {}) {
      return this.api('/directions', {action, id: this.chosen, ...fields})
    },
    updateWorkspace(workspace) {
      this.workspace = workspace
      if (!this.constraintsEdited) this.constraintText = (workspace?.constraints || []).join('\n')
      this.$emit('direction', workspace)
    },
    resetWorkspace() {
      this.constraintsEdited = false
      this.updateWorkspace(null)
      this.note = ''
      this.share = false
      this.uploads = []
      this.pendingPaper = null
      this.version = ''
    },
    select() {
      return this.execute(async () => {
        this.resetWorkspace()
        localStorage.removeItem(activeDirectionKey)
        if (this.chosen) {
          this.updateWorkspace(await this.directionAction('get'))
          localStorage.setItem(activeDirectionKey, this.chosen)
        }
      })
    },
    create() {
      return this.execute(async () => {
        const workspace = await this.directionAction('create', {idea: this.topic.trim()})
        this.resetWorkspace()
        this.chosen = workspace.id
        this.updateWorkspace(workspace)
        localStorage.setItem(activeDirectionKey, this.chosen)
        this.topic = ''
        await this.refresh()
      })
    },
    savedPaper(paper) {
      return this.saved.find(item => item.doi === paper.doi)
    },
    savePaper(paper) {
      return this.execute(async () => this.updateWorkspace(await this.directionAction('save_paper', {paper})))
    },
    async uploadDocument(file, paper) {
      const content = await readUpload(file)
      if (paper && !this.savedPaper(paper)) {
        this.updateWorkspace(await this.directionAction('save_paper', {paper}))
      }
      this.updateWorkspace(await this.directionAction('upload', {
        name: file.name, content, doi: paper?.doi, title: paper?.title
      }))
    },
    uploadDocs() {
      return this.execute(async () => {
        while (this.uploads.length) {
          await this.uploadDocument(this.uploads[0])
          this.uploads = this.uploads.slice(1)
        }
        if (this.$refs.filePicker) this.$refs.filePicker.value = ''
      })
    },
    chooseFulltext(paper) {
      this.pendingPaper = paper
      this.$refs.paperPicker.click()
    },
    attachFulltext(event) {
      const file = event.target.files[0]
      const paper = this.pendingPaper
      event.target.value = ''
      this.pendingPaper = null
      if (file && paper) return this.execute(() => this.uploadDocument(file, paper))
    },
    openResearch(paper) {
      this.$emit('research-paper', paper?.doi || '')
    },
    clearBinding() {
      this.key = ''
      this.models = []
      this.model = this.base.replace(/\/+$/, '') === defaultBase ? defaultModel : ''
      this.status = ''
      this.error = ''
    },
    readModels() {
      return this.execute(async () => {
        this.status = ''
        this.models = (await this.api('/models', {base: this.base.trim(), key: this.key.trim()})).models
        if (!this.models.includes(this.model)) {
          this.model = this.models.includes(defaultModel) ? defaultModel : this.models[0] || ''
        }
        this.status = '已读取可用模型'
      })
    },
    perform() {
      return this.execute(async () => {
        const config = this.hasModel ? {base: this.base.trim(), key: this.key.trim(), model: this.model.trim()} : {}
        const workspace = await this.api('/plan', {
          ...config, id: this.chosen, revision: this.workspace.revision, note: this.note.trim(), share: this.share,
          constraints: this.constraintsEdited ? this.constraintText.split('\n').map(line => line.trim()).filter(Boolean) : undefined
        })
        this.constraintsEdited = false
        this.updateWorkspace(workspace)
        this.version = ''
        this.note = ''
      })
    },
    sourceLink(source) {
      if (!source?.url) return null
      const url = String(source.url)
      if (!url.startsWith('/api/') && !url.startsWith('https://') && !url.startsWith('http://')) return null
      return source.page && url.startsWith('/api/') && !url.includes('#') ? url + '#page=' + source.page : url
    },
    sourceTitle(source) {
      const title = source.title || source.file || source.name || '资料'
      return [title, source.scope, source.page && '第 ' + source.page + ' 页'].filter(Boolean).join(' · ')
    },
    renderItem(item) {
      if (typeof item === 'string') return item
      return [item.step || item.title || item.condition, item.status, item.reason || item.detail || item.note]
        .filter(Boolean).join(' · ')
    },
    yearFilter(found) {
      const [from, to] = found?.years || this.report?.plan?.years || []
      if (from && to) return from + '–' + to
      return from ? from + ' 年起' : to ? '截至 ' + to + ' 年' : '全部年份'
    },
    checkLabel(code) { return checkLabels[code] || code },
    citationParts(value) {
      return this.renderItem(value).split(/(\[[^\[\]]+\])/).filter(Boolean).map(text => {
        const source = text.startsWith('[') && this.report?.evidence?.[text.slice(1, -1)]
        return {text, url: this.sourceLink(source), title: source ? this.sourceTitle(source) : ''}
      })
    },
    download() {
      const r = this.report
      const outline = ['# 研究规划', this.workspace.idea, r.request || '', '## 本轮计划', r.plan?.goal || '']
      const addList = (heading, items) => {
        if (items?.length) outline.push('## ' + heading, ...items.map(item => '- ' + this.renderItem(item)))
      }
      addList('持续条件', r.constraints || this.workspace.constraints)
      addList('本轮调整', r.changes)
      addList('执行步骤', r.plan?.steps)
      addList('待核实', r.open_questions)
      addList('检索与模型状态', r.issues)
      addList('模型建议（待核对）', r.suggestions)
      addList('执行轨迹', r.trace?.map(event => [event.tool, event.detail].filter(Boolean).join(' · ')))
      if (r.search) {
        outline.push('## 检索记录', '年份 ' + this.yearFilter(r.search), ...(r.search.queries || []))
        addList('候选文献', (r.search.papers || []).map(p => p.title + ' · ' + p.url))
      }
      const citation = source => {
        const href = this.sourceLink(source)
        const title = this.sourceTitle(source)
        return href ? title + ' · ' + new URL(href, location.href).href : title
      }
      addList('引用', Object.entries(r.evidence || {}).map(([id, source]) => '[' + id + '] ' + citation(source) + '\n  ' + source.text))
      if (!r.evidence) addList('引用', this.sources.map(citation))
      for (const review of this.reviews) {
        outline.push('### ' + review.title)
        if (review.url) outline.push(review.url)
        addList('逐项核对', Object.entries(review.checks || {}).map(([code, check]) =>
          [this.checkLabel(code), check.status, check.detail, check.ref && '[' + check.ref + ']', check.url].filter(Boolean).join(' · ')))
      }
      const url = URL.createObjectURL(new Blob([outline.join('\n\n')], {type: 'text/markdown;charset=utf-8'}))
      const a = document.createElement('a')
      a.href = url
      a.download = 'research-plan-' + (this.version || this.workspace.revision) + '.md'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  },
  template: `
  <section class="panel direction-panel" id="direction-workspace">
    <h2>研究方向与文献规划</h2>
    <details>
      <summary>模型连接 {{ model ? '· ' + model : '' }}</summary>
      <fieldset :disabled="busy">
        <label>API 地址<input type="url" v-model="base" @input="clearBinding" placeholder="https://api.deepseek.com"></label>
        <label>API Key<input type="password" autocomplete="off" v-model="key" @input="status=''" placeholder="仅本页有效"></label>
        <label>模型 ID<input v-model="model" list="isac-model-ids" placeholder="选择或输入模型 ID"><datalist id="isac-model-ids"><option v-for="m in models" :key="m" :value="m"></option></datalist></label>
        <div class="actions"><button class="muted" :disabled="!base.trim()||!key.trim()" @click="readModels">读取可用模型</button><button class="muted" @click="clearBinding">清除绑定</button></div>
        <p v-if="status" role="status" class="version">{{status}}</p>
      </fieldset>
    </details>
    <fieldset :disabled="busy || researchBusy">
      <label>研究方向<select v-model="chosen" @change="select"><option value="">新建方向或使用 P2 存量文献库</option><option v-for="t in items" :key="t.id" :value="t.id">{{t.idea.slice(0,65)}}</option></select></label>
      <div v-if="!chosen">
        <label>研究 idea<textarea v-model="topic" maxlength="5000" rows="3" placeholder="例如：研究有限校准位置下的 RIS 宽带信道预测，只能使用公开实测数据"></textarea></label>
        <button :disabled="!topic.trim()" @click="create">创建方向</button>
      </div>
      <template v-if="workspace">
        <p class="topic-idea">{{workspace.idea}}</p>
        <section v-if="workspace.constraints?.length" class="direction-block">
          <h3>持续条件</h3><ul><li v-for="constraint in workspace.constraints" :key="renderItem(constraint)">{{renderItem(constraint)}}</li></ul>
        </section>
        <details><summary>编辑长期条件</summary><label>每行一条，提交本轮计划时保存<textarea v-model="constraintText" rows="3" @input="constraintsEdited=true"></textarea></label></details>
        <details class="direction-block">
          <summary>方向知识库 · {{workspace.files.length}} 份资料 · {{saved.length}} 篇收藏</summary>
          <div class="direction-list" v-if="saved.length">
            <article v-for="p in saved" :key="p.doi" class="direction-item">
              <a :href="p.url" target="_blank" rel="noopener noreferrer">{{p.title}}</a>
              <p class="version">{{[p.venue,p.year,p.doi].filter(Boolean).join(' · ')}}</p>
              <div class="actions">
                <template v-if="p.file">
                  <a v-if="sourceLink(p.file)" :href="sourceLink(p.file)" target="_blank" rel="noopener noreferrer">打开全文</a>
                  <button class="muted" @click="openResearch(p)">引用问答</button>
                  <button class="muted" @click="chooseFulltext(p)">更新全文</button>
                </template>
                <button v-else class="muted" @click="chooseFulltext(p)">关联全文</button>
              </div>
            </article>
          </div>
          <ul v-if="workspace.file_details?.length">
            <li v-for="f in workspace.file_details" :key="f.digest">
              <a v-if="sourceLink(f)" :href="sourceLink(f)" target="_blank" rel="noopener noreferrer">{{f.name}}</a>
              <span v-else>{{f.name}}</span><small v-if="f.scope"> · {{f.scope}}</small>
            </li>
          </ul>
          <ul v-else-if="workspace.files.length"><li v-for="f in workspace.files" :key="f">{{f}}</li></ul>
          <label>添加论文或研究笔记<input ref="filePicker" type="file" multiple accept=".pdf,.txt,.md" @change="uploads=Array.from($event.target.files)"></label>
          <button :disabled="!uploads.length" @click="uploadDocs">上传到当前方向</button>
        </details>
        <input ref="paperPicker" type="file" accept=".pdf,application/pdf" hidden @change="attachFulltext">
        <details v-if="workspace.requests.length"><summary>历次研究要求</summary><ol><li v-for="(n,i) in workspace.requests" :key="i">{{n}}</li></ol></details>
        <label>本轮研究要求<textarea v-model="note" rows="2" maxlength="4000" placeholder="例如：只看近三年，并给出一周内可执行的验证步骤"></textarea></label>
        <label v-if="hasModel" class="check"><input type="checkbox" v-model="share">允许把当前方向命中的资料片段发给所选模型</label>
        <p v-if="!key.trim()" class="version">当前使用本地规划与 Crossref 检索。绑定模型可生成补充建议。</p>
        <div class="actions"><button :disabled="!canPlan" @click="perform">{{busy?'处理中…':workspace.report?'检索并修订计划':'制定计划并检索论文'}}</button></div>
      </template>
    </fieldset>
    <p role="alert" class="error" v-if="error">{{error}}</p>

    <template v-if="report">
      <div class="bar direction-block">
        <h3>研究计划</h3><button class="muted" @click="download">下载计划 Markdown</button>
      </div>
      <label v-if="workspace.history?.length">计划版本<select v-model="version" :disabled="busy"><option value="">当前计划</option><option v-for="h in [...workspace.history].reverse()" :value="String(h.revision)" :key="h.revision">版本 {{h.revision}} · {{h.note.slice(0,55)}}</option></select></label>
      <p v-if="report.request" class="version">本轮要求 · {{report.request}}</p>
      <p>{{report.plan?.goal}}</p>
      <details v-if="report.preliminary?.steps?.length"><summary>初步计划</summary><ol><li v-for="(step,i) in report.preliminary.steps" :key="i">{{renderItem(step)}}</li></ol></details>
      <details v-if="report.plan?.criteria?.length"><summary>筛选条件</summary><ul><li v-for="x in report.plan.criteria" :key="x">{{x}}</li></ul></details>
      <section v-if="report.changes?.length"><h4>本轮变更与依据</h4><ul><li v-for="(change,i) in report.changes" :key="i"><template v-for="(part,j) in citationParts(change)" :key="j"><a v-if="part.url" :href="part.url" :title="part.title" target="_blank" rel="noopener noreferrer">{{part.text}}</a><template v-else>{{part.text}}</template></template></li></ul></section>
      <section v-if="report.plan?.steps?.length"><h4>执行步骤</h4><ol><li v-for="(step,i) in report.plan.steps" :key="i"><template v-for="(part,j) in citationParts(step)" :key="j"><a v-if="part.url" :href="part.url" :title="part.title" target="_blank" rel="noopener noreferrer">{{part.text}}</a><template v-else>{{part.text}}</template></template></li></ol></section>
      <section v-if="report.open_questions?.length"><h4>待核实</h4><ul><li v-for="(question,i) in report.open_questions" :key="i">{{renderItem(question)}}</li></ul></section>
      <details v-if="report.suggestions?.length"><summary>模型建议 · 待核对</summary><ul><li v-for="suggestion in report.suggestions" :key="suggestion">{{suggestion}}</li></ul></details>
      <div v-if="report.issues?.length" role="status"><h4>本轮未完成环节</h4><ul><li v-for="issue in report.issues" :key="issue">{{issue}}</li></ul></div>
      <details v-if="report.trace?.length"><summary>执行轨迹 · {{report.trace.length}} 步</summary>
        <ol><li v-for="(event,i) in report.trace" :key="i"><strong>{{event.tool}}</strong> <span>{{event.detail}}</span></li></ol>
        <p v-if="report.model_calls?.length">模型调用 · {{report.model_calls.join(' · ')}}</p>
      </details>
      <details v-if="sources.length"><summary>本轮引用资料 · {{sources.length}}</summary>
        <details v-for="(s,i) in sources" :key="s.id||i"><summary>{{sourceTitle(s)}}</summary>
          <a v-if="sourceLink(s)" :href="sourceLink(s)" target="_blank" rel="noopener noreferrer">打开原页</a><pre>{{s.text}}</pre>
        </details>
      </details>
      <section v-if="reviews.length" class="direction-block"><h3>逐篇证据核对</h3>
        <details v-for="(review,i) in reviews" :key="review.doi||i" class="direction-item">
          <summary>{{review.title}} <span class="version">· {{review.fulltext?'已查正文':'等待关联全文'}}</span></summary>
          <a v-if="review.url" :href="review.url" target="_blank" rel="noopener noreferrer">打开 DOI</a>
          <dl class="evidence-checks">
            <template v-for="(check,code) in review.checks" :key="code">
              <dt>{{checkLabel(code)}} · <strong :data-check-status="check.status">{{check.status}}</strong></dt>
              <dd>{{check.detail}}
                <a v-if="sourceLink(check)" :href="sourceLink(check)" target="_blank" rel="noopener noreferrer">查看数据入口</a>
                <a v-if="check.sample && sourceLink(check.sample)" :href="sourceLink(check.sample)" target="_blank" rel="noopener noreferrer">打开已检查的文件</a>
                <details v-if="report.evidence?.[check.ref]">
                  <summary>{{sourceTitle(report.evidence[check.ref])}}</summary>
                  <a v-if="sourceLink(report.evidence[check.ref])" :href="sourceLink(report.evidence[check.ref])" target="_blank" rel="noopener noreferrer">打开 PDF 原页</a>
                  <pre>{{report.evidence[check.ref].text}}</pre>
                </details>
              </dd>
            </template>
          </dl>
        </details>
      </section>
    </template>
    <section v-if="found" class="direction-block">
      <h3>Crossref 检索结果</h3>
      <p class="version">年份 {{yearFilter(found)}} · {{found.queries.join(' · ')}}</p>
      <p v-if="found.partial">检索服务未能完成所有查询。已有结果已保存，可重试。</p>
      <p v-if="!found.papers.length && !found.unavailable">未找到带 DOI 的记录，请调整研究描述。</p>
      <ol class="direction-list">
        <li v-for="p in found.papers" :key="p.doi" class="direction-item">
          <a :href="p.url" target="_blank" rel="noopener noreferrer">{{p.title}}</a>
          <p class="version">{{[p.authors,p.venue,p.year].filter(Boolean).join(' · ')}}</p>
          <a class="version" :href="p.url" target="_blank" rel="noopener noreferrer">DOI {{p.doi}}</a>
          <div class="actions">
            <button class="muted" :disabled="busy||Boolean(savedPaper(p))" @click="savePaper(p)">{{savedPaper(p)?'已收藏':'收藏到当前方向'}}</button>
            <button class="muted" :disabled="busy" @click="chooseFulltext(p)">{{savedPaper(p)?.file?'更新全文':'关联全文'}}</button>
            <button v-if="savedPaper(p)?.file" class="muted" :disabled="busy" @click="openResearch(p)">引用问答</button>
          </div>
        </li>
      </ol>
    </section>
  </section>`
}


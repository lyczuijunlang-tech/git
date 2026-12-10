import {createApp} from 'vue/dist/vue.esm-bundler.js'
import Discovery from './discovery.js'
import {readUpload} from './uploads.js'
import './style.css'

createApp({
 components:{Discovery},
 data:()=>({papers:[],paper:'',uploads:[],uploadStatus:'',question:'',demo:false,busy:false,error:'',result:null,active:'',workspace:null,directionPaper:'',researchSessions:{}}),
 computed:{
  directionPapers(){return this.workspace?.papers?.filter(p=>p.file)||[]}
 },
 async mounted(){try{this.papers=await this.api('/papers')}catch(e){this.error=e.message}},
 methods:{
 async api(path,data){const r=await fetch('/api'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.message||'研究服务暂不可用');return out},
 async execute(fn){this.error='';this.busy=true;try{await fn()}catch(e){this.error=e.message}finally{this.busy=false}},
 upload(){return this.execute(async()=>{
  const files=[...this.uploads]
  const errors=[]
  let imported=0
  for(const [index,file] of files.entries()){
   this.uploadStatus='正在导入 '+(index+1)+'/'+files.length
   try{
    const pdf=await readUpload(file,32)
    const saved=await this.api('/papers',{pdf,filename:file.name})
    this.paper=saved.id
    imported++
   }catch(e){errors.push(file.name+'：'+e.message)}
  }
  this.papers=await this.api('/papers')
  this.uploads=[]
  this.$refs.legacyPicker.value=''
  this.uploadStatus='已处理 '+imported+'/'+files.length+' 篇文献'
  if(errors.length)this.error=errors.join('；')
 })},
 useDirection(workspace){
  const previous=this.workspace?.id||'p2'
  const next=workspace?.id||'p2'
  if(previous!==next){
   this.researchSessions[previous]={question:this.question,result:this.result,directionPaper:this.directionPaper,active:this.active}
   Object.assign(this,this.researchSessions[next]||{question:'',result:null,directionPaper:'',active:''})
   this.error=''
  }
  this.workspace=workspace
 },
 selectResearchPaper(doi){this.directionPaper=doi;this.$nextTick(()=>this.$refs.question.focus())},
 focusEvidence(id){
  this.active=id
  this.$nextTick(()=>{
   const evidence=document.getElementById('evidence-'+id)
   if(evidence){
    evidence.open=true
    evidence.querySelector('summary').focus()
   }
  })
 },
 run(mode){return this.execute(async()=>{
  this.active='';this.result=null
  const source=this.workspace?{direction:this.workspace.id,paper_id:this.directionPaper}:{paper:this.paper}
  this.result=await this.api('/research',{...source,question:this.question,mode,demo:this.demo})
 })},
 example(){this.question='Li 等人的方法与我的 P2 都用了分层求解，两者分别优化什么？本地 Fig. 8(a) 能否证明我的方案跟踪更准？'},
 download(){const url=URL.createObjectURL(new Blob([this.result.markdown],{type:'text/markdown'}));const a=document.createElement('a');a.href=url;a.download='isac-p2-report.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 },
 template:`
 <header><div>ISAC Research Copilot</div><span>研究证据工作台</span></header>
 <main><section class="intro"><h1>科研文献与研究规划</h1><p>检索并收藏文献，核对原文与实验，再根据证据调整计划。</p></section>
 <div class="layout"><aside><section v-if="workspace" class="panel"><h2>方向文献</h2>
 <label>问答及对照范围<select v-model="directionPaper"><option value="">本方向所有入库资料</option><option v-for="p in directionPapers" :key="p.paper_id || p.doi" :value="p.paper_id || p.doi">{{p.title}}</option></select></label>
 <a href="#direction-workspace">在方向知识库中上传全文</a></section>
 <section v-else class="panel"><h2>P2 存量文献</h2>
 <label>当前文献<select v-model="paper"><option value="">全部入库 PDF</option><option v-for="p in papers" :value="p.id">{{p.title}}</option></select></label>
 <details><summary>导入 PDF</summary><label>选择文献（可多选）<input ref="legacyPicker" type="file" multiple accept="application/pdf,.pdf" @change="uploads=Array.from($event.target.files);uploadStatus=''"></label>
 <button :disabled="!uploads.length||busy" @click="upload">导入文献</button><p v-if="uploadStatus" role="status" class="version">{{uploadStatus}}</p></details></section></aside>
 <article><Discovery :api="api" :research-busy="busy" @direction="useDirection" @research-paper="selectResearchPaper" /><section class="panel"><div class="bar"><h2>引用问答与 P2 核验</h2><button class="muted" @click="example" :disabled="busy">载入复合问题</button></div>
 <label>研究问题<textarea ref="question" v-model="question" rows="4" placeholder="例如：测量设置在第几页？或 Fig. 8(a) 的改善比例怎么算？"></textarea></label>
 <div class="actions"><button :disabled="busy||!question.trim()" @click="run('auto')">{{busy?'正在核验…':'开始分析'}}</button><button class="muted" :disabled="busy||!question.trim()" @click="run('compare')">与 P2 对照</button><button class="muted" :disabled="busy||!question.trim()" @click="run('audit')">复算实验</button></div>
 <details><summary>P2 演示选项</summary><label class="check"><input type="checkbox" v-model="demo" :disabled="busy">使用合成示例 CSV</label></details>
 <p class="error" v-if="error" role="alert">{{error}}</p></section>
 <section class="panel" v-if="result"><div class="bar"><h2>核验结果</h2><button class="muted" @click="download">下载 Markdown</button></div><p class="version">{{result.version}} · {{result.trace.join(' → ')}}</p><p>{{result.conclusion}}</p>
 <div class="table" v-if="result.comparison.length"><table><thead><tr><th>维度</th><th>P2 模型</th><th>论文依据</th></tr></thead><tbody><tr v-for="row in result.comparison"><th>{{row.field}}</th><td>{{row.project}} <button class="link" v-if="row.project_ref" @click="focusEvidence(row.project_ref)">代码</button></td><td>{{row.paper}} <button class="link" v-if="row.paper_ref" @click="focusEvidence(row.paper_ref)">原文</button></td></tr></tbody></table></div>
 <section v-if="result.literature?.length"><h3>逐篇方法证据</h3><details v-for="work in result.literature" :key="work.title"><summary>{{work.title}}</summary><ul><li v-for="row in work.fields" :key="row.field">{{row.field}} · {{row.status}} <button class="link" v-if="row.ref" @click="focusEvidence(row.ref)">原文</button></li></ul></details></section>
 <section v-for="(audit, label) in result.audits"><h3>实验 {{label}}</h3><p v-if="audit.relative_reduction_pct != null">平均 wCRB 相对下降 <strong>{{audit.relative_reduction_pct.toFixed(4)}}%</strong> · {{audit.cycles}} 个周期</p><pre>{{JSON.stringify(audit,null,2)}}</pre></section>
 <section v-if="Object.keys(result.evidence).length"><h3>证据</h3><details v-for="(e,key) in result.evidence" :id="'evidence-'+key" :key="key" :open="active===key"><summary>{{[e.title,e.scope,e.page&&'第 '+e.page+' 页'].filter(Boolean).join(' · ')}}</summary><a v-if="e.url" :href="e.url" target="_blank" rel="noopener">打开原始资料</a><pre>{{e.text}}</pre></details></section>
 <section v-if="result.catalog.length"><h3>文献线索</h3><p v-for="p in result.catalog"><a :href="p.source" target="_blank" rel="noopener">{{p.title}}</a> · {{p.scope}}</p></section></section></article></div></main>`
}).mount('#app')


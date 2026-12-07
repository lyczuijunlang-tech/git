import {createApp} from 'vue/dist/vue.esm-bundler.js'
import './style.css'

createApp({
 data:()=>({papers:[],paper:'',title:'',authors:'',year:'',doi:'',file:null,question:'',mode:'auto',start:'',end:'',demo:false,busy:false,error:'',result:null,active:''}),
 async mounted(){try{this.papers=await this.api('/papers')}catch(e){this.error=e.message}},
 methods:{
 async api(path,data){const r=await fetch('/api'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});const out=await r.json().catch(()=>({}));if(!r.ok)throw Error(out.message||'研究服务暂不可用');return out},
 async execute(fn){this.error='';this.busy=true;try{await fn()}catch(e){this.error=e.message}finally{this.busy=false}},
 upload(){return this.execute(async()=>{const pdf=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(this.file)});const saved=await this.api('/papers',{pdf,filename:this.file.name,title:this.title,authors:this.authors,year:this.year,doi:this.doi});this.papers=await this.api('/papers');this.paper=saved.id})},
 run(mode){return this.execute(async()=>{this.active='';this.result=null;this.result=await this.api('/research',{question:this.question,paper:this.paper,mode,start:this.start,end:this.end,demo:this.demo})})},
 example(){this.question='Li 等人的方法与我的 P2 都用了分层求解，两者分别优化什么？本地 Fig. 8(a) 能否证明我的方案跟踪更准？'},
 download(){const url=URL.createObjectURL(new Blob([this.result.markdown],{type:'text/markdown'}));const a=document.createElement('a');a.href=url;a.download='isac-p2-report.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 },
 template:`
 <header><div>ISAC Research Copilot</div><span>P2 · 研究证据工作台</span></header>
 <main><section class="intro"><h1>车载 ISAC 文献与实验核验</h1><p>对照论文方法、P2 模型与实验 CSV，逐条核对证据。</p></section>
 <div class="layout"><aside><section class="panel"><h2>文献</h2>
 <label>当前文献<select v-model="paper"><option value="">全部入库 PDF</option><option v-for="p in papers" :value="p.id">{{p.title}}</option></select></label>
 <details><summary>导入 PDF</summary><label>文件<input type="file" accept="application/pdf" @change="file=$event.target.files[0]"></label>
 <label>题名<input v-model="title"></label><label>作者<input v-model="authors"></label><label>年份<input v-model="year"></label><label>DOI<input v-model="doi"></label>
 <button :disabled="!file||busy" @click="upload">入库</button></details></section>
 <section class="panel"><h2>实验范围</h2><label>周期起点<input type="number" min="0" v-model="start" placeholder="0"></label><label>周期终点<input type="number" min="0" v-model="end" placeholder="最后一行"></label>
 <label class="check"><input type="checkbox" v-model="demo">使用合成示例 CSV</label></section></aside>
 <article><section class="panel"><div class="bar"><h2>研究问题</h2><button class="muted" @click="example" :disabled="busy">载入复合问题</button></div>
 <textarea v-model="question" rows="4" placeholder="例如：Fig. 8(a) 的改善比例怎么算？"></textarea>
 <div class="actions"><button :disabled="busy||!question.trim()" @click="run('auto')">{{busy?'正在核验…':'开始分析'}}</button><button class="muted" :disabled="busy||!question.trim()" @click="run('compare')">与 P2 对照</button><button class="muted" :disabled="busy||!question.trim()" @click="run('audit')">复算实验</button></div><p class="error" v-if="error" role="alert">{{error}}</p></section>
 <section class="panel" v-if="result"><div class="bar"><h2>核验结果</h2><button class="muted" @click="download">下载 Markdown</button></div><p class="version">{{result.version}} · {{result.trace.join(' → ')}}</p><p>{{result.conclusion}}</p>
 <div class="table" v-if="result.comparison.length"><table><thead><tr><th>维度</th><th>P2 模型</th><th>论文依据</th></tr></thead><tbody><tr v-for="row in result.comparison"><th>{{row.field}}</th><td>{{row.project}} <button class="link" v-if="row.project_ref" @click="active=row.project_ref">代码</button></td><td>{{row.paper}} <button class="link" v-if="row.paper_ref" @click="active=row.paper_ref">原文</button></td></tr></tbody></table></div>
 <section v-for="(audit, label) in result.audits"><h3>实验 {{label}}</h3><p v-if="audit.relative_reduction_pct != null">平均 wCRB 相对下降 <strong>{{audit.relative_reduction_pct.toFixed(4)}}%</strong> · {{audit.cycles}} 个周期</p><pre>{{JSON.stringify(audit,null,2)}}</pre></section>
 <section v-if="Object.keys(result.evidence).length"><h3>证据</h3><details v-for="(e,key) in result.evidence" :key="key" :open="active===key"><summary>{{e.title}} {{e.page?'· 第 '+e.page+' 页':''}}</summary><a v-if="e.url" :href="e.url" target="_blank" rel="noopener">打开 PDF 原页</a><pre>{{e.text}}</pre></details></section>
 <section v-if="result.catalog.length"><h3>文献线索</h3><p v-for="p in result.catalog"><a :href="p.source" target="_blank" rel="noopener">{{p.title}}</a> · {{p.scope}}</p></section></section></article></div></main>`
}).mount('#app')


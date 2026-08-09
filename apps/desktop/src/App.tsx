import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft, BookOpen, Bot, ChevronDown, CircleCheck, FileText, Focus,
  GitCommitHorizontal, Library, Menu, Network, Pause, PenLine, Play, Plus,
  Search, Sparkles, Users, Volume2, VolumeX, WandSparkles, X,
} from 'lucide-react'
import './App.css'

type View = 'library' | 'workspace'
type Theme = 'ink' | 'mountain' | 'indigo' | 'night'
type CommitMode = 'manual' | 'rules' | 'auto'

const themes: Array<{ id: Theme; name: string; colors: string[] }> = [
  { id: 'ink', name: '砚墨 · 宣纸', colors: ['#171916', '#eee8da'] },
  { id: 'mountain', name: '暮山紫 · 云雾灰', colors: ['#2a2531', '#dcd8df'] },
  { id: 'indigo', name: '青黛 · 月白', colors: ['#173638', '#edf0e9'] },
  { id: 'night', name: '夜稿 · 银砂', colors: ['#111315', '#bec2bd'] },
]

const projects = [
  { title: '烬海回声', genre: '近未来悬疑', chapter: '第 18 章 · 雾港来信', words: '72,840', progress: 68, color: 'ember' },
  { title: '长安无梦', genre: '古风群像', chapter: '第 7 章 · 春灯局', words: '31,206', progress: 34, color: 'jade' },
  { title: '无人知晓的冬日', genre: '现实情感', chapter: '故事基石整理中', words: '8,420', progress: 12, color: 'violet' },
]

const seedText = `雨落到第七码头时，沈砚终于听见那封信里没有写下的声音。

旧广播塔在雾中亮了一瞬，像一只迟疑着睁开的眼。三年前失踪的“远星号”仍停在港务局的失事名单里，可腕表上的陌生频段却固执地重复着同一句坐标。

他把声音调到最低。身后，检修通道的感应灯一盏接一盏亮了起来。`
const aiContinuation = `

不是有人走来，而是有什么东西，正沿着潮湿的墙面计算他的距离。

“沈砚。”耳机里的人第一次叫出了他的名字，“别回头。把那封信烧掉。”`

function App() {
  const [view, setView] = useState<View>('library')
  const [theme, setTheme] = useState<Theme>('ink')
  const [immersive, setImmersive] = useState(false)
  const [sound, setSound] = useState(true)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [commitMode, setCommitMode] = useState<CommitMode>('rules')
  const [manuscript, setManuscript] = useState(seedText)
  const [streaming, setStreaming] = useState(false)
  const [newBookOpen, setNewBookOpen] = useState(false)
  const streamRef = useRef<number | null>(null)

  useEffect(() => () => { if (streamRef.current) window.clearInterval(streamRef.current) }, [])

  const playTile = () => {
    if (!sound) return
    const AudioContextCtor = window.AudioContext || window.webkitAudioContext
    if (!AudioContextCtor) return
    const context = new AudioContextCtor()
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    oscillator.type = 'sine'
    oscillator.frequency.setValueAtTime(760 + Math.random() * 55, context.currentTime)
    oscillator.frequency.exponentialRampToValueAtTime(420, context.currentTime + 0.055)
    gain.gain.setValueAtTime(0.04, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, context.currentTime + 0.07)
    oscillator.connect(gain).connect(context.destination)
    oscillator.start(); oscillator.stop(context.currentTime + 0.075)
    oscillator.onended = () => void context.close()
  }

  const runAgent = () => {
    if (streaming) {
      if (streamRef.current) window.clearInterval(streamRef.current)
      setStreaming(false); return
    }
    let index = 0
    setStreaming(true)
    streamRef.current = window.setInterval(() => {
      const slice = aiContinuation.slice(index, index + 2)
      setManuscript(current => current + slice)
      if (slice.trim() && index % 4 === 0) playTile()
      index += 2
      if (index >= aiContinuation.length) {
        if (streamRef.current) window.clearInterval(streamRef.current)
        setStreaming(false)
      }
    }, 42)
  }

  return <main className={`app theme-${theme} ${immersive ? 'is-immersive' : ''}`}>
    {view === 'library'
      ? <LibraryView onOpen={() => setView('workspace')} onNew={() => setNewBookOpen(true)} theme={theme} setTheme={setTheme} />
      : <Workspace theme={theme} setTheme={setTheme} manuscript={manuscript} setManuscript={setManuscript}
          immersive={immersive} setImmersive={setImmersive} sound={sound} setSound={setSound}
          leftOpen={leftOpen} setLeftOpen={setLeftOpen} rightOpen={rightOpen} setRightOpen={setRightOpen}
          streaming={streaming} runAgent={runAgent} commitMode={commitMode} setCommitMode={setCommitMode}
          onBack={() => setView('library')} />}
    {newBookOpen && <NewBookDialog onClose={() => setNewBookOpen(false)} onCreate={() => { setNewBookOpen(false); setView('workspace') }} />}
  </main>
}

function Brand() {
  return <div className="brand"><span className="brand-seal">叙</span><span><b>墨境</b><small>NARRATIVE WORKBENCH</small></span></div>
}

function ThemeMenu({ theme, setTheme }: { theme: Theme; setTheme: (theme: Theme) => void }) {
  const [open, setOpen] = useState(false)
  const selected = themes.find(t => t.id === theme)!
  return <div className="theme-menu">
    <button className="ghost-button" onClick={() => setOpen(!open)} aria-expanded={open}>
      <span className="theme-dots">{selected.colors.map(c => <i key={c} style={{ background: c }} />)}</span>{selected.name}<ChevronDown size={14} />
    </button>
    {open && <div className="theme-popover">{themes.map(item => <button key={item.id} className={item.id === theme ? 'active' : ''} onClick={() => { setTheme(item.id); setOpen(false) }}><span>{item.colors.map(c => <i key={c} style={{ background: c }} />)}</span>{item.name}{item.id === theme && <CircleCheck size={15} />}</button>)}</div>}
  </div>
}

function LibraryView({ onOpen, onNew, theme, setTheme }: { onOpen: () => void; onNew: () => void; theme: Theme; setTheme: (t: Theme) => void }) {
  return <section className="library-view">
    <header className="library-header"><Brand /><div className="header-actions"><div className="search-field"><Search size={15} /><input aria-label="搜索作品" placeholder="搜索作品、人物或片段" /></div><ThemeMenu theme={theme} setTheme={setTheme} /><button className="avatar">砚</button></div></header>
    <div className="library-content">
      <div className="library-intro"><div><p className="eyebrow">PROJECT LIBRARY</p><h1>你的故事，正在这里生长。</h1><p>从一个念头开始，让人物、世界与章节在同一张叙事地图中逐渐清晰。</p></div><button className="primary-button" onClick={onNew}><Plus size={17} />新建小说</button></div>
      <div className="library-section-heading"><div><h2>继续创作</h2><span>3 部作品</span></div><button>查看归档</button></div>
      <div className="project-grid">{projects.map((project, index) => <article className="project-card" key={project.title} onClick={onOpen} tabIndex={0} onKeyDown={e => e.key === 'Enter' && onOpen()}>
        <div className={`book-cover cover-${project.color}`}><span>长篇小说</span><strong>{project.title.slice(0, 2)}<br />{project.title.slice(2)}</strong><i /></div>
        <div className="project-meta"><div className="project-title"><div><small>{project.genre}</small><h3>{project.title}</h3></div><button aria-label="更多选项">•••</button></div><p>{project.chapter}</p><div className="progress"><i style={{ width: `${project.progress}%` }} /></div><footer><span>{project.words} 字</span><span>{index === 0 ? '刚刚编辑' : `${index + 1} 天前`}</span></footer></div>
      </article>)}</div>
      <div className="library-bottom"><div><Sparkles size={18} /><span><b>今日写作</b><small>1,842 字 · 连续创作 12 天</small></span></div><blockquote>“故事不是被发明的，它只是等待被发现。”</blockquote></div>
    </div>
  </section>
}

type WorkspaceProps = {
  theme: Theme; setTheme: (t: Theme) => void; manuscript: string; setManuscript: (v: string) => void
  immersive: boolean; setImmersive: (v: boolean) => void; sound: boolean; setSound: (v: boolean) => void
  leftOpen: boolean; setLeftOpen: (v: boolean) => void; rightOpen: boolean; setRightOpen: (v: boolean) => void
  streaming: boolean; runAgent: () => void; commitMode: CommitMode; setCommitMode: (v: CommitMode) => void; onBack: () => void
}

function Workspace(p: WorkspaceProps) {
  return <section className="workspace">
    <header className="workspace-header"><div className="workspace-title"><button className="icon-button" onClick={p.onBack} aria-label="返回作品库"><ArrowLeft size={17} /></button><Brand /><span className="divider" /><div><b>烬海回声</b><small>第 18 章 · 雾港来信</small></div></div><div className="workspace-tools"><span className="save-state"><i />已保存</span><ThemeMenu theme={p.theme} setTheme={p.setTheme} /><button className={`ghost-button ${p.sound ? 'active' : ''}`} onClick={() => p.setSound(!p.sound)}>{p.sound ? <Volume2 size={15} /> : <VolumeX size={15} />}玉牌轻碰</button><button className={`focus-button ${p.immersive ? 'active' : ''}`} onClick={() => p.setImmersive(!p.immersive)}><Focus size={16} />{p.immersive ? '退出沉浸' : '沉浸模式'}</button></div></header>
    <div className={`workspace-body ${p.leftOpen ? '' : 'left-closed'} ${p.rightOpen ? '' : 'right-closed'}`}>
      <aside className="left-sidebar"><div className="sidebar-top"><button className="icon-button" onClick={() => p.setLeftOpen(false)}><Menu size={17} /></button><button className="add-chapter"><Plus size={15} />新章节</button></div><nav>
        <p>创作</p><button className="active"><PenLine size={16} />正文写作<span>18</span></button><button><BookOpen size={16} />卷章大纲</button><p>故事</p><button><Users size={16} />人物档案<span>12</span></button><button><Network size={16} />关系场</button><button><Library size={16} />世界设定</button><p>智能</p><button><WandSparkles size={16} />AI 导演<i /></button><button><FileText size={16} />Prompt 资产</button>
      </nav><div className="chapter-list"><div><span>第一卷 · 潮汐失语</span><ChevronDown size={14} /></div>{['17 失事名单','18 雾港来信','19 无线电静默','20 回声的主人'].map((c, i) => <button className={i === 1 ? 'active' : ''} key={c}><span>{c}</span>{i === 0 && <CircleCheck size={13} />}{i > 1 && <small>待写</small>}</button>)}</div></aside>
      {!p.leftOpen && <button className="rail-toggle left" onClick={() => p.setLeftOpen(true)} aria-label="展开左栏"><Menu size={16} /></button>}
      <article className="manuscript-area"><div className="paper"><div className="chapter-kicker">第一卷 · 潮汐失语</div><input className="chapter-title" defaultValue="第十八章　雾港来信" aria-label="章节标题" /><div className="chapter-rule"><span /><i>18</i><span /></div><textarea value={p.manuscript} onChange={e => p.setManuscript(e.target.value)} spellCheck={false} aria-label="正文编辑器" /><div className="paper-footer"><span>{p.manuscript.replace(/\s/g, '').length} 字</span><span>预计阅读 4 分钟</span></div></div>{p.streaming && <div className="stream-indicator"><span className="stream-orb" /><div><b>AI 正在续写正文</b><small>正在保持沈砚视角 · 克制悬疑语气</small></div><button onClick={p.runAgent}><Pause size={14} />暂停</button></div>}</article>
      {!p.rightOpen && <button className="rail-toggle right" onClick={() => p.setRightOpen(true)} aria-label="展开右栏"><Bot size={16} /></button>}
      <aside className="right-sidebar"><div className="inspector-title"><div><span className="agent-mark"><Bot size={16} /></span><span><b>AI 创作副驾</b><small>{p.streaming ? '正在生成…' : '上下文已就绪'}</small></span></div><button className="icon-button" onClick={() => p.setRightOpen(false)}><X size={16} /></button></div><div className="context-card"><div><span>CONTEXT PACK</span><small>健康度 92%</small></div><div className="context-tags"><i>沈砚 · 当前视角</i><i>雾港 · 场景</i><i>远星号 · 核心伏笔</i><i>+ 8 条记忆</i></div></div><div className="agent-section"><p>下一步建议</p><div className="suggestion"><span>01</span><div><b>推进未知威胁</b><small>让声音来源靠近，但暂不揭示实体。</small></div></div><div className="suggestion"><span>02</span><div><b>回收失踪伏笔</b><small>广播频段与三年前事故形成弱连接。</small></div></div></div><div className="agent-section"><p>导演授权</p><div className="segmented">{([['manual','逐次审批'],['rules','规则审批'],['auto','全自动']] as const).map(([id, label]) => <button key={id} className={p.commitMode === id ? 'active' : ''} onClick={() => p.setCommitMode(id)}>{label}</button>)}</div><small className="mode-help">{p.commitMode === 'manual' ? '每次变更都由你确认。' : p.commitMode === 'rules' ? '低风险变更自动通过，高影响变更停下询问。' : 'AI 按授权书持续推进，并保留回滚点。'}</small></div><div className="agent-run"><button className="primary-button" onClick={p.runAgent}>{p.streaming ? <><Pause size={16} />暂停生成</> : <><Play size={16} />续写下一段</>}</button><button className="secondary-button"><Sparkles size={15} />生成 3 个候选</button></div></aside>
    </div>
    <footer className="state-diff"><div><GitCommitHorizontal size={16} /><span><b>State Diff</b><small>正文尚有 1 处候选变更</small></span></div><div className="diff-items"><span><i className="plus">+</i>伏笔 · 陌生频段</span><span><i>~</i>沈砚 · 警觉度上升</span></div><button>审阅并 Commit</button></footer>
  </section>
}

function NewBookDialog({ onClose, onCreate }: { onClose: () => void; onCreate: () => void }) {
  return <div className="modal-backdrop" onMouseDown={e => e.target === e.currentTarget && onClose()}><div className="new-book-dialog"><div className="dialog-heading"><div><p className="eyebrow">NEW STORY</p><h2>这一次，想写一个怎样的故事？</h2></div><button className="icon-button" onClick={onClose}><X size={18} /></button></div><div className="creation-paths"><button className="active"><Sparkles size={20} /><b>从一个想法开始</b><small>AI 和你一起搭建故事基石</small></button><button><FileText size={20} /><b>导入已有大纲</b><small>自动识别结构与人物关系</small></button><button><Bot size={20} /><b>交给 AI 导演</b><small>设置边界后持续自动推进</small></button></div><label>一句话想法<textarea defaultValue="一艘失踪三年的科考船，突然开始向港口发送只属于一名调查员的私人记忆。" /></label><div className="quick-fields"><label>主要类型<select defaultValue="悬疑"><option>悬疑</option><option>科幻</option><option>奇幻</option><option>现实</option></select></label><label>目标篇幅<select defaultValue="长篇"><option>长篇</option><option>中篇</option><option>短篇</option></select></label><label>读者方向<select defaultValue="通用"><option>通用</option><option>男频</option><option>女频</option></select></label></div><footer><button className="secondary-button" onClick={onClose}>稍后再说</button><button className="primary-button" onClick={onCreate}>生成故事基石<ArrowLeft className="arrow-forward" size={16} /></button></footer></div></div>
}

declare global { interface Window { webkitAudioContext?: typeof AudioContext } }

export default App

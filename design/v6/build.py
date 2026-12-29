"""Builds ../PMO_Design_V6.html (one self-contained preview file) from tokens.css, components.css and the
sample data and rules of ../src_v5.html. Run: python build.py"""
import base64, os
H = os.path.dirname(os.path.abspath(__file__))
R = lambda *p: os.path.join(H, *p)
txt = lambda p: open(p, encoding='utf-8').read()
b64 = lambda p: base64.b64encode(open(p, 'rb').read()).decode()
src = txt(R('..', 'src_v5.html'))
js = src[src.index('const LOGO='):src.index('</script></body>')]


def cut(a, b, new):
    global js
    i = js.index(a); j = js.index(b, i)
    js = js[:i] + new + js[j:]


def rep(a, b):
    global js
    assert a in js, a
    js = js.replace(a, b)


# ---------------------------------------------------------------- shared pieces
rep('<section class="sec"><h2>${t}</h2>', '<section class="sec card"><h2>${t}</h2>')
rep('--k:#DCDFEE', '--k:var(--track)'); rep('--k:var(--red)', '--k:var(--bad)')
rep("'Technical Review','Plan Check'", "'Technical review','Plan check'")
cut("return `<aside class=\"gate\"", "</aside>`}", r'''let ok=g[1].filter(x=>x[0]).length;return `<aside class="gate card"><h2>${p.na?'Not awarded':p.st===8?'Project closed':'Before '+SN[p.st+1].toLowerCase()}</h2><small>${p.st===8||p.na?'Read-only. All records are kept.':`${ok} of ${g[1].length} ready. Now with ${g[0]}.`}</small>${p.st===8||p.na?'':`<div class="mt"><i style="width:${ok/g[1].length*100}%"></i></div>`}<ul>${g[1].map(x=>`<li class="${x[0]?'y':''}">${x[1]}</li>`).join('')}</ul>${g[2]}''')

cut('const line=(l,r)', 'function dash()', r'''const NAV=[['home','Projects'],['dash','Dashboard','rep'],['hours','My hours','log'],['reports','Reports','rep']],NAV2=[['notif','Notifications','all'],['log','Audit trail','audit'],['admin','Users and roles','admin']];
const at=i=>(i+.5)/9*100,DAY=864e5,gap=d=>Math.round((new Date(TODAY)-new Date(d))/DAY);
const pv=()=>`<div class="pv"><span>Design preview, sample data</span><label>View as <select id="role">${Object.entries(ROLES).map(([k,r])=>`<option value="${k}" ${k===role?'selected':''}>${r[0]}</option>`).join('')}</select></label><button data-go="kit">Design system</button><button data-go="login">Login page</button></div>`;
function frame(icon,t,sub,acts_,b,tools='',back=''){return `${pv()}<header class="bar"><div class="wrap"><button class="logo" data-go="home" aria-label="ClinMax PMO, all projects"><img src="${LOGO}" alt="ClinMax"></button><nav aria-label="Main">${NAV.filter(n=>!n[2]||can(n[2])).map(n=>`<button class="${page===n[0]||(n[0]==='home'&&['proj','review'].includes(page))?'on':''}" data-go="${n[0]}">${n[1]}</button>`).join('')}</nav><button class="ask" data-act="pal" aria-label="Search or ask">${ic('find')}<span>Search or ask a question</span><kbd>Ctrl K</kbd></button><details class="me"><summary aria-label="Account menu">${me().split(' ').map(x=>x[0]).join('')}</summary><div><p><b>${me()}</b>${ROLES[role][0]}</p>${NAV2.filter(n=>can(n[2])).map(n=>`<button data-go="${n[0]}">${n[1]}</button>`).join('')}<button data-go="login">Log out</button></div></details></div></header>
<main class="wrap">${back}<div class="hd"><div><h1>${t}</h1>${sub?`<p>${sub}</p>`:''}</div><div class="ac">${acts_}</div></div>${tools}<div class="body">${b}</div></main>`}
const shell=(t,s,b)=>frame('',t,s,'',b);
const empty=(t,d,b='')=>`<div class="empty">${ic('find')}<b>${t}</b>${d}<br>${b}</div>`;
// state of a project where it stands: late is red, at risk is amber
const tone=p=>{let c=cs(p,p.st)[0];return c==='bad'&&!p.ms.some(late)?'wrn':c};
const PH='<div class="ph p0">Win the work</div><div class="ph p1">Deliver</div><div class="ph p2">Close</div>';
// the route: with counts for all projects, or with one project's progress
const routeAll=v=>`<div class="rtw"><div class="rt rtb">${PH}${SN.map((s,i)=>{let n=v.filter(p=>p.st===i).length;return `<button class="st st0 d ${i?'':'f'} ${n?'has':''}" data-act="stage" data-s="${i}" aria-label="${s}: ${pl(n,'project')}. Show only these"><i>${n}</i><span>${s}</span></button>`}).join('')}</div></div>`;
const routeOne=p=>`<div class="rtw big"><div class="rt">${PH}${SN.map((s,i)=>{if(p.na&&i>4)return '<span></span>';let cur=i===p.st,k=cur?(tone(p)):i<p.st?'ok':'';return `<button class="st ${i?'':'f'} ${i<=p.st?'d':''} ${k} ${tab===i?'sel':''}" ${i>p.st?'disabled':`data-p="${p.id}" data-tab="${i}"`} ${cur?'aria-current="step"':''}><i>${k&&k!=='go'?ic(k==='wrn'?'bad':k):''}</i><span>${s}</span><small>${TM[i]}</small></button>`}).join('')}</div></div>`;
const track=p=>{let end=p.na?4:8,x=at(p.st);return `<span class="tr"><i style="width:${at(end)-at(0)}%"></i>${p.st?`<i class="d" style="width:${x-at(0)}%"></i>`:''}${SN.map((s,i)=>i===p.st||i>end?'':`<u style="left:${at(i)}%"></u>`).join('')}<em class="${tone(p)}" style="left:${x}%;--x:${x}%">${p.na?'Not awarded':SN[p.st]}${p.st===6?' '+prog(p)+'%':''}</em></span>`};
function home(){let v=vis().slice().sort((a,b)=>a.st-b.st||hot(b)-hot(a)),m=moves(),h=v.filter(hot).length,ac=v.filter(p=>p.st<8&&!p.na).length,up=v.filter(p=>p.st===6).flatMap(p=>p.ms.map((m,i)=>({p,m,i}))).filter(x=>!done(x.m)).sort((a,b)=>a.m.en<b.m.en?-1:1).slice(0,3);
let task=(x,i)=>`<div class="li ${i?'':'first'}"><div><b>${x[3]}</b><small>${P[x[1]-1].name}${i?'':'. '+x[4]}</small></div><button class="${i?'lnk':'btn n'}" ${go(x)}>${x[5]}</button></div>`;
return frame('',`${pl(ac,'active project')}${h?`, ${h} ${h===1?'needs':'need'} attention`:', all on track'}`,'Thursday 24 December 2026',can('intake')?`<button class="btn" data-act="new">${ic('plus')}New project</button>`:'',
`<div class="duo"><section class="card"><h2>For you</h2>${m.length?m.slice(0,3).map(task).join('')+(m.length>3?`<details><summary>${m.length-3} more</summary>${m.slice(3).map(x=>task(x,1)).join('')}</details>`:''):'<p class="mu">Nothing is waiting for you.</p>'}</section>
<section class="card"><h2>Next milestones</h2>${up.map(({p,m})=>`<div class="li"><div class="dt ${late(m)?'late':''}" style="flex:none"><b>${+m.en.slice(8)}</b>${D(m.en).split(' ')[1]}</div><div><button data-p="${p.id}" data-tab="6"><b>${m.n}</b></button><small>${p.name}</small></div>${late(m)?tag(pl(gap(m.en),'day')+' late','r1'):`<span class="mu">in ${pl(-gap(m.en),'day')}</span>`}</div>`).join('')||'<p class="mu">No open milestones.</p>'}</section></div>
<section class="card" aria-label="Projects on the route"><div class="sr"><h2 id="rt">All projects</h2><input type="hidden" id="rs" value=""><button class="lnk" id="rx" data-act="clr" hidden>Show all</button><input id="rq" placeholder="Find a project" aria-label="Find a project"><select id="rc" aria-label="Client"><option value="">All clients</option>${[...new Set(v.map(p=>p.client))].sort().map(c=>`<option>${c}</option>`).join('')}</select></div>
<div class="g hdg"><span class="mu">Project</span>${routeAll(v)}<span class="mu">Waiting for</span></div>
${v.map(p=>`<button class="g rw" data-p="${p.id}" data-c="${p.client}" data-s="${p.st}" data-q="${(p.name+p.code+p.client).toLowerCase()}"><span class="n"><b>${p.name}</b><small>${p.client}</small></span>${track(p)}<span class="wt ${p.ms.some(late)?'red':''}">${wait(p)}</span></button>`).join('')}<div id="none" hidden>${empty('No projects match','Try another name, client or stage.',btn('Show all projects','clr','o'))}</div></section>`)}
''')

# ---------------------------------------------------------------- dashboard: four questions
cut('function dash()', 'V[6]=p=>', r'''const dl=r=>`<dl>${r.map(x=>`<div><dt>${x[0]}</dt><dd>${x[1]}</dd></div>`).join('')}</dl>`,qn=(q,a,z,r)=>`<section class="card"><h2>${q}</h2><p class="an">${a}</p><div class="vz">${z}</div>${dl(r)}</section>`;
const seg=a=>`<div class="seg">${a.filter(x=>x[1]).map(x=>`<i style="flex:${x[1]};--c:${x[2]}" title="${x[0]}: ${x[3]||x[1]}"></i>`).join('')}</div><div class="key">${a.map(x=>`<span style="--k:${x[2]}">${x[0]} ${x[3]||x[1]}</span>`).join('')}</div>`;
function dash(){let v=vis(),ms=v.flatMap(p=>p.ms.map(m=>({p,m}))),n=s=>ms.filter(x=>x.m.s===s).length,ex=v.filter(p=>p.st>=6),w=v.filter(p=>p.wo),a=S(ex,pa),b=S(ex,pp),fo=S(ex,pf),mx=Math.max(1,...ex.flatMap(p=>[pp(p),pa(p)])),rk=ms.filter(({m})=>late(m)||ha(m)>hp(m)||(!done(m)&&m.pr&&fc(m)>hp(m)*1.1)),od=ms.filter(x=>late(x.m)).length,pipe=v.filter(p=>p.st<5&&!p.na).length,cnt=SN.map((s,i)=>v.filter(p=>p.st===i).length),cm=Math.max(1,...cnt),ap=S(w,p=>p.appr),sp=S(w,cost);
return frame('','Dashboard','Thursday 24 December 2026',btn('Export','demo','o'),`<div class="qs">${
qn('Is new work coming in?',`${pl(pipe,'project')} on the way to award`,`<div class="cols">${SN.map((s,i)=>`<div title="${s}: ${cnt[i]}"><b>${cnt[i]}</b><i class="${cnt[i]?'':'z'}" style="height:${cnt[i]?cnt[i]/cm*38:2}px"></i><span>${s.replace('Technical review','Review').replace('Plan check','Plan')}</span></div>`).join('')}</div>`,[['Total',v.length],['Active',v.filter(p=>p.st<8&&!p.na).length],['Awarded',w.length],['Not awarded',v.filter(p=>p.na).length],['In execution',cnt[6]],['In closeout',cnt[7]],['Closed',cnt[8]]])}${
qn('Are we on time?',od?`${pl(od,'milestone')} overdue`:'Every milestone is on time',seg([['Completed',n('Completed'),'var(--brand)'],['In progress',n('In Progress'),'#8790CC'],['Pending',n('Not Started')+n('On Hold'),'var(--track)']]),[['Milestones',ms.length],['Completed',n('Completed')],['Pending',n('Not Started')+n('On Hold')],['Overdue',`<span class="${od?'red':''}">${od}</span>`],['Completion',ms.length?Math.round(n('Completed')/ms.length*100)+'%':'–']])}${
qn('Are we within the planned hours?',b?fo>b?`Heading ${Math.round((fo-b)/b*100)}% over plan`:'Yes, forecast is within plan':'No hours recorded yet',`${hb(b,a,fo)}${a>b?key():key().replace(/<span style="--k:var\(--bad\)">.*?<\/span>/,'')}`,[['Planned',f(b)+' h'],['Actual',f(a)+' h'],['Remaining',f(b-a)+' h'],['Variance',vr(b,a)],['Forecast at completion',f(fo)+' h']])}${
can('money')?qn('Are we within budget?',`${usd(ap-sp)} left of ${usd(ap)}`,seg([['Spent',sp,'var(--brand)',usd(sp)],['Left',Math.max(0,ap-sp),'var(--track)',usd(ap-sp)]]),[['Proposed',usd(S(v,p=>p.prop||0))],['Approved',usd(ap)],['Actual',usd(sp)],['Awaiting financial closeout',cnt[7]]]):''}</div>`+
sec('Hours by project',key(0)+tbl(['Project','>Planned','>Actual','>Remaining','>Variance','Hours used'],ex.map(p=>[`<button class="lnk" data-p="${p.id}">${p.name}</button>`,f(pp(p)),f(pa(p)),f(pp(p)-pa(p)),vr(pp(p),pa(p)),`<div style="min-width:180px">${hb(pp(p),pa(p),0,mx)}</div>`])))+sec('Milestones to watch',rk.length?tbl(['Milestone','Project','Status','Due','>Planned','>Actual','>Forecast'],rk.map(({p,m})=>[`<button class="lnk" data-p="${p.id}" data-tab="6">${m.n}</button>`,p.name,`${late(m)?tag('Overdue','r1'):''} ${ha(m)>hp(m)?tag('Over hours','y'):!done(m)?tag('At risk','y'):''}`,D(m.en),f(hp(m)),f(ha(m)),f(fc(m))])):'<p class="mu">Nothing to watch right now.</p>'))}
''')

# ---------------------------------------------------------------- project
cut('V[6]=p=>', 'function review()', r'''V[6]=p=>{let q=p.ms.filter(m=>!done(m)&&m.pr&&fc(m)>hp(m)*1.1),mx=Math.max(...p.ms.flatMap(m=>[hp(m),ha(m),m.pr?fc(m):0]))*1.02;
return `<div class="card sec fg"><div><b>${prog(p)}%</b>complete</div><div><b>${f(pa(p))} h</b>used of ${f(pp(p))} h</div><div><b>${f(pp(p)-pa(p))} h</b>remaining</div>${p.st===6?`<div><b class="${pf(p)>pp(p)*1.1?'red':''}">${f(pf(p))} h</b>forecast</div>`:''}</div>${q.length&&p.st===6?`<div class="note">${q.map(m=>`<b>${m.n} is heading over plan.</b> ${m.pr}% done with ${Math.round(ha(m)/hp(m)*100)}% of its hours used. Forecast ${f(fc(m))} h, planned ${f(hp(m))} h.`).join('<br>')}</div>`:''}<section class="sec card"><h2>Milestones</h2>${key(p.st===6)}${p.ms.map((m,i)=>`<div class="ms"><div class="m">${ic('ch','ch '+(openM===i?'o':''))}<div><button data-act="open" data-i="${i}" aria-expanded="${openM===i}"><b>${m.n}</b></button><small>${done(m)?'Completed '+D(m.done):late(m)?`<span class="red">Due ${D(m.en)}, ${pl(gap(m.en),'day')} late</span>`:(m.pr?m.pr+'% done, due ':'Not started, due ')+D(m.en)}</small></div>${hb(hp(m),ha(m),!done(m)&&m.pr?fc(m):0,mx)}<div class="h"><b>${f(ha(m))}</b> of ${f(hp(m))} h<small>${vr(hp(m),ha(m))}</small></div><div class="x">${p.st===6&&can('ms')&&!done(m)?`<button class="lnk" data-act="done" data-i="${i}">Complete</button>`:''}</div></div>${openM===i?`<div class="ppl">${tbl(['Role','Person','>Planned','>Actual','>Remaining','>Variance'],m.r.map(x=>[x.role,nm(x.who),f(x.p),f(x.a),f(x.p-x.a),vr(x.p,x.a)]))}</div>`:''}</div>`).join('')}</section>`};
function proj(){let p=P[pid-1];if(typeof tab==='number'&&tab>p.st)tab=p.st;let x=tab==='files'?files(p):tab==='hist'?sec('History',ledger(acts.filter(a=>a[3]===p.id))):V[tab](p);
return frame('',p.name,`${p.client}, ${p.code}`,btn('Documents','files','o')+btn('History','hist','o'),`<div class="pr">${gate(p)}<div>${x}</div></div>`,`<section class="card sec" aria-label="Project route">${routeOne(p)}</section>`,'<button class="bk" data-go="home">← All projects</button>')}
''')

# ---------------------------------------------------------------- login, design system page
cut('const login=', 'const PG=', r'''const login=()=>`${pv()}<div class="lgin"><form class="card" onsubmit="return false"><img src="${LOGO}" alt="ClinMax"><h1>Project Management Office</h1><p class="mu">Every project, from first request to close.</p><div class="fm"><label>Username<input id="lu" autocomplete="off"></label><label>Password<input id="lp" type="password" autocomplete="off"></label></div><button class="btn" data-go="home" style="width:100%">Sign in</button><p class="mu" style="margin-top:16px;font-size:14px">Forgot your password? Ask your administrator.</p></form></div>`;
const kit=()=>frame('','Design system','The parts every page is built from','',`<div class="kit"><section class="card"><h2>Colours</h2><br><div class="sw">${[['Ink','--ink'],['Text','--ink-2'],['Line','--line'],['Canvas','--canvas'],['Brand','--brand'],['Brand tint','--brand-tint'],['Done','--ok'],['At risk','--warn-tint'],['Late','--bad']].map(c=>`<div><i style="background:var(${c[1]})"></i>${c[0]}</div>`).join('')}</div></section>
<section class="card"><h2>Type</h2><br><p style="font-size:var(--t-2xl);font-weight:600;letter-spacing:-.02em">Page title 30</p><p style="font-size:var(--t-xl);font-weight:600">Key figure 22</p><p style="font-size:var(--t-lg);font-weight:600">Section 17</p><p>Body 15</p><p class="mu" style="font-size:var(--t-xs)">Label 12.5</p></section>
<section class="card"><h2>Buttons</h2><br><div class="row">${btn('Primary','demo')}${btn('Secondary','demo','o')}<button class="btn" disabled>Disabled</button><button class="btn busy">Loading</button><button class="lnk" data-act="demo">Link</button></div><br><div class="row">${tag('Not started')}${tag('In progress','b')}${tag('Completed','g')}${tag('At risk','y')}${tag('Overdue','r1')}</div></section>
<section class="card"><h2>Fields</h2><div class="fm"><label>Normal<input placeholder="Type here"></label><label>With an error<input class="inv" value="30"><span class="err">A day can hold 0 to 24 hours in total.</span></label></div></section>
<section class="card"><h2>Loading</h2><div class="sk" style="width:60%"></div><div class="sk"></div><div class="sk" style="width:85%"></div></section>
<section class="card">${empty('No documents yet','Upload a Word, Excel or PDF file to start.',btn('Upload','new','o'))}</section>
<section class="card"><h2>Something went wrong</h2><p class="mu">We could not read this file. It may be password protected. Your original is safe.</p><br>${btn('Try again','demo','o')}</section>
<section class="card"><h2>Route positions</h2><br>${[2,0,1].map(i=>track(P[[4,0,1][i]])).join('<br>')}<br>${track(P[7])}<br>${track(P[8])}</section></div>`);
''')
rep('const PG={home,', 'const PG={kit,home,')

# ---------------------------------------------------------------- hours: empty days named, error shown at the table
rep("<div class=\"fm\"><label>Activity", "<p class=\"err\" id=\"herr\" role=\"alert\"></p>${tot.some(t=>!t)?`<div class=\"note\" style=\"margin-top:16px\"><b>No hours yet for ${DY.filter((_,i)=>!tot[i]).map(d=>new Date(d+'T00:00').toLocaleDateString('en-GB',{weekday:'long'})).join(' and ')}.</b> Fill them in, or leave them empty if you did not work.</div>`:''}<div class=\"fm\"><label>Activity")
rep("t.value=o||'';return toast('A day can hold 0 to 24 hours in total.')", "t.value=o||'';let e=$('#herr');if(e)e.textContent='A day can hold 0 to 24 hours in total. The old value was kept.';return toast('A day can hold 0 to 24 hours in total.')")
rep(":'<p>You have no open milestones this week.</p>'", ":`<section class=\"card\">${empty('Nothing to record','You have no open milestones this week.')}</section>`")
rep("'<p>No hours match these filters.</p>'", "`<section class=\"card\">${empty('No hours match','Change or remove a filter.',btn('Clear filters','cf','o'))}</section>`")
rep("G.length?key(0)+tbl(", "G.length?sec('Hours by '+by.toLowerCase(),key(0)+tbl(")
rep("vr(b,a),'']])):", "vr(b,a),'']]))):")

# ---------------------------------------------------------------- behaviour
rep('<div class="fm" style="gap:56px;margin:0"><div>', '<div class="two"><div>')
rep("demo:()=>toast('This works in the real system. The preview saves nothing.')", "demo:b=>{let t='This works in the real system. The preview saves nothing.';if(!b||!b.classList)return toast(t);b.classList.add('busy');setTimeout(()=>{b.classList.remove('busy');toast(t)},600)}")
rep('<label>Decision<select>', '<label>Decision<select id="ad">'); rep('<input placeholder="WO-2026-...">', '<input id="ar" placeholder="WO-2026-..."><span class="err" id="ae" role="alert"></span>')
rep("${btn('Record','demo')}", "${btn('Record','rec')}")
rep("A.clr=()=>", "A.cf=()=>{flt={};draw()};A.rec=b=>{let bad=$('#ad').value==='Awarded'&&!$('#ar').value.trim();$('#ar').classList.toggle('inv',bad);$('#ae').textContent=bad?'An award needs the signed Work Order or Purchase Order reference.':'';if(bad)$('#ar').focus();else{$('#dlg').close();toast('Decision recorded. The preview saves nothing.')}};\nA.clr=()=>")
rep("$$('.st0').forEach(b=>b.classList.toggle('on',b.dataset.s===s))", "$$('.st0').forEach(b=>b.classList.toggle('sel',b.dataset.s===s))")
rep("c=$('.big .sel')||$('.big .c')", "c=$('.big .sel')||$('.big [aria-current]')")

css = "@font-face{font-family:Figtree;src:url(data:font/woff2;base64,%%FONT%%) format('woff2');font-weight:300 900;font-display:swap}\n" + txt(R('tokens.css')) + txt(R('components.css'))
html = '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ClinMax PMO</title><style>' + css + '</style></head><body><div id="root"></div><dialog id="dlg"></dialog><dialog id="pal"></dialog><div id="toast" role="status" class="tst"></div><script>\n' + js + '</script></body></html>'
html = html.replace('%%FONT%%', b64(R('figtree-latin-wght-normal.woff2')))
S = R('..', '..', 'web', 'static', 'web')
html = html.replace('%%LOGO%%', 'data:image/png;base64,' + b64(os.path.join(S, 'clinmax_logo.png'))).replace('%%LOGOW%%', '')
open(R('..', 'PMO_Design_V6.html'), 'w', encoding='utf-8').write(html)
print('ok', len(html))

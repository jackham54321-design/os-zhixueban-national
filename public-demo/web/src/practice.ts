import { samples, fields, traceTitles, rules, simulate, compare, parseWork,
  type TraceKind, type TraceSheet, type Run } from "./workTraces";
import {adaptation,evidenceLine,traceFeedback,verifyTransfer,decision,focusFor,nextMove,topic,transfer,type Focus} from "./traceCoach";
import {node,paintRace,remaining} from "./cpuRace";
import {appointment,planNext,skills,updatePlan,type Appointment} from "./practicePlan";

const get=<T extends HTMLElement=HTMLElement>(q:string)=>document.querySelector<T>(q)!;
const form=get<HTMLFormElement>("form"), panel=get("#board"), error=get("#error");
const controls=get("#fields"),tabs=get("nav"),plans=get("#plans");
const work=()=>get<HTMLInputElement>('[name="work"]');
const values=():Record<string,string>=>Object.fromEntries(
  Array.from(controls.querySelectorAll("input"),el=>[el.name,el.value]));
function action(parent:HTMLElement,label:string,fn:()=>void,cls=""){
  const b=node(parent,"button",cls,label);b.type="button";b.onclick=fn;return b;
}
function visit(el:HTMLElement){
  el.focus({preventScroll:true});
  if(el.getBoundingClientRect().top<0||el.getBoundingClientRect().bottom>innerHeight)
    el.scrollIntoView({block:"start"});
}
let kind:TraceKind="cpu", fresh=false, review:Appointment|undefined;
let earlier="";
let seed=Math.floor(Math.random()*30000), submitted=false, showingResult=false;
function progress(index:number){
  get("#rail").querySelectorAll("li").forEach((el,i)=>{
    el.classList.toggle("past",i<index);
    if(i===index)el.setAttribute("aria-current","step");else el.removeAttribute("aria-current");
  });
}
const intros={
  cpu:["短任务来了，要不要换人？","A 先运行，B 和 C 先后到达。这份作答让 A 一口气跑完。短任务到达时，它真的不用让位吗？"],
  sync:["等待的人去哪了？","依次执行申请与释放。记录每步的信号量，找出第一次有人必须等待的时刻。"],
  disk:["离得最近，就该先去吗？","从起始磁道出发，看看第一次选择是否符合给定的方向。"]
};
function guide(example=false){
  showingResult=false;
  get("main").classList.remove("finished");
  progress(fresh?2:0);
  panel.replaceChildren();
  node(panel,"small","eyebrow",fresh?"独立作答":"想一想");
  node(panel,"h2","",fresh?"这一次，先自己算":intros[kind][0]);
  if(fresh){
    node(panel,"p","",kind==="cpu"?"依次点进程名，每换一次人就记一段。连续运行只记一次。":"把每一步依次填进作答栏。核对后才展开推演。");
    return;
  }
  node(panel,"p","",example?intros[kind][1]:"按你填的条件重新推演，写完后点「逐步核对」。");
  if(example&&kind==="cpu"){
    const jobs=simulate(kind,samples.cpu).jobs!;
    const plot=node(panel,"div","arrival");
    node(plot,"small","","进程到达时刻与所需时长");
    for(const [i,j] of jobs.entries()){
      const line=node(plot,"div","job");
      node(line,"b","ink-"+i,j.id);
      node(line,"span","","时刻 "+j.arrival+" 到达");
      node(line,"strong","",j.duration+" 个单位");
    }
  }
  node(panel,"p","hint",rules[kind]);
}
function load(sheet:TraceSheet,drill=false,due?:Appointment){
  if(!drill||due)earlier="";
  kind=sheet.kind;fresh=drill;review=due;submitted=false;
  for(const b of tabs.querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.kind===kind));
  controls.replaceChildren();error.textContent="";
  get("#name").textContent=due?"到期复练":drill?"无提示新题":"可编辑的示例";
  get("#submit").textContent=drill?"核对我的答案":"逐步核对";
  for(const [key,title] of Object.entries(fields[kind])){
    const input=node(node(controls,"label","",title),"input","");
    input.name=key;input.value=sheet.fields[key];input.maxLength=512;
    input.readOnly=drill&&key!=="work";input.spellcheck=false;
    if(input.readOnly){
      input.hidden=true;
      node(input.parentElement!,"span","given",input.value);
    }
  }
  if(drill){
    const tokens=kind==="cpu"?sheet.fields.jobs.split(";").map(s=>s.trim().split(":")[0]).sort():
      kind==="disk"?sheet.fields.requests.split(" "):[];
    if(tokens.length){
      const row=node(controls,"div","tokens");
      for(const tok of [...new Set(tokens)])action(row,tok,()=>{
        work().value=(work().value.trim()+" "+tok).trim();edit();
      });
      action(row,"退一步",()=>{work().value=work().value.trim().split(/\s+/).slice(0,-1).join(" ");edit()});
    }
  }
  guide(!drill);
  if(drill)visit(form);
}
function edit(){error.textContent="";guide()}
function reset(k:TraceKind){load({kind:k,fields:samples[k]})}
for(const k of Object.keys(traceTitles) as TraceKind[])action(tabs,traceTitles[k],()=>reset(k)).dataset.kind=k;
get("#reset").onclick=()=>reset(kind);
form.oninput=edit;

const stamp=(ms:number)=>new Date(ms).toLocaleString("zh-CN",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false});
function refreshPlans(){
  plans.replaceChildren();
  try{
    const list=skills.map(appointment).filter((r):r is Appointment=>!!r).sort((a,b)=>a.due-b.due);
    for(const item of list){
      const card=node(plans,"div","date-card");
      const label=node(card,"div","");
      node(label,"strong","",topic(item.skill));
      const due=item.due<=Date.now();
      node(label,"small","",(due?"现在可以复练":"下次 "+stamp(item.due))+" · "+(item.focus==="apply"?"独立换题":item.focus==="contrast"?"再辨规则":"先补关键一步"));
      if(due)action(card,"开始复练",()=>{
        seed=Math.max(seed,item.seed);
        load(transfer(item.skill,item.seed,item.focus,true),true,item);
      },"primary");
      action(card,"取消复练",()=>{
        if(updatePlan(item.skill,item))refreshPlans();
        else node(card,"small","","计划有变，请重新打开。");
      });
    }
  }catch{node(plans,"small","","浏览器无法读取复练安排，仍可正常练习。")}
}
function offer(parent:HTMLElement,run:Run,focus:Focus){
  const card=node(parent,"div","follow");
  node(card,"strong","",focus==="apply"?"下次再做一次，看能否记住。":"先巩固关键一步，再做完整新题。");
  node(card,"p","",focus==="apply"?"第一次隔天练，按时独立通过后，间隔延长到 3 天、7 天。":nextMove(run.skill,focus));
  let before:Appointment|undefined;
  try{before=appointment(run.skill)}catch{node(card,"small","","当前无法保存计划。");return}
  const current=review;
  if(before&&!current){node(card,"small","","已有这项复练，保留原日期。");return}
  if(current&&JSON.stringify(current)!==JSON.stringify(before)){node(card,"small","","原计划已更改，请核对页面上方的安排。");return}
  const now=Date.now();
  const next=planNext(run.skill,focus,(seed+1)%1000000,now,current);
  const days=next?(next.due-now)/86400000:0;
  const choice=node(card,"div","row");
  action(choice,next?"约 "+days+" 天后复练":"完成本轮复练",()=>{
    const ok=updatePlan(run.skill,before,next);
    choice.replaceChildren();
    node(choice,"strong","",ok?next?"已约好 · "+stamp(next.due):"本轮已结束，不再提醒。":"未保存。请检查浏览器存储或其他标签的更改。");
    if(ok){progress(3);refreshPlans()}
  },"primary");
  action(choice,"暂不安排",()=>{choice.replaceChildren();node(choice,"small","","没有更改复练安排。")});
  node(card,"small","","仅本浏览器保存主题、练习类型、题号与时间。到期打开本页即可练习，可取消。");
}
function verifyReason(host:HTMLElement,run:Run,finish:(ok:boolean)=>void){
  const q=verifyTransfer(run);
  if(!q){finish(false);node(host,"p","","未生成条件变化题，本次只核对顺序。");return}
  const card=node(host,"div","probe");
  node(card,"strong","","顺序对了。条件一变呢？");
  node(card,"p","",q.question);
  const buttons=node(card,"div","row");
  for(const choice of q.options)action(buttons,choice,()=>{
    const success=choice===q.expected;
    get("main").classList.add("finished");
    card.className="probe outcome";
    card.replaceChildren(buttons);
    node(card,"small","","刚才的问题 · "+q.question+"　你选了 "+choice);
    buttons.replaceChildren();
    node(buttons,"strong","",(success?"两次判断都对了。":"这次应选 "+q.expected+"。")+q.reason);
    node(card,"p","",evidenceLine(earlier,success,!!review));
    finish(success);
    const title=panel.querySelector("h2")!;
    title.textContent=success?"换了条件，也能判断":"顺序排对了，再看变化的条件";
    const target=node(host,"div","");
    const record=host.querySelector(":scope > .review-actions");
    if(record)host.insertBefore(target,record);
    offer(target,run,success?"apply":"rebuild");
    visit(panel);
  },"primary");
}
function render(run:Run,answers:string[]){
  const {mismatch:at,compatible}=compare(run,answers);
  const correct=at===-1,extra=at===run.steps.length;
  const start=correct?0:Math.min(at,run.steps.length-1),step=run.steps[start];
  const first=fresh&&!submitted;
  showingResult=true;
  if(fresh)submitted=true;
  let focus=focusFor(at,compatible);
  panel.replaceChildren();progress(fresh?2:1);
  node(panel,"small","eyebrow",fresh?first?"新题 · 首次核对":"新题 · 订正":"逐步诊断");
  node(panel,"h2","",correct?"每一步都对上了":extra?"末尾多写了步骤":"第 "+(at+1)+" 步开始不同");
  if(!correct){
    const track=node(panel,"div","track");
    (at===answers.length?[...answers,"缺"]:answers).forEach((x,i)=>node(track,"span",i===at?"different":"",x));
    if(compatible)node(panel,"p","",compatible==="SJF"?
      "整份顺序符合 SJF，先让正在运行的进程做完。题目要求 SRTF，新进程一到就要比较剩余时间。":
      "整份顺序符合 "+compatible+"，题目要求 "+run.skill+"。");
    const note=traceFeedback(run,at,compatible,answers[at]);
    if(note)node(panel,"p","",note);
  }
  const details=node(panel,"div",""),actions=node(panel,"div","row");
  function explain(pos:number){
    details.replaceChildren();
    const s=run.steps[pos];
    node(details,"small","",run.skill+" · 点击任一步看依据");
    const line=node(details,"div","track");
    run.steps.forEach((x,i)=>{
      const b=action(line,x.answer,()=>{explain(i);details.querySelector<HTMLElement>("[aria-current]")?.focus({preventScroll:true})});
      b.setAttribute("aria-label","第 "+(i+1)+" 步 "+x.answer);
      if(i===pos)b.setAttribute("aria-current","step");
    });
    node(details,"strong","","第 "+(pos+1)+" 步 · "+s.title);
    if(!run.jobs)node(details,"p","",s.reason);
    if(!run.jobs)node(details,"p","",s.before);
    if(run.jobs&&s.start!==undefined)paintRace(node(details,"div",""),run.jobs,run.skill==="SRTF",s.start);
    if(run.jobs){
      const source=node(details,"details","history");
      node(source,"summary","","回看原题的运行结果");
      node(source,"p","",s.after+" · 全程"+run.metric);
    }else node(details,"p","hint",s.after+" · 全程"+run.metric);
  }
  if(first&&correct){
    verifyReason(panel,run,ok=>{
      focus=ok?"apply":"rebuild";
      explain(start);
      const bar=node(panel,"div","review-actions");
      const record=node(bar,"details","history");
      node(record,"summary","","查看作答和逐步推演");
      node(record,"p","",answers.join(" → "));
      record.append(details,actions);
      action(bar,"还原示例",()=>reset(kind),"link");
    });
    panel.append(details,actions);
  }else if(correct||extra||fresh)explain(start);
  else{
    node(details,"strong","",step.title);
    const frame=decision(run,start);
    if(frame&&run.jobs)remaining(details,run.jobs,frame.t,run.skill==="SRTF");
    else node(details,"p","",step.before);
    if(!run.jobs)node(details,"p","",nextMove(run.skill,focus));
    const probe=node(details,"div","probe");
    const prompt=kind==="cpu"?"这一段让谁运行？":kind==="disk"?"下一站是哪条磁道？":"此时信号量是多少？";
    node(probe,"strong","",prompt);
    const buttons=node(probe,"div","row");
    function choose(pick:string){
      const ok=pick===step.answer;
      focus=focusFor(at,compatible,ok);
      const message=node(panel,"p","feedback",(ok?"":"你选了 "+pick+"。")+adaptation(run.skill,ok));
      panel.insertBefore(message,details);
      explain(start);visit(panel);
    }
    if(frame){
      for(const task of frame.choices)action(buttons,task.id,()=>choose(task.id),"primary");
    }else{
      const input=node(buttons,"input","guess"); input.setAttribute("aria-label",prompt);input.maxLength=6;
      const attempt=()=>{try{
        const tokens=parseWork(kind,input.value);if(tokens.length!==1)throw Error();
        choose(tokens[0]);
      }catch{input.setCustomValidity("请填这一步的整数。");input.reportValidity()}};
      input.oninput=()=>input.setCustomValidity("");
      input.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();attempt()}};
      action(buttons,"再判断一次",attempt,"primary");
    }
    action(probe,"查看推演依据",()=>{explain(start);visit(panel)},"link");
  }
  if(first&&!correct){offer(panel,run,focus);panel.append(actions)}
  else if(fresh&&!first)node(panel,"small","","订正不算独立通过。换一道新题，再检查一次。");
  action(actions,"合上提示，换一道题",()=>{
    const old=values();
    let next:TraceSheet;
    do{next=transfer(run.skill,++seed,focus)}
    while(Object.keys(next.fields).every(k=>k==="work"||next.fields[k]===old[k]));
    earlier=compatible??"";
    load(next,true);
  },"primary");
  action(actions,"改一改作答",()=>{get("main").classList.remove("finished");work().focus()});
  visit(panel);
}
form.onsubmit=e=>{
  e.preventDefault();error.textContent="";
  if(showingResult){visit(panel);return}
  try{const data=values();render(simulate(kind,data),parseWork(kind,data.work))}
  catch(err){error.textContent=err instanceof Error?err.message:"请核对输入。"}
};
window.addEventListener("storage",refreshPlans);
window.addEventListener("focus",refreshPlans);
window.setInterval(()=>{if(!plans.contains(document.activeElement))refreshPlans()},60000);
refreshPlans();reset("cpu");

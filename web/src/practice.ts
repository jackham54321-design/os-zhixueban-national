import { samples, fields, traceTitles, rules, simulate, compare, parseWork, challenge,
  type TraceKind, type TraceSheet, type Run } from "./workTraces";

const get = <T extends HTMLElement=HTMLElement>(q:string) => document.querySelector<T>(q)!;
const form = get<HTMLFormElement>("form"), panel = get("#board"), error = get("#error");
const controls = get("#fields"), tabs = get("nav");
let kind:TraceKind = "cpu", fresh = false, seed = 0;
const values = ():Record<string,string> => Object.fromEntries(
  Array.from(controls.querySelectorAll("input"), el => [el.name,el.value]));
function put<K extends keyof HTMLElementTagNameMap>(parent:HTMLElement, tag:K, text="", cls="") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  parent.append(el);
  return el;
}
function action(parent:HTMLElement, text:string, fn:()=>void, cls="") {
  const b = put(parent,"button",text,cls);
  b.type = "button";
  b.onclick = fn;
  return b;
}
const prompts = {
  cpu:["短任务来了，要不要换人？","在时刻 2，A 还要运行 5 个时间单位，B 只要 4 个。先猜谁会接着运行。"],
  sync:["等待的人去哪了？","B 请求资源时没有空位。看看等待队列会怎样改变信号量的值。"],
  disk:["离得最近，就该先去吗？","磁头从 50 向大磁道号移动。42 虽近，却在它身后。"]
};
function guide(example=false) {
  panel.replaceChildren();
  put(panel,"h2",fresh?"这次由你来算":prompts[kind][0]);
  put(panel,"p",fresh?"不预填答案。写完所有步骤再核对。":example?prompts[kind][1]:"按题目条件重新推演，填写完整序列后核对。");
  put(panel,"strong","本题规则");
  put(panel,"p",rules[kind]);
  if(example) {
    put(panel,"small","示例作答 · 待核对");
    const line = put(panel,"div","","track");
    for(const x of samples[kind].work.split(" ")) put(line,"span",x);
  }
}
function load(sheet:TraceSheet, drill=false) {
  kind = sheet.kind; fresh = drill;
  for(const b of tabs.querySelectorAll("button")) b.setAttribute("aria-pressed",String(b.dataset.kind===kind));
  controls.replaceChildren();
  error.textContent = "";
  get("#name").textContent = drill?"无提示新题":"可编辑的示例";
  get("#submit").textContent = drill?"核对我的答案":"逐步核对";
  for(const [key,title] of Object.entries(fields[kind])) {
    const input = put(put(controls,"label",title),"input");
    input.name = key;
    input.value = sheet.fields[key];
    input.maxLength = 512;
    input.readOnly = drill && key!=="work";
    input.spellcheck = false;
  }
  guide(!drill);
  if(drill) get<HTMLInputElement>('[name="work"]').focus();
}
function reset(k:TraceKind) {load({kind:k,fields:samples[k]})}
for(const k of Object.keys(traceTitles) as TraceKind[]) action(tabs,traceTitles[k],()=>reset(k)).dataset.kind = k;
get("#reset").onclick = ()=>reset(kind);
form.oninput = ()=>{error.textContent="";guide()};
function render(run:Run, work:string[]) {
  const {mismatch:at,compatible} = compare(run,work);
  const extra = at===run.steps.length, correct = at<0;
  panel.replaceChildren();
  put(panel,"h2",correct?"每一步都对上了":extra?"末尾多写了步骤":"第 "+(at+1)+" 步开始不同");
  if(compatible) put(panel,"p","整份作答恰好符合 "+compatible+" 的顺序。先看 "+run.skill+" 在这里怎样判断。");
  if(!correct) {
    put(panel,"small","你的作答 · 标出第一处分歧");
    const line = put(panel,"div","","track");
    const words = at===work.length ? [...work,"缺"] : work;
    words.forEach((x,i)=>put(line,"span",x,i===at?"different":""));
  }
  const details = put(panel,"div"), actions = put(panel,"div","","row");
  const start = correct ? 0 : Math.min(at,run.steps.length-1);
  function explain(pos:number) {
    details.replaceChildren();
    put(details,"small",run.skill+" · 点击任一步看依据");
    const line = put(details,"div","","track");
    run.steps.forEach((s,i)=>{
      const b=action(line,s.answer,()=>{explain(i);details.querySelector<HTMLElement>('[aria-current]')?.focus({preventScroll:true})});
      b.setAttribute("aria-label","第 "+(i+1)+" 步 "+s.answer);
      if(i===pos)b.setAttribute("aria-current","step");
    });
    const step = run.steps[pos];
    put(details,"strong","第 "+(pos+1)+" 步 · "+step.title);
    put(details,"p",step.before);
    put(details,"p",step.reason);
    put(details,"p",step.after+" · 全程结果为"+run.metric,"hint");
  }
  if(correct||extra) explain(start);
  else {
    put(details,"strong",run.steps[start].title);
    put(details,"p",run.steps[start].before);
    put(details,"p",kind==="cpu"?"只比较已经到达、尚未完成的任务。":kind==="disk"?(run.skill==="SSTF"?"各请求与当前位置相距多少？":"当前方向还有待处理的请求吗？"):"先判断本次操作是申请还是释放。");
    action(details,"查看推演依据",()=>{explain(start);details.querySelector<HTMLElement>('[aria-current]')?.focus({preventScroll:true})},"primary");
    put(details,"p");
  }
  action(actions,"改一改作答",()=>get<HTMLInputElement>('[name="work"]').focus());
  action(actions,"合上提示，换一道题",()=>{
    const old=values();
    let next:TraceSheet;
    do {next=challenge(run.skill,++seed,false)}
    while(Object.keys(next.fields).every(k=>k==="work"||next.fields[k]===old[k]));
    load(next,true);
  });
  panel.focus({preventScroll:true});
  panel.scrollIntoView({block:"nearest"});
}
form.onsubmit = e=>{
  e.preventDefault();
  error.textContent="";
  try {
    const data=values();
    render(simulate(kind,data),parseWork(kind,data.work));
  } catch(err) {error.textContent=err instanceof Error?err.message:"请核对输入。"}
};
reset("cpu");

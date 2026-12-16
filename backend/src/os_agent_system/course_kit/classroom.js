"use strict";
const $=id=>document.getElementById(id);
const make=(tag,text,cls="")=>{const node=document.createElement(tag);node.textContent=text;node.className=cls;return node};
function button(label,fn){const n=make("button",label);n.type="button";n.onclick=fn;return n}
const phases={diagnose:"先判断",foundation:"回到基础",stretch:"迁移挑战",recall:"隔日回想",waiting:"留到明天",done:"本轮结束",relearn:"重新理解"};
let current="",busy=false,frames=[],position=0,timer,quiz;
async function request(action,extra={},label="正在准备课堂…"){
 if(busy)return;
 busy=true;$("status").textContent=label;
 const disabled=[...document.querySelectorAll("button:not(:disabled),input,select,textarea")];
 disabled.forEach(n=>n.disabled=true);
 try{
  const response=await fetch("/lesson",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,lesson:current,cross:$("cross").checked,...extra})});
  const data=await response.json();
  if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:"请求未完成，请刷新查看进度");
  $("status").textContent="";
  return data;
 }catch(e){$("status").textContent=e.message}
 finally{disabled.forEach(n=>n.disabled=false);busy=false}
}
async function openLesson(lesson){
 const data=await request("open",{lesson});
 if(!data)return;
 if(data.current!==current){
  pause();frames=[];$("steps").hidden=true;$("chat").replaceChildren();
  $("reading").open=false;$("input").value="";window.scrollTo(0,0);
 }
 current=data.current;
 document.querySelector("main").hidden=false;
 const [course,title]=current.split(" / ");
 $("course").textContent=course;$("title").textContent=title;
 $("body").textContent=data.body;$("source").textContent=data.source;
 $("terms").replaceChildren(...data.terms.map(t=>make("span",t)));
 $("menu").replaceChildren();$("select").replaceChildren();
 let prior="";
 for(const name of data.lessons){
  const [c,t]=name.split(" / ");
  if(prior!==c){$("menu").append(make("small",c));prior=c}
  const item=button(t,()=>openLesson(name));item.setAttribute("aria-current",String(name===current));
  $("menu").append(item);$("select").append(new Option(name,name));
 }
 $("select").value=current;
 $("prior").hidden=!data.requires.length;
 $("prereqs").replaceChildren(...data.requires.map(k=>button(k+" →",()=>openLesson(k))));
 $("lab").hidden=!data.lab;$("demo").hidden=!data.lab;
 if(data.lab){
  $("labname").textContent=data.lab.title;$("hint").textContent=data.lab.hint;
  $("parameters").value=data.lab.sample;
 }
 $("online").hidden=!data.live;
 $("policy").textContent=data.live?"开启后发送问题和所选小节正文给模型服务。默认使用本课核对卡。":"本次仅使用课程核对卡与本地推演。";
 update(data);
}
function update(data){
 quiz=data.quiz;
 const plan=data.advice;
 $("advice").hidden=!plan.target;
 $("reason").textContent=plan.reason||"";
 $("path").textContent=plan.path?.map(k=>k.split(" / ")[1]).reverse().join(" → ")||"";
 $("target").hidden=plan.target===current;
 $("target").textContent=(plan.target||"")+" →";
 $("target").onclick=()=>openLesson(plan.target);
 $("phase").textContent=phases[quiz.phase];
 const result=data.feedback;
 $("feedback").replaceChildren();
 if(result){
  $("feedback").append(make("small","上一题 · "+$("question").textContent),make("strong",(result.matched?"判断正确":"一起核对")+" · "+result.answer),make("p",result.why));
  if(result.contrast.length)$("feedback").append(make("p","容易混淆的说法 · "+result.contrast[0],"wrong"),make("p",result.contrast[1]));
 }
 $("question").textContent=quiz.question||({waiting:"请在 "+new Date(quiz.due*1000).toLocaleString("zh-CN")+" 后再独立作答。",done:"完成了这一轮，可以继续下一节。",relearn:"先回到讲义，找出改变结论的条件。"}[quiz.phase]);
 $("choices").replaceChildren();
 if(quiz.choices) [...quiz.choices,"没把握"].forEach((v,i)=>$("choices").append(button(v,async()=>{
  const reply=await request("answer",{ticket:quiz.key,choice:i===2?null:i});
  if(reply)update(reply);
 })));
}
function pause(){clearInterval(timer);timer=null;$("play").textContent="播放"}
function drawGraph(frame){
 document.getElementById("network")?.remove();
 if(!frame.edges)return;
 const nodes=[...new Set(frame.edges.join(""))];
 if(nodes.length>10)return;
 const svg=(name,attrs={})=>{
  const node=document.createElementNS("http://www.w3.org/2000/svg",name);
  for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
  return node;
 };
 const scene=svg("svg",{id:"network",viewBox:"0 0 340 244",role:"img","aria-label":"紫色待访问，绿色已处理，橙色为刚出队的顶点"});
 const xy=new Map(nodes.map((n,i)=>{
  const angle=2*Math.PI*i/nodes.length-Math.PI/2;
  return [n,[170+130*Math.cos(angle),122+94*Math.sin(angle)]];
 }));
 // Prefer layers for DAGs so converging paths meet without a false intersection.
 const layers=[],remaining=new Set(nodes);
 while(remaining.size){
  const layer=[...remaining].filter(n=>!frame.edges.some(([a,b])=>b===n&&remaining.has(a)));
  if(!layer.length)break;
  layers.push(layer);
  layer.forEach(n=>remaining.delete(n));
 }
 if(!remaining.size&&layers.length<=5&&layers.every(row=>row.length<=6)){
  layers.forEach((row,j)=>row.forEach((n,i)=>{
   xy.set(n,[340*(i+1)/(row.length+1),26+192*j/Math.max(1,layers.length-1)]);
  }));
 }
 for(const edge of new Set(frame.edges)){
  const [a,b]=edge,[x,y]=xy.get(a),[u,v]=xy.get(b);
  if(a===b){
   scene.append(svg("path",{d:"M -12 -12 C -31 -39 31 -39 12 -12",transform:"translate("+x+" "+y+")",fill:"none",stroke:"#807a9b","stroke-width":2}));continue;
  }
  const dx=u-x,dy=v-y, end=Math.hypot(dx,dy)-19;
  const group=svg("g",{transform:"translate("+x+" "+y+") rotate("+Math.atan2(dy,dx)*180/Math.PI+")"});
  const color=frame.visited.at(-1)===a?"#314bd2":"#928ea9";
  const shift=frame.edges.includes(b+a)?5:0;
  const path=svg("path",{d:"M 18 "+shift+" H "+(end-7),stroke:color,"stroke-width":2});
  const head=svg("path",{d:"M "+end+" "+shift+" l -10 -5 v 10 Z",fill:color});
  group.append(path,head);scene.append(group);
 }
 for(const [n,[cx,cy]] of xy){
  const fill=frame.visited.at(-1)===n?"#ffb48a":frame.visited.includes(n)?"#dcf675":frame.items.includes(n)?"#c5bcff":"#fff";
  const label=svg("text",{x:cx,y:cy+5,"text-anchor":"middle",fill:"#252430"});
  label.textContent=n;
  scene.append(svg("circle",{cx,cy,r:17,fill,stroke:"#47435a","stroke-width":1.6}),label);
 }
 $("items").before(scene);
}
function show(){
 const f=frames[position];if(!f)return;
 drawGraph(f);
 $("items").replaceChildren(...f.items.map((x,i)=>make("span",x,i===f.active?"active":"")));
 if(!f.items.length)$("items").textContent="已空";
 $("note").textContent=f.note;$("extra").textContent=f.extra;
 $("prev").disabled=!position;$("next").disabled=position===frames.length-1;
 $("count").textContent=(position+1)+" / "+frames.length;
 if(position===frames.length-1)pause();
}
function animate(seq){
 pause();frames=seq;position=0;$("steps").hidden=false;show();
 if(!matchMedia("(prefers-reduced-motion: reduce)").matches&&seq.length>1)$("play").click();
}
$("prev").onclick=()=>{pause();if(position>0)position--;show()};
$("next").onclick=()=>{pause();if(position<frames.length-1)position++;show()};
$("play").onclick=()=>{
 if(timer){pause();return}
 if(position===frames.length-1){position=0;show()}
 if(frames.length<2)return;
 $("play").textContent="暂停";
 timer=setInterval(()=>{position++;show()},1500);
};
$("experiment").onsubmit=async e=>{
 e.preventDefault();pause();$("steps").hidden=true;
 const r=await request("run",{value:$("parameters").value});if(r)animate(r.frames);
};
$("ask").onsubmit=async e=>{
 e.preventDefault();
 const q=$("input").value.trim();if(!q)return;
 const r=await request("ask",{value:q,live:$("live").checked},"正在查找本课依据并核对回答…");
 if(!r)return;
 const chat=$("chat");$("input").value="";
 const start=make("p",q,"mine");
 chat.append(start,make("small",r.mode+" · "+r.lesson),make("p",r.text),
  make("blockquote",r.quote),make("small",r.source),make("p",r.follow_up));
 if(r.lesson!==current)chat.append(button("前往"+r.lesson,()=>openLesson(r.lesson)));
 else if(r.frames){
  $("parameters").value=r.sample;animate(r.frames);
  chat.append(button("查看推演 · "+r.lab,()=>$("lab").scrollIntoView()));
  $("lab").scrollIntoView({block:"center"});
 }
 chat.scrollTop=start.offsetTop-chat.firstElementChild.offsetTop;
};
$("demo").onclick=()=>{$("input").value="请演示本节的"+$("labname").textContent+"，指出关键步骤。";$("ask").requestSubmit()};
$("select").onchange=e=>openLesson(e.target.value);
$("cross").onchange=()=>openLesson(current);
openLesson("");

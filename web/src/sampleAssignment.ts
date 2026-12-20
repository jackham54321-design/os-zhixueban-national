// The exercise is rendered to pixels. No answer or template ID goes to the agent.
export async function sampleAssignment():Promise<File>{
  const canvas=document.createElement("canvas");
  canvas.width=960; canvas.height=574;
  const c=canvas.getContext("2d");
  if(!c) throw Error("无法绘制练习纸，请直接选择一张题图。");
  c.fillStyle="#fff";c.fillRect(0,0,960,574);
  const text=(s:string,x:number,y:number,size:number,color="#171937",weight=600)=>{
    c.fillStyle=color;c.font=weight+" "+size+"px sans-serif";c.fillText(s,x,y);
  };
  c.fillStyle="#bdd343"; c.fillRect(48,45,12,42);
  text("CPU 调度    /    SRTF",80,80,42);
  text("练习纸",783,76,31,"#4347b7");
  text("忽略切换开销，写出每一段运行的进程。",48,143,31);
  c.textAlign="center";
  [["进程","到达时刻","运行时长"],["A","0","7"],["B","2","4"],["C","4","1"]].forEach((row,i)=>{
    c.fillStyle=i===0?"#bad4ff":i%2?"#f6f8fd":"#dbefff";c.fillRect(48,177+i*66,864,64);
    row.forEach((v,j)=>text(v,192+j*288,221+i*66,32));
  });
  c.textAlign="left";text("我的作答",48,516,32);
  c.lineWidth=4;c.strokeStyle="#2247b0";c.lineCap="round";c.lineJoin="round";
  c.stroke(new Path2D("M265 526 L281 477 L299 526 M270 510 L293 509 M340 502 H426 L409 489 M426 502 L410 516 M505 485 C470 457 449 548 502 519 M553 502 H639 L622 489 M639 502 L622 516 M686 478 L684 527 M686 478 C728 468 725 498 686 499 C732 492 730 529 684 527"));
  const blob=await new Promise<Blob|null>(done=>canvas.toBlob(done));
  if(!blob)throw Error("练习纸暂时不可用。");
  return new File([blob],"exercise.png",{type:"image/png"});
}

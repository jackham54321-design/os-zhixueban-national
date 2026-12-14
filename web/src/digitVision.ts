// On-device, one digit per page. Restrict input to an isolated row of digits.
type Sample={label:string; vector:Uint8Array};
type Box={x:number;y:number;w:number;h:number};
export type Reading=Box & { digit:string; uncertain:boolean };
const size=24;
function glyph(pixels:Uint8Array,width:number,b:Box){
  const vector=new Uint8Array(size*size);
  const scale=Math.max(b.w,b.h)/20;
  for(let y=0;y<size;y++) for(let x=0;x<size;x++){
    const col=Math.floor((x+.5-12)*scale+b.w/2);
    const row=Math.floor((y+.5-12)*scale+b.h/2);
    if(col>=0&&col<b.w&&row>=0&&row<b.h)vector[y*size+x]=pixels[(row+b.y)*width+b.x+col];
  }
  return vector;
}
function segments(canvas:HTMLCanvasElement){
  const {width:w,height:h}=canvas;
  const rgba=canvas.getContext("2d",{willReadFrequently:true})!.getImageData(0,0,w,h).data;
  const a=new Uint8Array(w*h), cols=new Uint32Array(w),rows=new Uint32Array(h);
  let min=255,max=0;
  for(let i=0;i<a.length;i++){
    a[i]=(rgba[4*i]+rgba[4*i+1]*2+rgba[4*i+2])/4;
    min=Math.min(min,a[i]);max=Math.max(max,a[i]);
  }
  if(max-min<45)return [];
  for(let i=0;i<a.length;i++){
    a[i]=Number(a[i]<min+(max-min)*.55);
    cols[i%w]+=a[i];rows[Math.floor(i/w)]+=a[i];
  }
  // A ruled table may have long horizontal edges and column separators.
  for(let i=0;i<a.length;i++) if(cols[i%w]>=h*.92||rows[Math.floor(i/w)]>w*.8)a[i]=0;
  const found:Box[]=[];
  let start=-1,top=h,bottom=-1;
  for(let x=0;x<=w;x++){
    let count=0,lo=h,hi=-1;
    for(let y=0;x<w&&y<h;y++)if(a[y*w+x]){count++;lo=Math.min(lo,y);hi=y}
    if(count>=1){
      if(start<0)start=x;
      top=Math.min(top,lo);bottom=Math.max(bottom,hi);
    }else if(start>=0){
      if(bottom-top>=6)found.push({x:start,y:top,w:x-start,h:bottom-top+1});
      start=-1;top=h;bottom=-1;
    }
  }
  const height=Math.max(...found.map(b=>b.h));
  return found.filter(b=>b.h>height*.47).map(box=>({box,vector:glyph(a,w,box)}));
}
let samples:Sample[]=[];
function library(){
  if(samples.length)return samples;
  const tile=document.createElement("canvas");tile.width=74;tile.height=76;
  const ctx=tile.getContext("2d",{willReadFrequently:true})!;
  for(const face of ["Arial","Georgia","Courier New","system-ui","Comic Sans MS"])for(const weight of [400,700])
    for(const slant of [0,-.16])for(const label of "0123456789"){
      ctx.setTransform(1,0,0,1,0,0);ctx.fillStyle="white";ctx.fillRect(0,0,74,76);
      ctx.fillStyle="black";ctx.textAlign="center";ctx.font=weight+" 52px "+face;
      ctx.transform(1,0,slant,1,-38*slant,0);ctx.fillText(label,37,57);
      const [piece]=segments(tile);
      if(piece)samples.push({label, vector:piece.vector});
    }
  return samples;
}
export function recognizeDigits(canvas:HTMLCanvasElement):Reading[]{
  const pieces=segments(canvas);
  if(!pieces.length||pieces.length>64)throw Error("请只截取一行清晰、分开的数字。");
  return pieces.map(({box,vector})=>{
    const distances=Array<number>(10).fill(Infinity);
    for(const s of library()){
      let diff=0,count=0;
      for(let i=0;i<vector.length;i++){diff+=vector[i]^s.vector[i];count+=vector[i]|s.vector[i]}
      distances[+s.label]=Math.min(distances[+s.label],diff/(count||1));
    }
    const best=Math.min(...distances), digit=distances.indexOf(best);
    return {...box,digit:best>.55?"?":String(digit), uncertain:best>.31||distances.filter(d=>d<best+.075).length!==1};
  });
}

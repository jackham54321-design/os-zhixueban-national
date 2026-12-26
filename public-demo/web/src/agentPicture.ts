// Only pixels leave the browser. Never pass file metadata or a remote URL to the API.
export type Picture = {width:number; height:number; raster:string};
export type PicturePreview = {picture:Picture; preview:string};

// Insets are percentages of the original, before clockwise rotation.
export type Frame={top:number;right:number;bottom:number;left:number;turns:number};
export const fullFrame=():Frame=>({top:0,right:0,bottom:0,left:0,turns:0});

export async function preparePicture(file:File,frame=fullFrame()):Promise<PicturePreview> {
  if(!["image/png","image/jpeg","image/webp"].includes(file.type) || file.size > 12*1024*1024)
    throw Error("请选择 12 MB 以内的 PNG、JPEG 或 WebP 图片。");
  if(typeof CompressionStream==="undefined" || typeof createImageBitmap==="undefined")
    throw Error("当前浏览器不支持本地图片处理。请更新浏览器，或直接输入题意。");
  const source=await createImageBitmap(file).catch(()=>{throw Error("图片无法读取，请换一张截图。")});
  try {
    const {width:sw,height:sh}=source;
    const {left,right,top,bottom,turns}=frame;
    if(sw*sh>25_000_000) throw Error("图片分辨率过高，请先裁到题目区域。");
    const x=Math.ceil(sw*left/100),y=Math.ceil(sh*top/100);
    const cw=sw-x-Math.ceil(sw*right/100),ch=sh-y-Math.ceil(sh*bottom/100);
    if(cw<16 || ch<16)throw Error("保留区域太小，请还原后重新裁切。");
    const [w,h]=turns%2?[ch,cw]:[cw,ch];

    const canvas=document.createElement("canvas");
    const ctx=canvas.getContext("2d",{willReadFrequently:true});
    if(!ctx) throw Error("浏览器暂时无法处理图片。");
    for(let scale=Math.min(1,1280/Math.max(w,h),1024/Math.sqrt(w*h));scale>0;scale*=0.78) {
      const width=canvas.width=Math.floor(w*scale),height=canvas.height=Math.floor(h*scale);
      if(Math.min(width,height)<16 || Math.max(width,height)<Math.min(260,Math.max(w,h)))break;
      ctx.fillStyle="#fff";ctx.fillRect(0,0,width,height);
      ctx.save();
      ctx.translate(width/2,height/2);
      ctx.rotate(turns*Math.PI/2);
      const [dw,dh]=turns%2?[height,width]:[width,height];
      ctx.drawImage(source,x,y,cw,ch,-dw/2,-dh/2,dw,dh);
      ctx.restore();
      const frame=ctx.getImageData(0,0,width,height),rgba=frame.data;
      const pixels=new Uint8Array(width*height);
      for(let i=0;i<pixels.length;i++){
        const k=i*4,r=rgba[k]>>5,g=rgba[k+1]>>5,b=rgba[k+2]>>6;
        pixels[i]=(r<<5)|(g<<2)|b;
        rgba[k]=Math.floor(r*255/7);rgba[k+1]=Math.floor(g*255/7);rgba[k+2]=b*85;
      }
      const stream=new Blob([pixels]).stream().pipeThrough(new CompressionStream("deflate"));
      const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
      if(bytes.length>38000)continue;
      ctx.putImageData(frame,0,0);
      return {picture:{width,height,raster:btoa(String.fromCharCode(...bytes))},preview:canvas.toDataURL("image/png")};
    }
    throw Error("压缩后可能看不清，请只截取一道题或一张图。");
  } finally {source.close()}
}

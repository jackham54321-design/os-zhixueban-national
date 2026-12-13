import { computed, ref, watch, type Ref } from "vue";

// A software keyboard can shrink the visual viewport without changing 100dvh.
// Fit only the active sheet; native zoom keeps its own scroll behavior.
export function usePanelViewport(open: Readonly<Ref<boolean>>) {
  const bounds=ref<{top:number;height:number}>();
  watch(open,(active,_,cleanup)=>{
    const viewport=window.visualViewport;
    if(!active || !viewport) return;
    function measure(){
      if(!viewport || viewport.scale!==1 || viewport.height<=0) {
        bounds.value=undefined;
        return;
      }
      bounds.value={top:Math.round(viewport.offsetTop),height:Math.floor(viewport.height)};
    }
    measure();
    viewport.addEventListener("resize",measure);
    viewport.addEventListener("scroll",measure);
    cleanup(()=>{
      viewport.removeEventListener("resize",measure);
      viewport.removeEventListener("scroll",measure);
      bounds.value=undefined;
    });
  },{immediate:true});
  const style=computed(()=>bounds.value?{
    "--panel-top":bounds.value.top+"px",
    "--panel-height":bounds.value.height+"px"
  }:undefined);
  const short=computed(()=>!!bounds.value && bounds.value.height<=540);
  return {style,short};
}

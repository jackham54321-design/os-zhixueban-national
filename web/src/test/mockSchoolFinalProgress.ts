/** Presentation tests isolate transport; persistence behavior has its own real composable tests. */
import { ref } from 'vue';
export function useSchoolFinalProgress(){
  return {status:ref('saved'),message:ref(''),open:async()=>({snapshot:null,revision:0,restored:false}),
    update:()=>{},flush:async()=>true,saveCurrentVersion:async()=>true};
}

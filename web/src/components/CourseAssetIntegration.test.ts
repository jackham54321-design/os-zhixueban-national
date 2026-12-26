vi.mock('../useSchoolFinalProgress',()=>import('../test/mockSchoolFinalProgress'));
import { describe, expect, it, vi } from "vitest";
import { mountWithRouter } from "../test/mountWithRouter";
import FinalReviewProblem from "./FinalReviewProblem.vue";
import SchoolFinalEssential from "./SchoolFinalEssential.vue";
const course="308cfdbc-785b-426a-bd04-e14fb70bface";
describe("real assets live in the normal learning pages",()=>{
 it.each(['process-thread','io-control','page-fault-interrupt','linking-modes','storage-hierarchy','buffering-basics'])('opens %s before the first answer and waits for the lesson snapshot',async topic=>{
  const w=await mountWithRouter(SchoolFinalEssential,`/learn/final/essentials/${topic}?courseId=${course}`);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.findAll('iframe')).toHaveLength(1);
  expect(w.find('canvas').exists()).toBe(false);expect(w.get('.asset-entry').attributes('aria-expanded')).toBe('true');w.unmount();
 });
 it("offers the memory model in guided learning and removes it for the written exercise",async()=>{
  const url=`/learn/final/problems/partition-homework?courseId=${course}`;
  const w=await mountWithRouter(FinalReviewProblem,url);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.find('iframe').exists()).toBe(true);
  expect(w.find('canvas').exists()).toBe(false);
  await w.vm.$router.push(url+'&mode=independent');
  await new Promise(resolve=>setTimeout(resolve,0));
  expect(w.find('[data-course-asset]').exists()).toBe(false);expect(w.find('[data-original-written]').exists()).toBe(true);w.unmount();
 });
 it("attaches the transfer model only to the buffering course",async()=>{
  const w=await mountWithRouter(SchoolFinalEssential,`/learn/final/essentials/buffering-basics?courseId=${course}`);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.findAll('iframe')).toHaveLength(1);
  await w.vm.$router.push(`/learn/final/essentials/process-states?courseId=${course}`);
  await new Promise(resolve=>setTimeout(resolve,0));
  expect(w.find('[data-course-asset]').exists()).toBe(false);w.unmount();
 });
 it("adds paging to the ordinary original problem and removes it for independent work",async()=>{
  const url=`/learn/final/problems/address-homework?courseId=${course}`;
  const w=await mountWithRouter(FinalReviewProblem,url);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.find('iframe').exists()).toBe(true);
  await w.vm.$router.push(url+'&mode=independent');await new Promise(resolve=>setTimeout(resolve,0));
  expect(w.find('[data-course-asset]').exists()).toBe(false);expect(w.find('[data-original-written]').exists()).toBe(true);w.unmount();
 });
 it.each(['file-linked','bridge'])('adds %s only to its guided original problem',async topic=>{
  const url=`/learn/final/problems/${topic}?courseId=${course}`;const w=await mountWithRouter(FinalReviewProblem,url);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.find('iframe').exists()).toBe(true);
  await w.vm.$router.push(url+'&mode=independent');await new Promise(resolve=>setTimeout(resolve,0));
  expect(w.find('[data-course-asset]').exists()).toBe(false);expect(w.find('[data-original-written]').exists()).toBe(true);w.unmount();
 });
 it('attaches hierarchy to its ordinary essentials page',async()=>{
  const w=await mountWithRouter(SchoolFinalEssential,`/learn/final/essentials/storage-hierarchy?courseId=${course}`);
  expect(w.find('[data-course-asset]').exists()).toBe(true);expect(w.findAll('iframe')).toHaveLength(1);w.unmount();
 });
});

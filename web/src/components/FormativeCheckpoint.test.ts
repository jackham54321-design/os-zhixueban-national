import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import type { CheckpointResult, NumericCheckpointField } from "../api";
import FormativeCheckpoint from "./FormativeCheckpoint.vue";

const props = {
  id: "example-1", prompt: "哪条路径合法？", options: [{ key: "A", text: "先检查" }, { key: "B", text: "跳过检查" }],
  answer: "A", explanation: "先检查边界，再计算地址。"
};
describe("FormativeCheckpoint", () => {
  it("does not reveal on an empty submit; locks a submitted answer and resets for another block", async () => {
    const wrapper = mount(FormativeCheckpoint, { props });
    await wrapper.get("form").trigger("submit");
    expect(wrapper.find(".checkpoint-feedback").exists()).toBe(false);
    await wrapper.get('input[value="B"]').setValue();
    await wrapper.get("form").trigger("submit");
    expect(wrapper.text()).toContain("一起检查推理");
    expect(wrapper.get("fieldset").attributes("disabled")).toBeDefined();
    await wrapper.setProps({ id: "example-2", prompt: "另一道题" });
    expect(wrapper.find(".checkpoint-feedback").exists()).toBe(false);
    expect((wrapper.get('input[value="B"]').element as HTMLInputElement).checked).toBe(false);
  });
  it("supports reflection without pretending to auto-grade prose", async () => {
    const wrapper = mount(FormativeCheckpoint, { props: { ...props, options: [] } });
    await wrapper.get("textarea").setValue("我的推理");
    await wrapper.get("form").trigger("submit");
    expect(wrapper.text()).toContain("参考答案");
    expect(wrapper.text()).not.toContain("判断正确");
    await wrapper.get("button").trigger("click");
    expect(wrapper.find(".checkpoint-feedback").exists()).toBe(false);
  });
  const fields: NumericCheckpointField[] = [
    {id:'size',label:'页面大小',unit:'B',kind:'integer',length:1,placeholder:'',error_feedback:'先统一单位。'},
    {id:'starts',label:'各页物理起点',unit:'B',kind:'integer_list',length:2,placeholder:'',error_feedback:'按页号查对应框号。'},
    {id:'page',label:'页号',unit:'',kind:'integer',length:1,placeholder:'',error_feedback:'查看整数商。'},
    {id:'physical',label:'物理地址',unit:'B',kind:'integer',length:1,placeholder:'',error_feedback:'框起点加偏移。'},
  ];
  const numericProps={...props,id:'numeric',options:[],answer:'1024; 5120, 2048; 1; 2524',
    fields,labels:{submit:'提交答案',revise:'修改这次作答',show_solution:'查看五步讲解'},
    remediationTargets:{starts:'#teaching-block-lookup'}};
  function result(correct:boolean): CheckpointResult {
    return {event_id:'numeric-event',block_source_id:'numeric',selected:'',
      reflection:JSON.stringify({size:'1024',starts:'5120 2048',page:'1',physical:'2524'}),
      correct,independent:correct,delayed_review_passed:false,practice_role:'transfer',
      hints_used:0,explanation_viewed:false,submitted_at:'2026-12-03T00:00:00Z',
      incorrect_fields:correct?[]:['starts','physical']};
  }
  it('requires every numeric entry and vector slot, then waits for the server before showing correctness', async () => {
    const wrapper=mount(FormativeCheckpoint,{props:numericProps});
    await wrapper.get('form').trigger('submit');
    expect(wrapper.emitted('submit')).toBeUndefined();
    for(const [key,value] of Object.entries({size:'1024',starts:'5120',page:'1',physical:'2524'})) {
      await wrapper.get(`#checkpoint-numeric-${key}`).setValue(value);
    }
    expect(wrapper.get('button[type=submit]').attributes('disabled')).toBeDefined();
    await wrapper.get('#checkpoint-numeric-starts').setValue('5120，2048');
    expect(wrapper.get('button[type=submit]').attributes('disabled')).toBeUndefined();
    await wrapper.get('form').trigger('submit');
    const submitted=wrapper.emitted('submit')![0]![0] as {reflection:string};
    expect(JSON.parse(submitted.reflection)).toEqual({size:'1024',starts:'5120，2048',page:'1',physical:'2524'});
    expect(wrapper.text()).toContain('正在核对');
    expect(wrapper.text()).not.toContain('全部答对');
    expect(wrapper.find('.numeric-solution').exists()).toBe(false);
    await wrapper.setProps({result:result(false)});
    expect(wrapper.get('#checkpoint-numeric-starts').attributes('aria-invalid')).toBe('true');
    expect(wrapper.get('#checkpoint-numeric-page').attributes('aria-invalid')).toBeUndefined();
    await wrapper.get('.numeric-field-feedback a').trigger('click');
    expect(wrapper.emitted('remediate')![0]).toEqual(['starts']);
    wrapper.unmount();
  });
  it('restores numeric responses and keeps filled values when revising an already exposed question', async () => {
    const saved=result(false);
    const wrapper=mount(FormativeCheckpoint,{props:{...numericProps,result:saved,
      response:{selected:'',reflection:saved.reflection,submitted:true}}});
    expect((wrapper.get('#checkpoint-numeric-size').element as HTMLInputElement).value).toBe('1024');
    const solution=wrapper.get<HTMLDetailsElement>('.numeric-solution');
    solution.element.open=true;await solution.trigger('toggle');
    expect((wrapper.emitted('change')!.at(-1)![0] as {explanationViewed:boolean}).explanationViewed).toBe(true);
    await wrapper.findAll('button').find(button=>button.text()==='修改这次作答')!.trigger('click');
    expect(wrapper.find('.checkpoint-feedback').exists()).toBe(false);
    expect((wrapper.get('#checkpoint-numeric-starts').element as HTMLInputElement).value).toBe('5120 2048');
    await wrapper.get('form').trigger('submit');
    expect((wrapper.emitted('submit')![0]![0] as {explanationViewed:boolean}).explanationViewed).toBe(true);
    wrapper.unmount();
  });
});

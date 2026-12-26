import { describe, it, expect, afterEach, vi } from 'vitest';
import { mount, type VueWrapper } from '@vue/test-utils';
import { defineComponent, h, reactive } from 'vue';
import Practice, { type Attempt } from './Practice.vue';
import Labs from './Labs.vue';
import CPlusDesk from './CPlusDesk.vue';
import CPlusReading from './CPlusReading.vue';

const wrappers: VueWrapper[] = [];
afterEach(() => { wrappers.forEach(w => w.unmount()); wrappers.length = 0; vi.useRealTimers(); });
function practice() {
  const attempts = reactive<Record<string, Attempt>>({});
  const wrapper = mount(defineComponent(() => () => h(Practice, {
    attempts, onUpdate: (id: string, value: Attempt) => { attempts[id] = value; },
  })));
  wrappers.push(wrapper);
  return { wrapper, attempts };
}
function lab(props = {}) {
  const wrapper = mount(Labs, { props: { motion: true, ...props } });
  wrappers.push(wrapper); return wrapper;
}
function button(w: VueWrapper, text: string) {
  const found = w.findAll('button').find(b => b.text().includes(text));
  if (!found) throw new Error(`Missing button: ${text}`);
  return found;
}

describe('front-end design MVP learning interactions', () => {
  it('C+ resumes the actual pending question rather than always question one', () => {
    const wrapper = mount(Practice, { props: { initialId: 'paging', attempts: { paging: { answer: 0, hints: 0, checked: false } } } });
    wrappers.push(wrapper);
    expect(wrapper.find('h2').text()).toBe('偏移不变，页框换了。');
    expect((wrapper.find('input[type=radio]').element as HTMLInputElement).checked).toBe(true);
  });
  it('C+ prioritizes an unfinished answer and updates its next action after reading', async () => {
    const wrapper = mount(CPlusDesk, { props: { read: false, attempts: { paging: { answer: 0, hints: 0, checked: false } } } });
    wrappers.push(wrapper);
    expect(wrapper.find('.cp-next-task .primary').text()).toContain('继续未提交');
    expect(wrapper.find('.cp-next-task .primary').attributes('href')).toBe('#/cplus/quiz');
    await wrapper.setProps({ read: true, attempts: {} });
    expect(wrapper.find('.cp-next-task .primary').text()).toContain('用新题检验理解');
  });
  it('C+ keeps the chapter filter empty state and mechanism-specific destinations', async () => {
    const wrapper = mount(CPlusDesk, { props: { read: false, attempts: {} } });
    wrappers.push(wrapper);
    await wrapper.find('input').setValue('进程');
    expect(wrapper.findAll('.cp-chapters details')).toHaveLength(1);
    expect(wrapper.find('.cp-chapters a').attributes('href')).toBe('#/cplus/lab/process');
    await wrapper.find('input').setValue('不存在');
    expect(wrapper.find('[role=status]').text()).toContain('没有匹配');
  });
  it('C+ reading keeps its rule switch and completion event', async () => {
    const wrapper = mount(CPlusReading, { props: { motion: false, focused: false } });
    wrappers.push(wrapper);
    expect(wrapper.find('.cp-reading-figure > p').text()).toContain('SJF让它先完成');
    await button(wrapper, 'SRTF').trigger('click');
    expect(wrapper.find('.cp-reading-figure > p').text()).toContain('4小于5');
    await button(wrapper, '读完了').trigger('click');
    expect(wrapper.emitted('complete')).toHaveLength(1);
  });
  it('does not accept empty submissions, and explains the selected wrong answer', async () => {
    const { wrapper, attempts } = practice();
    expect(button(wrapper, '核验我的答案').attributes('disabled')).toBeDefined();
    await wrapper.findAll('input[type=radio]')[0].setValue();
    await wrapper.find('form').trigger('submit');
    expect(attempts.predict.answer).toBe(0);
    expect(wrapper.text()).toContain('此时A还剩5，B需要4');
  });
  it('does not label retry after viewing a solution as independent success', async () => {
    const { wrapper } = practice();
    await wrapper.findAll('input[type=radio]')[0].setValue();
    await wrapper.find('form').trigger('submit');
    await button(wrapper, '重新思考').trigger('click');
    await wrapper.findAll('input[type=radio]')[1].setValue();
    await wrapper.find('form').trigger('submit');
    expect(wrapper.text()).toContain('看过解析后完成');
    expect(wrapper.text()).not.toContain('本次未用提示答对');
  });
  it('preserves hint use in the submitted feedback', async () => {
    const { wrapper, attempts } = practice();
    await button(wrapper, '给我一点提示').trigger('click');
    await wrapper.findAll('input[type=radio]')[1].setValue();
    await wrapper.find('form').trigger('submit');
    expect(attempts.predict.hints).toBe(1);
    expect(wrapper.text()).toContain('借助提示完成');
  });
  it('clears a prediction when the scheduling algorithm changes', async () => {
    const wrapper = lab();
    await wrapper.findAll('input[name=prediction]')[1].setValue();
    await wrapper.find('form').trigger('submit');
    expect(wrapper.text()).toContain('预测正确。');
    await wrapper.findAll('.experiment-settings input[type=radio]')[0].setValue();
    expect(wrapper.find('.prediction-panel .feedback').exists()).toBe(false);
    expect(button(wrapper, '验证预测').attributes('disabled')).toBeDefined();
    expect(wrapper.find('.gantt').attributes('aria-label')).toContain('A从0到7');
  });
  it('keeps manual stepping when motion is disabled', async () => {
    const wrapper = lab({ motion: false });
    expect(button(wrapper, '播放推演').attributes('disabled')).toBeDefined();
    await button(wrapper, '下一步').trigger('click');
    expect(wrapper.find('.cpu-meter strong').text()).toBe('2 → 4');
  });
  it('computes address translation, handles absent pages and rejects invalid input', async () => {
    const wrapper = lab({ initialTab: 'memory' });
    await wrapper.findAll('input[type=number]')[0].setValue(1537);
    await wrapper.find('select').setValue(512);
    await wrapper.findAll('input[type=number]')[1].setValue(9);
    expect(wrapper.find('.address-result strong').text()).toBe('4609');
    await wrapper.find('input[type=checkbox]').setValue(false);
    expect(wrapper.find('.address-result strong').text()).toBe('缺页');
    await wrapper.findAll('input[type=number]')[0].setValue(-1);
    expect(wrapper.find('[role=alert]').exists()).toBe(true);
  });
  it('I/O completion returns to ready even when the CPU is free', async () => {
    const wrapper = lab({ initialTab: 'process' });
    await wrapper.find('select').setValue(2);
    await wrapper.find('input[type=checkbox]').setValue(true);
    expect(wrapper.find('.state-flow .highlight strong').text()).toBe('就绪');
    expect(wrapper.text()).toContain('随后获得调度才可进入运行');
  });
});

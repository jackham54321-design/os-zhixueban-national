import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as api from '../api';
import SchoolFinalTopicProgress from './SchoolFinalTopicProgress.vue';

vi.mock('../api', async (original) => {
  const actual = await original<typeof import('../api')>();
  return { ...actual, loadSchoolTopicProgress: vi.fn(), saveSchoolTopicProgress: vi.fn() };
});
const calls = vi.mocked(api);
const props = { accessToken: 'student-token', courseId: 'course-1', topicId: 'os-functions' };
const initial = { course_id: 'course-1', topic_id: 'os-functions', user_id: 'student-1',
  bank_sha256: 'a'.repeat(64), revision: 0, completed: false, saved_at: null };

describe('SchoolFinalTopicProgress', () => {
  beforeEach(() => {
    vi.stubEnv('VITE_SCHOOL_FINAL_TOPIC_PROGRESS', 'true');
    vi.clearAllMocks();
    calls.loadSchoolTopicProgress.mockResolvedValue(initial);
  });
  afterEach(() => vi.unstubAllEnvs());

  it('saves an explicit mark and never claims that it proves mastery', async () => {
    calls.saveSchoolTopicProgress.mockResolvedValue({ ...initial, revision: 1, completed: true, saved_at: '2026-11-06T12:00:00Z' });
    const wrapper = mount(SchoolFinalTopicProgress, { props });
    await flushPromises();
    expect(wrapper.text()).toContain('不代表已经掌握');
    await wrapper.get('button').trigger('click');
    await flushPromises();
    expect(calls.saveSchoolTopicProgress).toHaveBeenCalledWith({ course_id: 'course-1', topic_id: 'os-functions',
      bank_sha256: initial.bank_sha256, expected_revision: 0, completed: true }, 'student-token');
    expect(wrapper.get('button').text()).toBe('撤销已学完');
  });

  it('does not pretend a failed write was saved', async () => {
    calls.saveSchoolTopicProgress.mockRejectedValue(new Error('offline'));
    const wrapper = mount(SchoolFinalTopicProgress, { props });
    await flushPromises(); await wrapper.get('button').trigger('click'); await flushPromises();
    expect(wrapper.text()).toContain('未保存');
    expect(wrapper.get('button').text()).toBe('标记已学完');
  });

  it('refreshes a conflicting mark without overwriting the other page', async () => {
    calls.loadSchoolTopicProgress.mockResolvedValueOnce(initial).mockResolvedValueOnce({ ...initial, revision: 1, completed: true });
    calls.saveSchoolTopicProgress.mockRejectedValue(new api.ApiError(409, 'school_final_progress_conflict', {}));
    const wrapper = mount(SchoolFinalTopicProgress, { props });
    await flushPromises(); await wrapper.get('button').trigger('click'); await flushPromises();
    expect(wrapper.text()).toContain('另一页面更新了标记');
    expect(calls.saveSchoolTopicProgress).toHaveBeenCalledTimes(1);
    expect(wrapper.get('button').text()).toBe('撤销已学完');
  });

  it('hides the control without calling the API when not enabled', async () => {
    vi.stubEnv('VITE_SCHOOL_FINAL_TOPIC_PROGRESS', 'false');
    const wrapper = mount(SchoolFinalTopicProgress, { props });
    await flushPromises();
    expect(wrapper.find('[data-topic-completion]').exists()).toBe(false);
    expect(calls.loadSchoolTopicProgress).not.toHaveBeenCalled();
  });
});

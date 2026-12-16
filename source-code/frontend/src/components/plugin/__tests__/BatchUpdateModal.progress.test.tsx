import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useState } from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { BatchUpdateModal } from '../BatchUpdateModal';
import { pluginAPI } from '@/services/PluginAPIService';
import type { PluginInfo } from '@/types/plugin';

vi.mock('@/services/PluginAPIService', () => ({
  pluginAPI: {
    updateAllPlugins: vi.fn(),
    getBatchUpdateProgress: vi.fn(),
  },
}));

vi.mock('@/stores/useSettingsStore', () => ({
  useSettingsStore: vi.fn(() => ({ systemSettings: { gitConcurrency: 4 } })),
}));

const makePlugin = (name: string): PluginInfo => ({
  name, path: `/p/${name}`, is_git_repo: true, git_url: '', branch: 'main',
  default_branch: 'main', commit_hash: 'abc1234', commit_date: '',
  has_update: true, behind_commits: 1, dependency_updated: false,
} as unknown as PluginInfo);

describe('BatchUpdateModal 批量更新进度条', () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it('点击确认更新后进度条出现，且轮询期间模态框不被卸载', async () => {
    vi.mocked(pluginAPI.updateAllPlugins).mockResolvedValue({
      success: true, background: true, total: 2,
    } as never);
    vi.mocked(pluginAPI.getBatchUpdateProgress).mockResolvedValue({
      success: true,
      is_updating: true,
      finished: false,
      completed: 1,
      total: 2,
      current_plugin: 'plugin-a',
      items: [
        { name: 'plugin-a', status: 'success', message: 'ok', progress: 100 },
        { name: 'plugin-b', status: 'waiting', message: '', progress: 0 },
      ],
      summary: null,
      results: null,
    } as never);

    // PluginList 的真实行为：onClose 会把模态框卸载。用一个开关模拟它，
    // 否则 mock 的 onClose 不会卸载，测不到 "确认后模态框消失" 的 bug。
    const Wrapper = () => {
      const [show, setShow] = useState(true);
      if (!show) return <div data-testid="modal-unmounted" />;
      return (
        <BatchUpdateModal
          plugins={[makePlugin('plugin-a'), makePlugin('plugin-b')]}
          onClose={() => setShow(false)}
          onComplete={vi.fn()}
        />
      );
    };
    render(<Wrapper />);

    // 先显示确认对话框，点击「确认」
    const confirmBtn = await screen.findByRole('button', { name: /确认更新|确认/ });
    fireEvent.click(confirmBtn);

    // 关键断言：总进度条应出现（若确认对话框的 Radix Close 把父模态框卸载，这里会找不到）
    await waitFor(() => {
      // 关键：模态框必须还在（没被 onClose 卸载），进度条才看得见
      expect(screen.queryByTestId('modal-unmounted')).toBeNull();
      expect(screen.getByTestId('batch-update-overall-progress')).toBeTruthy();
    });
    // 轮询应拿到 completed/total
    await waitFor(() => {
      expect(screen.getByText(/1\s*\/\s*2/)).toBeTruthy();
    });
  });
});

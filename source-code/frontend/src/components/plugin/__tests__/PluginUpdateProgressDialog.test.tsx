import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { PluginUpdateProgressDialog } from '../PluginUpdateProgressDialog';
import { pluginAPI } from '@/services/PluginAPIService';

vi.mock('@/services/PluginAPIService', () => ({
  pluginAPI: {
    updatePlugin: vi.fn(),
  },
}));

vi.mock('@/services/versionApi', () => ({
  switchPluginVersion: vi.fn(),
}));

describe('PluginUpdateProgressDialog 更新失败兜底', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('后端返回失败结果时结束等待态并展示失败原因', async () => {
    vi.mocked(pluginAPI.updatePlugin).mockResolvedValue({
      success: false,
      message: '插件目录的 Git 仓库不完整（.git 缺少 HEAD 或 objects），请重新安装该插件',
    } as never);
    const onComplete = vi.fn();
    render(
      <PluginUpdateProgressDialog
        open
        onOpenChange={vi.fn()}
        pluginName="ComfyUI-Manager.disabled"
        mode="update"
        onComplete={onComplete}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Git 仓库不完整/)).toBeTruthy();
    });
    expect(onComplete).not.toHaveBeenCalled();
    expect(screen.getAllByText('更新失败').length).toBeGreaterThan(0);
    // 进行态才有“取消”按钮，出现失败态标题后底部只剩关闭按钮
    expect(screen.queryByRole('button', { name: /取消|Cancel/ })).toBeNull();
  });

  it('接口抛异常时结束等待态并提示失败', async () => {
    vi.mocked(pluginAPI.updatePlugin).mockRejectedValue(new Error('bridge timeout'));
    render(
      <PluginUpdateProgressDialog
        open
        onOpenChange={vi.fn()}
        pluginName="Demo.disabled"
        mode="update"
        onComplete={vi.fn()}
      />
    );
    await waitFor(() => {
      expect(screen.getByText('bridge timeout')).toBeTruthy();
    });
    expect(screen.getAllByText('更新失败').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /取消|Cancel/ })).toBeNull();
  });

  it('接口返回空值时不再无限等待', async () => {
    vi.mocked(pluginAPI.updatePlugin).mockResolvedValue(undefined as never);
    render(
      <PluginUpdateProgressDialog
        open
        onOpenChange={vi.fn()}
        pluginName="Demo.disabled"
        mode="update"
        onComplete={vi.fn()}
      />
    );
    await waitFor(() => {
      expect(screen.getAllByText('更新失败').length).toBeGreaterThan(0);
    });
    expect(screen.queryByRole('button', { name: /取消|Cancel/ })).toBeNull();
  });

  it('后端成功时回调一次 onComplete 并显示完成', async () => {
    vi.mocked(pluginAPI.updatePlugin).mockResolvedValue({
      success: true,
      message: '更新成功 (abc1234..def5678)',
      plugin: { name: 'Demo.disabled', path: '/p/Demo.disabled', is_git_repo: true, has_update: false },
    } as never);
    const onComplete = vi.fn();
    render(
      <PluginUpdateProgressDialog
        open
        onOpenChange={vi.fn()}
        pluginName="Demo.disabled"
        mode="update"
        onComplete={onComplete}
      />
    );
    await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));
    expect(onComplete.mock.calls[0][0]).toMatchObject({ success: true });
  });
});

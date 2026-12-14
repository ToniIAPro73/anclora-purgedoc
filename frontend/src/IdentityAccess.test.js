import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import IdentityAccess from './components/IdentityAccess';
import { api } from './lib/api';

jest.mock('./lib/api', () => ({ api: { get: jest.fn(), post: jest.fn(), delete: jest.fn() } }));
jest.mock('react-router-dom', () => ({ useSearchParams: () => [new URLSearchParams(), () => {}] }));
jest.mock('./context/AppContext', () => ({ useApp: () => ({ lang: 'en' }) }));

global.IS_REACT_ACT_ENVIRONMENT = true;

const respond = (linked) => api.get.mockImplementation(async (path) => (
  path.endsWith('/status') ? { data: { enabled: true } } : { data: { linked, can_unlink: true } }
));

async function mount() {
  const host = document.createElement('div');
  document.body.appendChild(host);
  const root = createRoot(host);
  await act(async () => { root.render(<IdentityAccess />); });
  await act(async () => {});
  return host;
}
const click = async (el) => { await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true })); }); await act(async () => {}); };
const byId = (host, id) => host.querySelector(`[data-testid="${id}"]`);

describe('IdentityAccess (explicit link only)', () => {
  beforeEach(() => { jest.resetAllMocks(); document.body.innerHTML = ''; });

  test('renders nothing when the API reports Identity as switched off', async () => {
    api.get.mockRejectedValue({ response: { status: 404 } });
    const host = await mount();
    expect(host.innerHTML).toBe('');
  });

  test('not linked: starts the link with a POST and sends the browser to the returned Identity URL', async () => {
    respond(false);
    api.post.mockResolvedValue({ data: { redirect_url: 'https://identity.example/auth?x=1' } });
    const assign = jest.fn();
    Object.defineProperty(window, 'location', { value: { ...window.location, assign }, writable: true });
    const host = await mount();
    expect(byId(host, 'identity-access-state').textContent).toBe('Not linked');
    await click(byId(host, 'identity-link'));
    expect(api.post).toHaveBeenCalledWith('/auth/anclora-identity/link', {});
    expect(assign).toHaveBeenCalledWith('https://identity.example/auth?x=1');
  });

  test('linked: shows the state and unlinks after confirmation', async () => {
    respond(true);
    api.delete.mockResolvedValue({ data: { linked: false } });
    window.confirm = jest.fn(() => true);
    const host = await mount();
    expect(byId(host, 'identity-access-state').textContent).toBe('Linked');
    await click(byId(host, 'identity-unlink'));
    expect(api.delete).toHaveBeenCalledWith('/auth/anclora-identity/link');
  });

  test('explains that the last access method cannot be unlinked', async () => {
    respond(true);
    api.delete.mockRejectedValue({ response: { status: 409 } });
    window.confirm = jest.fn(() => true);
    const host = await mount();
    await click(byId(host, 'identity-unlink'));
    expect(host.querySelector('[role="status"]').textContent).toMatch(/only way to sign in/);
  });
});

import React from 'react';
import ReactDOMServer from 'react-dom/server';
import { RequestAccess, ForgotPassword, ResetPassword } from './components/AccessJourney';
import { AppProvider } from './context/AppContext';

jest.mock('react-router-dom', () => ({
  Link: ({ to, children, className, ...props }) => <a href={to} className={className} {...props}>{children}</a>,
  useSearchParams: () => [new URLSearchParams('token=abc'), () => {}],
}));
jest.mock('./lib/api', () => ({ api: { get: () => new Promise(() => {}), post: () => new Promise(() => {}) } }));

const render = (node) => ReactDOMServer.renderToString(<AppProvider>{node}</AppProvider>);

describe('Access journey screens', () => {
  test('request access offers an empty e-mail form and says asking grants nothing', () => {
    const html = render(<RequestAccess />);
    expect(html).toContain('data-testid="request-access-form"');
    expect(html).toMatch(/id="ra-email"[^>]*value=""/);
    expect(html).toMatch(/Solicitarlo no concede acceso|Asking does not grant access/);
  });

  test('forgot password offers an empty e-mail form and a pointer for Identity users', () => {
    const html = render(<ForgotPassword />);
    expect(html).toContain('data-testid="forgot-password-form"');
    expect(html).toMatch(/id="fp-email"[^>]*value=""/);
    expect(html).toMatch(/Anclora Identity/);
  });

  test('reset password validates the link before showing any password field', () => {
    const html = render(<ResetPassword />);
    expect(html).not.toContain('data-testid="reset-password-input"');
  });
});

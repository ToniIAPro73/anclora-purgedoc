import React from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./lib/api";
import { AuthProvider } from "./context/AuthContext";
import { AppProvider } from "./context/AppContext";
import ActivateAccess from "./components/ActivateAccess";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("./lib/api", () => ({ api: { get: jest.fn(), post: jest.fn() } }));
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a>,
  Navigate: ({ to }) => <div data-testid="navigate-redirect" data-to={to} />,
  useNavigate: () => jest.fn(),
  useSearchParams: () => [new URLSearchParams("token=single-use"), jest.fn()],
}));

test("keeps the post-activation Identity link step visible while checking Identity availability", async () => {
  let resolveIdentityStatus;
  const identityStatus = new Promise((resolve) => { resolveIdentityStatus = resolve; });
  api.get.mockImplementation((path) => {
    if (path === "/auth/me") return Promise.resolve({ data: { authenticated: false } });
    if (path.startsWith("/auth/activation/validate")) return Promise.resolve({ data: { valid: true, email: "qa@example.test" } });
    if (path === "/auth/anclora-identity/status") return identityStatus;
    throw new Error(`Unexpected GET ${path}`);
  });
  api.post.mockResolvedValue({ data: { id: "qa-user", email: "qa@example.test" } });

  window.localStorage.setItem("anclora_theme", "dark");
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const delay = () => new Promise((resolve) => setTimeout(resolve, 0));
  const find = (testId) => container.querySelector(`[data-testid="${testId}"]`);
  const change = (testId, value) => {
    const input = find(testId);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };

  try {
    await act(async () => {
      root.render(
        <AuthProvider>
          <AppProvider>
            <ActivateAccess />
          </AppProvider>
        </AuthProvider>
      );
      await delay();
    });

    expect(find("activation-password-input")).toBeTruthy();
    await act(async () => {
      change("activation-password-input", "PurgeDoc-Long-Test-Password-1!");
      change("activation-confirm-password-input", "PurgeDoc-Long-Test-Password-1!");
      find("activation-submit-button").dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await delay();
    });

    expect(api.get).toHaveBeenCalledWith("/auth/anclora-identity/status");
    expect(find("navigate-redirect")).toBeNull();
    await act(async () => { resolveIdentityStatus({ data: { enabled: true } }); await delay(); });
    expect(find("activation-link-identity")).toBeTruthy();
    expect(find("navigate-redirect")).toBeNull();
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});

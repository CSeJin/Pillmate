import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getCsrfToken } from "./api";
import { AuthProvider, useAuth } from "./auth";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function Probe() {
  const { status, login, logout } = useAuth();
  return (
    <>
      <span>{status}</span>
      <button onClick={() => login("me@example.com", "password")}>login</button>
      <button onClick={() => logout()}>logout</button>
    </>
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("AuthProvider", () => {
  it("세션이 없으면 익명, 로그인하면 CSRF 토큰 저장, 로그아웃하면 지움", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(json(401, { detail: "로그인이 필요합니다." }))
      .mockResolvedValueOnce(json(200, { id: "u", email: "me@example.com", csrf_token: "c1" }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await waitFor(() => expect(screen.getByText("anonymous")).toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "login" }));
    await waitFor(() => expect(screen.getByText("authenticated")).toBeInTheDocument());
    expect(getCsrfToken()).toBe("c1");

    await userEvent.click(screen.getByRole("button", { name: "logout" }));
    await waitFor(() => expect(screen.getByText("anonymous")).toBeInTheDocument());
    expect(getCsrfToken()).toBeNull();
    expect((fetchMock.mock.calls[2][1]?.headers as Record<string, string>)["x-csrf-token"]).toBe(
      "c1",
    );
  });

  it("세션이 있으면 바로 로그인 상태", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn<typeof fetch>()
        .mockResolvedValue(json(200, { id: "u", email: "a@b.c", csrf_token: "c2" })),
    );
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await waitFor(() => expect(screen.getByText("authenticated")).toBeInTheDocument());
    expect(getCsrfToken()).toBe("c2");
  });
});

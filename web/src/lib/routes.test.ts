// @vitest-environment node
import { describe, expect, it } from "vitest";
import nextConfig, { REMOVED_ROUTES } from "../../next.config";

describe("없앤 화면 주소", () => {
  it("/schedule은 메인으로 보낸다", async () => {
    const redirects = await nextConfig.redirects!();
    expect(REMOVED_ROUTES).toContain("/schedule");
    expect(redirects).toContainEqual({ source: "/schedule", destination: "/", permanent: false });
    expect(redirects).toContainEqual({
      source: "/schedule/:path*",
      destination: "/",
      permanent: false,
    });
  });
});

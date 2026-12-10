import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { clearToken } from "../auth/tokenStorage";

// Recharts' ResponsiveContainer needs ResizeObserver, which jsdom does not provide.
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// jsdom has no layout engine, so Recharts warns that its containers have zero size. Expected, harmless.
const realWarn = console.warn;
console.warn = (...args) => {
  if (String(args[0]).includes("width(0) and height(0) of chart")) return;
  realWarn(...args);
};

afterEach(() => {
  cleanup();
  clearToken();
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

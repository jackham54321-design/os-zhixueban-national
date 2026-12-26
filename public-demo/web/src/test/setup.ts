// Vue Router 调用浏览器原生滚动 API；jsdom 尚未实现该方法。
if (typeof window !== "undefined") Object.defineProperty(window, "scrollTo", {
  configurable: true,
  value: () => undefined,
  writable: true
});

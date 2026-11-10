import { beforeEach, expect, test, vi } from "vitest";
import { createWorkspaceStore, WORKSPACE_STORAGE_KEY } from "./workspace-store";

beforeEach(() => { vi.restoreAllMocks(); window.localStorage.clear(); });

test("SSR never reads storage and clearing cannot resurrect the initial default", () => {
  const read = vi.spyOn(Storage.prototype, "getItem");
  const store = createWorkspaceStore(" ws-initial ");
  expect(store.getServerSnapshot()).toBeUndefined();
  expect(read).not.toHaveBeenCalled();
  expect(store.getSnapshot()).toBe("ws-initial");
  store.clearWorkspace();
  expect(store.getSnapshot()).toBeNull();
});

test("storage failure preserves explicit in-memory selection and clearing", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("disabled"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("disabled"); });
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => { throw new Error("disabled"); });
  const store = createWorkspaceStore(null);
  const changed = vi.fn();
  const unsubscribe = store.subscribe(changed);
  expect(store.getSnapshot()).toBeNull();
  store.setWorkspaceId(" ws-memory ");
  expect(store.getSnapshot()).toBe("ws-memory");
  store.clearWorkspace();
  expect(store.getSnapshot()).toBeNull();
  expect(changed).toHaveBeenCalledTimes(2);
  unsubscribe();
});

test("cross-tab storage changes notify mounted readers and cleanup removes the listener", () => {
  window.localStorage.setItem(WORKSPACE_STORAGE_KEY, "ws-first");
  const store = createWorkspaceStore(null);
  expect(store.getSnapshot()).toBe("ws-first");
  const changed = vi.fn();
  const unsubscribe = store.subscribe(changed);
  window.localStorage.setItem(WORKSPACE_STORAGE_KEY, "ws-second");
  window.dispatchEvent(new StorageEvent("storage", { key: WORKSPACE_STORAGE_KEY }));
  expect(store.getSnapshot()).toBe("ws-second");
  expect(changed).toHaveBeenCalledTimes(1);
  unsubscribe();
  window.localStorage.removeItem(WORKSPACE_STORAGE_KEY);
  window.dispatchEvent(new StorageEvent("storage", { key: WORKSPACE_STORAGE_KEY }));
  expect(changed).toHaveBeenCalledTimes(1);
});

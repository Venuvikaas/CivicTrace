// Provider-local browser preference store. Selection never grants authorization.
export const WORKSPACE_STORAGE_KEY = "civictrace.workspaceId";

function readStoredWorkspace(): string | null {
  try {
    return window.localStorage.getItem(WORKSPACE_STORAGE_KEY)?.trim() || null;
  } catch {
    return null;
  }
}

export function createWorkspaceStore(initialWorkspaceId: string | null) {
  let selected: string | null | undefined;
  const listeners = new Set<() => void>();
  const initial = initialWorkspaceId?.trim() || null;
  const update = (value: string | null) => {
    if (selected === value) return;
    selected = value;
    listeners.forEach((listener) => listener());
  };
  return {
    // A primitive cached snapshot; browser storage is first read after hydration.
    getSnapshot: (): string | null => {
      if (selected === undefined) selected = readStoredWorkspace() ?? initial;
      return selected;
    },
    // Server and first hydration render both gate workspace-dependent children.
    getServerSnapshot: (): undefined => undefined,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      const onStorage = (event: StorageEvent) => {
        if (event.key === WORKSPACE_STORAGE_KEY || event.key === null) {
          update(readStoredWorkspace());
        }
      };
      window.addEventListener("storage", onStorage);
      return () => {
        listeners.delete(listener);
        window.removeEventListener("storage", onStorage);
      };
    },
    setWorkspaceId: (id: string) => {
      const value = id.trim();
      if (!value) return;
      try {
        window.localStorage.setItem(WORKSPACE_STORAGE_KEY, value);
      } catch {
        // Keep this provider's in-memory selection when storage is unavailable.
      }
      update(value);
    },
    clearWorkspace: () => {
      try {
        window.localStorage.removeItem(WORKSPACE_STORAGE_KEY);
      } catch {
        // Explicit clearing must also work without persistent storage.
      }
      update(null);
    },
  };
}

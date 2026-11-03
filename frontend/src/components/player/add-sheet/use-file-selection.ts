import { useState } from "react";

/**
 * Selected files of the add sheet: local files by basename, FTP files by path.
 * The two are kept apart, as names and paths are not comparable.
 */
export function useFileSelection() {
  const [local, setLocal] = useState<Set<string>>(() => new Set());
  /** path → basename */
  const [ftp, setFtp] = useState<Map<string, string>>(() => new Map());

  return {
    local,
    ftp,
    toggleLocal: (name: string) =>
      setLocal((prev) => {
        const next = new Set(prev);
        if (next.has(name)) next.delete(name);
        else next.add(name);
        return next;
      }),
    toggleFtp: (path: string, name: string) =>
      setFtp((prev) => {
        const next = new Map(prev);
        if (next.has(path)) next.delete(path);
        else next.set(path, name);
        return next;
      }),
    /** Selects all `files` (key → name), or deselects them when `deselect`. */
    setAll: (files: Map<string, string>, isFtp: boolean, deselect: boolean) => {
      if (isFtp) {
        setFtp((prev) => {
          const next = new Map(prev);
          for (const [path, name] of files) {
            if (deselect) next.delete(path);
            else next.set(path, name);
          }
          return next;
        });
        return;
      }
      setLocal((prev) => {
        const next = new Set(prev);
        for (const name of files.keys()) {
          if (deselect) next.delete(name);
          else next.add(name);
        }
        return next;
      });
    },
    clearLocal: () => setLocal(new Set()),
    clearFtp: () => setFtp(new Map()),
  };
}

/** Paths on the helper's computer (POSIX or Windows). */

/** True for a path on Windows (drive letter or UNC). */
export function isWindowsPath(path: string): boolean {
  return /^[A-Za-z]:([\\/]|$)/.test(path) || /^(\\\\|\/\/)[^\\/]/.test(path);
}

/** `/files/…` for a native absolute path (mirrors the helper's paths.py path_to_url). */
export function filesPath(path: string): string {
  const p = isWindowsPath(path) ? path.replace(/\\/g, "/") : path.replace(/^\/+/, "");
  return "/files/" + p.split("/").map(encodeURIComponent).join("/");
}

/** Joins a folder and a relative (zarr) key with the folder's separator. */
export function joinPath(dir: string, rel: string): string {
  const sep = isWindowsPath(dir) && !dir.includes("/") ? "\\" : "/";
  const parts = rel.replace(/^\/+/, "").split("/").filter(Boolean);
  return [dir.replace(/[\\/]+$/, ""), ...parts].join(sep);
}

/** A child of a folder as the helper listed it (also of `/` and `C:\`). */
export function joinChild(dir: string, name: string): string {
  const sep = /^[A-Za-z]:/.test(dir) || dir.startsWith("\\\\") ? "\\" : "/";
  return dir.endsWith(sep) ? dir + name : dir + sep + name;
}

export function baseName(path: string): string {
  return path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? path;
}

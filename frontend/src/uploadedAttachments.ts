// Local UI metadata is never file-read authority. The server re-attests IDs.
export type UploadedAttachment = {
  attachment_id?: string;
  name: string;
  path: string;
  size_bytes: number;
  mime: string;
};

export function validatedUploadResponse(payload: unknown, expectedCount: number): UploadedAttachment[] {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return [];
  const files = (payload as { files?: unknown }).files;
  if (!Array.isArray(files) || files.length !== expectedCount || files.length > 16) return [];
  const allowed = new Set(["attachment_id", "name", "path", "size_bytes", "mime"]);
  const ids = new Set<string>();
  let total = 0;
  for (const value of files) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return [];
    const file = value as UploadedAttachment;
    if (Object.keys(file).some(key => !allowed.has(key)) || typeof file.name !== "string" || !file.name || file.name.length > 180 ||
        /[\0\/\\]/.test(file.name) || typeof file.path !== "string" || !/^(?:\/|[A-Za-z]:[\\/])/.test(file.path) || /\0/.test(file.path) ||
        typeof file.mime !== "string" || !file.mime || file.mime.length > 128 ||
        !Number.isSafeInteger(file.size_bytes) || file.size_bytes < 0 || file.size_bytes > 50 * 1024 * 1024) return [];
    if (file.attachment_id !== undefined && (typeof file.attachment_id !== "string" || !/^upload:[0-9a-f]{32}$/.test(file.attachment_id))) return [];
    if (!file.mime.startsWith("image/") && !file.attachment_id) return [];
    if (file.attachment_id) {
      if (ids.has(file.attachment_id)) return [];
      ids.add(file.attachment_id);
    }
    total += file.size_bytes;
    if (total > 100 * 1024 * 1024) return [];
  }
  return files as UploadedAttachment[];
}

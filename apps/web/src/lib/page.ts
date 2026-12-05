// Props of App Router pages (both are promises in this Next.js version and must
// be awaited inside a Suspense boundary, because they are request data).
export type SearchParams = Promise<Record<string, string | string[] | undefined>>;
export type IdParams = Promise<{ id: string }>;

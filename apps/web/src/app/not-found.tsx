import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto mt-24 max-w-md text-center">
      <h1 className="text-lg font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted">This page does not exist or is not available yet.</p>
      <Link href="/" className="mt-4 inline-block text-sm font-medium text-brand">
        Back to overview
      </Link>
    </main>
  );
}

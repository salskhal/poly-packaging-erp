"use client";

export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div role="alert" className="mx-auto max-w-xl rounded-lg border border-red-200 bg-red-50 p-5">
      <h2 className="text-sm font-semibold text-red-800">Something went wrong</h2>
      <p className="mt-1 text-sm text-red-700">
        The page could not be loaded. If this continues, check that the API is running.
      </p>
      {error.digest ? <p className="mt-2 font-mono text-xs text-red-700">Reference: {error.digest}</p> : null}
      <button
        type="button"
        onClick={reset}
        className="mt-4 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-800"
      >
        Try again
      </button>
    </div>
  );
}

'use client'; // error boundaries must be Client Components

import { getDigest } from '@/lib/error';

export default function ErrorPage({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}): React.JSX.Element {
  const digest = getDigest(error);
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-4">
      <h1 className="text-2xl font-semibold">Something went wrong</h1>
      {digest ? <p className="text-sm">Error ID: {digest}</p> : null}
      <button
        type="button"
        onClick={retry}
        className="min-h-11 rounded-md border border-current px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Try again
      </button>
    </main>
  );
}

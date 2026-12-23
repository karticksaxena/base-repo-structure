'use client'; // replaces the root layout when it fails, so it renders its own <html> and <body>

import { getDigest } from '@/lib/error';

export default function GlobalError({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}): React.JSX.Element {
  const digest = getDigest(error);
  return (
    <html lang="en" style={{ colorScheme: 'light dark' }}>
      <head>
        <title>Something went wrong</title>
      </head>
      <body>
        <main>
          <h1>Something went wrong</h1>
          {digest ? <p>Error ID: {digest}</p> : null}
          <button type="button" onClick={retry} style={{ minHeight: 44, padding: '8px 16px' }}>
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
